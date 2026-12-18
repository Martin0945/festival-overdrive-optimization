using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

// The screen capture set up from video_config.json (the recorder itself: ScreenCap.cs).
public static class Capture
{
    static Dictionary<string, object> cfg;
    static Dictionary<string, object> Cfg { get { return cfg ?? (cfg = ReadJson(AppPaths.VideoConfig)); } }

    static Dictionary<string, object> ReadJson(string file) { return Parse(File.ReadAllText(file, Encoding.UTF8)); }
    static Dictionary<string, object> Parse(string json) { return (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(json); }

    static double Num(IDictionary<string, object> d, string key)      // 0 when missing
    {
        object v; return d.TryGetValue(key, out v) && v != null ? Convert.ToDouble(v, CultureInfo.InvariantCulture) : 0;
    }
    static int[] Ints(object list) { var r = new List<int>(); foreach (var x in (IEnumerable)list) r.Add(Convert.ToInt32(x)); return r.ToArray(); }

    static double[] Nums(object list) { var r = new List<double>(); foreach (var x in (IEnumerable)list) r.Add(Convert.ToDouble(x, CultureInfo.InvariantCulture)); return r.ToArray(); }

    static CapRegion Region(Dictionary<string, object> r)
    {
        object when; r.TryGetValue("when", out when);
        return new CapRegion {
            Id = (int)Num(r, "id"), Name = (string)r["name"], Y0 = (int)Num(r, "y0"), Y1 = (int)Num(r, "y1"), X0 = (int)Num(r, "x0"), X1 = (int)Num(r, "x1"),
            Step = (int)Num(r, "step"), Fps = Num(r, "fps"), MaxRecords = (int)Num(r, "max_records"),
            When = "highway".Equals(when) ? 1 : "after_song".Equals(when) ? 2 : 0 };
    }

    static CapRegion[] Regions(object list, params string[] names)      // no names = all
    {
        var l = new List<CapRegion>();
        foreach (Dictionary<string, object> r in (IEnumerable)list)
            if (names.Length == 0 || Array.IndexOf(names, (string)r["name"]) >= 0) l.Add(Region(r));
        return l.ToArray();
    }

    // -> a Recorder (not started), or null with the reason printed. path = the .fcap it writes; "" = the automatic
    // mode, one file per song. mode goes into the file header: "learn" (only these captures set the note travel),
    // "play", "test" or "auto" (each take says at its end what it was). source = a replayed capture instead of the
    // screen; names = only these strips.
    public static Recorder NewRecorder(Options o, string path, string mode, bool allowGdi = true, IScreenSource source = null, params string[] names)
    {
        var clock = OdOverlay.Clock;                 // the same clock as the overlay window (screen sync)
        var regs = Regions(Cfg["capture_regions"], names);
        if (source == null)
        {
            var size = ScreenInfo.Size();
            if (size[0] != 1920 || size[1] != 1080)
            {
                Log.Line(string.Format("Screen capture off: the screen is {0}x{1}, the strips are set for 1920x1080.", size[0], size[1]));
                return null;
            }
            long start = Stopwatch.GetTimestamp() - clock.ElapsedTicks;
            try { source = new DxgiSource(start, 1920, 1080); }
            catch (Exception e)
            {
                if (!allowGdi) { Log.Line("DXGI capture failed (" + e.Message + ")."); return null; }
                Log.Line("DXGI capture failed (" + e.Message + "); using GDI (slow, may miss notes).");
                source = new GdiSource(clock, 1920, 1080, regs, 60.0);
            }
        }
        string extra = string.Format("\"mode\": \"{2}\", \"lane_vk\": [{0}], \"od_vk\": {1}, ", string.Join(", ", o.LaneVk), o.OdVk, mode);
        // the lanes' columns: in the takes songs are learned from (dense lifts); a test or a plan run with chosen strips has none
        SetHighway();
        var rec = new Recorder(source, regs, path, clock, 1920, 1080, extra, names.Length == 0 && (mode == "auto" || mode == "learn"));
        rec.RingRegion = Array.Find(regs, r => r.Name == "rings");
        rec.RingX = Ints(Cfg["ring_x"]); rec.RingHue = Ints(Cfg["ring_hue"]);
        rec.RingHalf = (int)Num(Cfg, "ring_half_width"); rec.MinRings = (int)Num(Cfg, "min_rings");
        return rec;
    }

    // the highway's perspective (Highway.cs)
    static void SetHighway()
    {
        var v = (Dictionary<string, object>)Cfg["highway_view"];
        Highway.Horizon = Num(v, "horizon"); Highway.A = Num(v, "a"); Highway.Scan = (int)Num(Cfg, "scan_y"); Highway.RingRow = (int)Num(Cfg, "ring_y");
        Highway.Far = Nums(v["lanes_scan"]); Highway.Near = Nums(v["lanes_ring"]);
    }

    // a capture file that plays the screen (tests)
    public static FcapReplay NewReplay(Options o)
    {
        var src = new FcapReplay(Path.GetFullPath(o.Replay));
        src.RealTime = !o.ReplayFast; src.FromS = o.ReplayFrom;
        src.Init(Regions(Parse(src.HeaderJson)["regions"]), OdOverlay.Clock);
        return src;
    }

    // the notes crossing the scan row, found live (the screen sync and the song recognition)
    public static void AddLiveOnsets(Recorder rec, double travel)
    {
        var scan = Regions(Cfg["capture_regions"], "scan")[0];
        var laneX = new List<int[]>();
        foreach (var l in (IEnumerable)Cfg["lanes"]) laneX.Add(Array.ConvertAll(Ints(l), x => x - scan.X0));
        var live = new LiveOnsets(laneX.ToArray(), Num(Cfg, "hi_threshold"), Num(Cfg, "lo_threshold"), Num(Cfg, "fall_fraction"), Num(Cfg, "signal_mix"));
        rec.Live = live; rec.LiveRegion = scan.Id;
        if (OdOverlay.Marks) rec.Lanes = Highway.Region;
        OdOverlay.Cap = rec; OdOverlay.Live = live; OdOverlay.TravelS = travel; OdOverlay.NewTravelS = double.NaN;
    }

    // scan row -> hit line (s): measured from a learned take's key presses (songs\settings.json), else the config's guess
    public static double Travel(string songsDir)
    {
        string f = Path.Combine(songsDir, "settings.json");
        double t = File.Exists(f) ? Num(ReadJson(f), "travel_s") : 0;
        return t != 0 ? t : Num(Cfg, "travel_s");
    }

    public static string NewPath(Options o, string prefix)
    {
        Directory.CreateDirectory(o.TakesPath);
        return Path.Combine(o.TakesPath, prefix + "_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".fcap");
    }
}
