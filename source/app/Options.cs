using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Windows.Forms;

public class OptionException : Exception { public OptionException(string m) : base(m) { } }

// Every setting of a run. The defaults are here; the command line (Parse) or a settings file fills them.
public class Options
{
    // what to run
    public string Song = "", Json = "";
    public bool Help, Learn, CaptureTest, Window; public string SettingsFile = ""; public int Seconds = 30;
    // keys, plan, window
    public string OdKey = "Space", Lanes = "D,F,J,K,L";
    public bool Best, Safe, Robust;                  // at most one; none = robust
    public int X = -1, Y = -1;                       // window position, -1 = the default place
    public bool Compact = true, Marks = true;        // Marks: the Overdrive note marked on the highway
    public bool PlanBadge = true;                    // the overlay shows "new plan" when a miss changed the plan
    // sound
    public bool Sound = true; public int AudioLeadMs = 60, CountEvery = 2, CountClicks = 3; public double Volume = 0.6, WarnS = 4;
    // capture and files
    public bool Capture = true, KeepLog, Ocr = true;
    public string SongsDir = "", TakesDir = "";      // "" = songs\ and recordings\ of AppPaths.Root
    // tests
    public string Replay = ""; public bool ReplayFast, ReplayKeep; public double ReplayFrom;
    public double RestartAt = -1; public string MarkLog = "", ReplayLog = "", DemoShot = ""; public double DemoAt = -1;
    public string ReplanTest = ""; public int States = 20;

    public bool PlanChosen { get { return Best || Safe || Robust; } }
    // "" = the best plan, "robust", "safe": robust is the default; a file named with --json is used as it is
    public string Variant { get { return Safe ? "safe" : Best || (Json != "" && !Robust) ? "" : "robust"; } }
    public int OdVk { get { return Key(OdKey); } }
    public int[] LaneVk { get { return Array.ConvertAll(Lanes.Split(','), Key); } }
    public string SongsPath { get { return SongsDir != "" ? Path.GetFullPath(SongsDir) : AppPaths.Songs; } }
    public string TakesPath { get { return TakesDir != "" ? Path.GetFullPath(TakesDir) : AppPaths.Recordings; } }

    public Options Copy() { return (Options)MemberwiseClone(); }

    static int Key(string name)
    {
        Keys k;
        if (!Enum.TryParse(name.Trim(), true, out k) || k == Keys.None)
            throw new OptionException("Unknown key '" + name.Trim() + "' (names as in .NET: D, Space, LShiftKey ...).");
        return (int)k;
    }

    // what must hold before a run starts; throws OptionException with the message for the user
    public void Check()
    {
        if ((Best ? 1 : 0) + (Safe ? 1 : 0) + (Robust ? 1 : 0) > 1) throw new OptionException("Use only one of --best, --safe and --robust.");
        int od = OdVk;                               // throws on a wrong key name
        if (LaneVk.Length != 5) throw new OptionException("--lanes needs 5 keys, for example D,F,J,K,L.");
        foreach (var d in new[] { SongsDir, TakesDir }) if (d != "" && !Directory.Exists(d)) throw new OptionException("Folder not found: " + d);
        foreach (var f in new[] { Replay, ReplayLog }) if (f != "" && !File.Exists(f)) throw new OptionException("File not found: " + f);
    }

    // ---------------------------------------------------------------- command line
    class Opt
    {
        public string Name, Short, Arg, Help; public Action<Options, string> Set;      // Arg null = a switch
        public Opt(string name, string shortName, string arg, Action<Options, string> set, string help)
        { Name = name; Short = shortName; Arg = arg; Set = set; Help = help; }
    }

