using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

// The main window's settings in settings.json next to the exe (the note travel stays in songs\settings.json).
public class Settings
{
    public string Path; public Options Opt = new Options();
    public HashSet<string> LearnAgain = new HashSet<string>(StringComparer.OrdinalIgnoreCase);     // song folders to learn at their next play

    public static string DefaultFile { get { return System.IO.Path.Combine(AppPaths.ExeDir, "settings.json"); } }

    // a missing file = the defaults; a broken one too (it is kept as settings.json.bad)
    public static Settings Load(string file)
    {
        var s = new Settings { Path = file };
        if (!File.Exists(file)) return s;
        try
        {
            var d = (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(File.ReadAllText(file, Encoding.UTF8));
            var o = new Options(); object v; var inv = CultureInfo.InvariantCulture;
            if (d.TryGetValue("lanes", out v)) o.Lanes = (string)v;
            if (d.TryGetValue("od_key", out v)) o.OdKey = (string)v;
            if (d.TryGetValue("plan", out v)) { o.Best = (string)v == "best"; o.Safe = (string)v == "safe"; }
            if (d.TryGetValue("x", out v)) o.X = Convert.ToInt32(v, inv);
            if (d.TryGetValue("y", out v)) o.Y = Convert.ToInt32(v, inv);
            if (d.TryGetValue("compact", out v)) o.Compact = (bool)v;
            if (d.TryGetValue("marks", out v)) o.Marks = (bool)v;
            if (d.TryGetValue("plan_badge", out v)) o.PlanBadge = (bool)v;
            if (d.TryGetValue("sound", out v)) o.Sound = (bool)v;
            if (d.TryGetValue("volume", out v)) o.Volume = Convert.ToDouble(v, inv);
            if (d.TryGetValue("audio_lead_ms", out v)) o.AudioLeadMs = Convert.ToInt32(v, inv);
            if (d.TryGetValue("count_every", out v)) o.CountEvery = Convert.ToInt32(v, inv);
            if (d.TryGetValue("count_clicks", out v)) o.CountClicks = Convert.ToInt32(v, inv);
            if (d.TryGetValue("warn_s", out v)) o.WarnS = Convert.ToDouble(v, inv);
            if (d.TryGetValue("keep_log", out v)) o.KeepLog = (bool)v;
            if (d.TryGetValue("songs_dir", out v)) o.SongsDir = (string)v;
            if (d.TryGetValue("takes_dir", out v)) o.TakesDir = (string)v;
            if (d.TryGetValue("learn_again", out v)) foreach (var x in (object[])v) s.LearnAgain.Add((string)x);
            o.Check(); s.Opt = o;
        }
        catch (Exception e)
        {
            Log.Line("settings.json cannot be used (" + e.Message + ") - the default settings are used.");
            try { File.Copy(file, file + ".bad", true); } catch (Exception) { }
        }
        return s;
    }

    public string Json()
    {
        var o = Opt; List<string> again; lock (LearnAgain) again = new List<string>(LearnAgain);
        var d = new Dictionary<string, object> {
            { "lanes", o.Lanes }, { "od_key", o.OdKey }, { "plan", o.Safe ? "safe" : o.Best ? "best" : "robust" }, { "x", o.X }, { "y", o.Y },
            { "compact", o.Compact }, { "marks", o.Marks }, { "plan_badge", o.PlanBadge }, { "sound", o.Sound }, { "volume", o.Volume }, { "audio_lead_ms", o.AudioLeadMs },
            { "count_every", o.CountEvery }, { "count_clicks", o.CountClicks }, { "warn_s", o.WarnS }, { "keep_log", o.KeepLog },
            { "songs_dir", o.SongsDir }, { "takes_dir", o.TakesDir }, { "learn_again", again } };
        var js = new JavaScriptSerializer(); var items = new List<string>();
        foreach (var kv in d) items.Add("  " + js.Serialize(kv.Key) + ": " + js.Serialize(kv.Value));
        return "{\n" + string.Join(",\n", items) + "\n}\n";
    }

    public void Save()
    {
        try
        {
            File.WriteAllText(Path + ".new", Json(), new UTF8Encoding(false));
            File.Copy(Path + ".new", Path, true); File.Delete(Path + ".new");
        }
        catch (Exception e) { Log.Line("The settings cannot be saved: " + e.Message); }
    }
}