    static int I(string s) { int v; if (int.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out v)) return v; throw new FormatException(); }
    static double F(string s) { double v; if (double.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out v)) return v; throw new FormatException(); }

    static readonly Opt[] All = {
        new Opt("song", "", "NAME", (o, v) => o.Song = v, "this song's plan only (a folder in songs\\), armed with F8; same as the bare name"),
        new Opt("json", "", "FILE", (o, v) => o.Json = v, "this plan file, used as it is"),
        new Opt("robust", "", null, (o, v) => o.Robust = true, "the robust plan (default): still works with an Overdrive press up to 50 ms off"),
        new Opt("best", "", null, (o, v) => o.Best = true, "the plan with the highest score when every press is exact"),
        new Opt("safe", "", null, (o, v) => o.Safe = true, "the safe plan: activations only during a hold or on the first note after a pause"),
        new Opt("od-key", "", "KEY", (o, v) => o.OdKey = v, "Overdrive key (default Space)"),
        new Opt("lanes", "", "KEYS", (o, v) => o.Lanes = v, "lane keys (default D,F,J,K,L)"),
        new Opt("x", "", "PX", (o, v) => o.X = I(v), "window position from the left (-1 = default)"),
        new Opt("y", "", "PX", (o, v) => o.Y = I(v), "window position from the top (-1 = default)"),
        new Opt("compact", "", null, (o, v) => o.Compact = true, "small window next to the highway at the hit line (default)"),
        new Opt("large", "", null, (o, v) => o.Compact = false, "large window at the top with a mini highway"),
        new Opt("no-marks", "", null, (o, v) => o.Marks = false, "nothing drawn on the highway (default: a frame around the Overdrive note)"),
        new Opt("no-plan-badge", "", null, (o, v) => o.PlanBadge = false, "no \"new plan\" in the overlay when the plan changes after a miss (it changes all the same)"),
        new Opt("no-sound", "", null, (o, v) => o.Sound = false, "no audio count-in"),
        new Opt("audio-lead-ms", "", "MS", (o, v) => o.AudioLeadMs = I(v), "play sounds this much earlier (default 60; raise it if the tone is late)"),
        new Opt("volume", "", "0-1", (o, v) => o.Volume = F(v), "volume (default 0.6)"),
        new Opt("count-every", "", "BEATS", (o, v) => o.CountEvery = I(v), "beats between the count-in clicks (default 2)"),
        new Opt("count-clicks", "", "N", (o, v) => o.CountClicks = I(v), "clicks before the tone (default 3)"),
        new Opt("warn-s", "", "S", (o, v) => o.WarnS = F(v), "low warning tone this long before the activation (default 4, 0 = off)"),
        new Opt("log", "", null, (o, v) => o.KeepLog = true, "keep the key log (overlay_log_*.csv) and the screen strips of songs played with advice; print every reading"),
        new Opt("no-capture", "", null, (o, v) => o.Capture = false, "do not read the screen (sync from key presses only)"),
        new Opt("no-ocr", "", null, (o, v) => o.Ocr = false, "songs are recognised by their notes only"),
        new Opt("songs-dir", "songs", "DIR", (o, v) => o.SongsDir = v, "the folder with the song folders (default songs\\)"),
        new Opt("takes-dir", "takes", "DIR", (o, v) => o.TakesDir = v, "the folder for the screen captures (default recordings\\)"),
        new Opt("learn", "", null, (o, v) => o.Learn = true, "no plan: record a new song (F8 = start a take, F10 = stop), then analyse the last take"),
        new Opt("capture-test", "", null, (o, v) => o.CaptureTest = true, "record for --seconds and print the capture rate (run it in the game)"),
        new Opt("seconds", "", "S", (o, v) => o.Seconds = I(v), "length of the capture test (default 30)"),
        new Opt("replay", "", "FILE", (o, v) => o.Replay = v, "test: a capture file plays the screen for the automatic mode (nothing is kept)"),
        new Opt("replay-fast", "fast", null, (o, v) => o.ReplayFast = true, "... without a window, as fast as the file reads"),
        new Opt("replay-from", "from", "S", (o, v) => o.ReplayFrom = F(v), "... from this many seconds into the file"),
        new Opt("replay-keep", "keep", null, (o, v) => o.ReplayKeep = true, "... the takes are kept (--takes) and analysed (into --songs)"),
        new Opt("demo-at", "", "S", (o, v) => o.DemoAt = F(v), "test: start in sync at this song time, take the picture --shot after 2.5 s, close"),
        new Opt("demo-shot", "shot", "FILE", (o, v) => o.DemoShot = v, "the picture's file; with --replay: BASE of BASE_<time>s_<state>.png"),
        new Opt("replay-log", "", "FILE", (o, v) => o.ReplayLog = v, "test: print the report for a saved overlay_log_*.csv"),
        new Opt("mark-log", "", "FILE", (o, v) => o.MarkLog = v, "test: with --replay --fast, the places of the marks as CSV"),
        new Opt("restart-at", "", "S", (o, v) => o.RestartAt = F(v), "test: with --replay, F9 at this time of the file"),
        new Opt("replan-test", "", "PATH", (o, v) => o.ReplanTest = v, "test: plans from a song folder's (or a file's) chart section, flawless and --states random states, as JSON lines (python -m festival_od.replan_check)"),
        new Opt("states", "", "N", (o, v) => o.States = I(v), "... how many random states (default 20)"),
        new Opt("window", "", null, (o, v) => o.Window = true, "the main window together with other options (no argument at all opens it too)"),
        new Opt("settings", "", "FILE", (o, v) => o.SettingsFile = v, "test: the main window with this settings file"),
        new Opt("help", "", null, (o, v) => o.Help = true, "this list"),
    };

    // --od-key, --OdKey and -OdKey (the names of the old script) are the same option
    static string Plain(string s) { return s.Replace("-", "").ToLowerInvariant(); }

    public static Options Parse(string[] args) { return Parse(args, new Options()); }
    public static Options Parse(string[] args, Options o)      // o = the values to start from
    {
        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            if (!a.StartsWith("-"))
            {
                if (o.Song != "" || a == "") throw new OptionException("Unexpected argument '" + a + "' (--help lists the options).");
                o.Song = a; continue;
            }
            string val = null; int eq = a.IndexOf('=');
            if (eq > 0) { val = a.Substring(eq + 1); a = a.Substring(0, eq); }
            string n = Plain(a);
            var opt = n == "" ? null : Array.Find(All, x => Plain(x.Name) == n || x.Short == n);
            if (opt == null) throw new OptionException("Unknown option '" + a + "' (--help lists them).");
            if (opt.Arg == null && val != null) throw new OptionException(a + " takes no value.");
            if (opt.Arg != null && val == null)
            {
                if (++i >= args.Length) throw new OptionException(a + " needs a value (" + opt.Arg + ").");
                val = args[i];
            }
            try { opt.Set(o, val); }
            catch (FormatException) { throw new OptionException(a + ": '" + val + "' is not a valid number."); }
        }
        return o;
    }

    public static string HelpText()
    {
        var sb = new StringBuilder("Overdrive overlay for Fortnite Festival\n\nFestivalOD.exe [SONG] [options]\n\n" +
            "Without any argument: the main window. With options but no SONG: only the overlay in the automatic mode -\na known song gets the Overdrive advice, a new one is learned.\n" +
            "With SONG (a folder in songs\\): that song's plan only.\n" +
            "Keys: F8 = get ready (with SONG) / learn this or the next song again (automatic mode),\n      F9 = the song is started over (automatic mode), F10 = close.\n\nOptions:\n");
        foreach (var x in All)
            sb.AppendFormat("  {0,-27} {1}\n", "--" + x.Name + (x.Short != "" ? ", --" + x.Short : "") + (x.Arg != null ? " " + x.Arg : ""), x.Help);
        return sb.ToString().TrimEnd('\n');
    }
}
