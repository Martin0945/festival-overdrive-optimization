using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

// one song's plan (songs/<folder>/overlay*.json): the notes for the sync and the display, the activations
public class SongPlan
{
    public string Folder = "", Dir = "", JsonFile = "", Title = "", Artist = "", Instrument = "", Status = "ok", Problem = "";
    public DateTime Written;
    public double[] NoteT = new double[0]; public int[] NoteL = new int[0], NoteMask = new int[0];   // mask: bit per lane (chords)
    public double[] T, Lo, Hi, PrevT, NextT, End, Spb; public int[] PrevL, NextL; public bool[] Hold;
    public double[][] Phrases = new double[0][]; public int[] Lost = new int[0];
    public double ScoreOptimal, ScoreBase;      // a perfect run with this plan, and without any Overdrive
    // "incomplete" = a lost phrase, a wrong note count ... (Problem: the first warning of plan.txt). Its advice is still
    // safe to follow - the real bar holds at least the Overdrive the plan counts on - so it is given; F8 learns again
    public bool Complete { get { return Status != "incomplete"; } }
    public string Variant { get {         // "" = best (overlay.json), "robust", "safe"
        string n = Path.GetFileNameWithoutExtension(JsonFile); return n.StartsWith("overlay_") ? n.Substring(8) : ""; } }
    public string Label { get {
        return Title == "" ? Folder : (Artist != "" ? Artist + " - " : "") + Title + (Instrument != "" ? " (" + Instrument + ")" : ""); } }

    static double D(object o) { return o == null ? 0 : Convert.ToDouble(o, CultureInfo.InvariantCulture); }
    static string S(Dictionary<string, object> d, string k) { object o; return d.TryGetValue(k, out o) && o != null ? o.ToString() : ""; }
    static object At(object pair, int i) { var a = pair as object[]; return a != null && a.Length > i ? a[i] : null; }
    static int Lane(object lanes) { var a = lanes as object[]; return a != null && a.Length > 0 && a[0] != null ? Convert.ToInt32(a[0]) : 0; }
    static int Mask(object lanes)
    {
        int m = 0; var a = lanes as object[];
        if (a != null) foreach (var x in a) if (x != null) m |= 1 << Convert.ToInt32(x);
        return m == 0 ? 1 : m;
    }

    public Dictionary<string, object> Chart;    // what the overlay needs to re-plan after a miss (Replan.cs); null = an older plan

    // the activations as overlay.json writes them (dicts: target, lo, hi, end, spb, prev, next, hold)
    public void SetActs(object[] acts)
    {
        if (acts == null) acts = new object[0];
        int m = acts.Length;
        T = new double[m]; Lo = new double[m]; Hi = new double[m]; PrevT = new double[m]; NextT = new double[m];
        End = new double[m]; Spb = new double[m]; PrevL = new int[m]; NextL = new int[m]; Hold = new bool[m];
        for (int i = 0; i < m; i++)
        {
            var a = (Dictionary<string, object>)acts[i];
            Func<string, object> get = k => { object v; return a.TryGetValue(k, out v) ? v : null; };
            T[i] = D(get("target")); Lo[i] = D(get("lo")); Hi[i] = D(get("hi")); End[i] = D(get("end")); Spb[i] = D(get("spb"));
            PrevT[i] = D(At(get("prev"), 0)); PrevL[i] = Lane(At(get("prev"), 1));
            NextT[i] = D(At(get("next"), 0)); NextL[i] = Lane(At(get("next"), 1));
            Hold[i] = get("hold") is bool && (bool)get("hold");
        }
    }

    // a copy with the activations k < keep of this plan, then `acts` (a re-plan from the moment of a miss)
    public SongPlan WithActs(int keep, object[] acts)
    {
        var later = new SongPlan(); later.SetActs(acts);
        var p = (SongPlan)MemberwiseClone();
        Func<double[], double[], double[]> cd = (a, b) => { var r = new double[keep + b.Length]; Array.Copy(a, r, keep); Array.Copy(b, 0, r, keep, b.Length); return r; };
        Func<int[], int[], int[]> ci = (a, b) => { var r = new int[keep + b.Length]; Array.Copy(a, r, keep); Array.Copy(b, 0, r, keep, b.Length); return r; };
        p.T = cd(T, later.T); p.Lo = cd(Lo, later.Lo); p.Hi = cd(Hi, later.Hi); p.PrevT = cd(PrevT, later.PrevT); p.NextT = cd(NextT, later.NextT);
        p.End = cd(End, later.End); p.Spb = cd(Spb, later.Spb); p.PrevL = ci(PrevL, later.PrevL); p.NextL = ci(NextL, later.NextL);
        p.Hold = new bool[keep + later.Hold.Length]; Array.Copy(Hold, p.Hold, keep); Array.Copy(later.Hold, 0, p.Hold, keep, later.Hold.Length);
        return p;
    }

    public static SongPlan Load(string file)
    {
        var d = (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(File.ReadAllText(file, Encoding.UTF8));
        var p = new SongPlan();
        p.JsonFile = Path.GetFullPath(file); p.Dir = Path.GetDirectoryName(p.JsonFile); p.Folder = Path.GetFileName(p.Dir);
        p.Written = File.GetLastWriteTime(file);
        p.Title = S(d, "title"); p.Artist = S(d, "artist"); p.Instrument = S(d, "instrument");
        if (S(d, "status") != "") p.Status = S(d, "status");
        try
        {   // a plan from before v0.7 has no status: incomplete when its plan.txt holds a warning (as plan_status in __main__.py)
            foreach (var line in File.ReadAllLines(Path.Combine(p.Dir, "plan.txt")))
                if (line.StartsWith("WARNING"))
                {
                    if (S(d, "status") == "") p.Status = "incomplete";
                    string w = line.Substring(7).TrimStart(':', ' ');
                    foreach (var cut in new[] { " - ", ": " }) { int i = w.IndexOf(cut); if (i > 0) w = w.Substring(0, i); }
                    p.Problem = w.TrimEnd('.'); break;
                }
        }
        catch (IOException) { }
        object o;
        var notes = d.TryGetValue("notes", out o) ? o as object[] : null; if (notes == null) notes = new object[0];
        int n = notes.Length;
        p.NoteT = new double[n]; p.NoteL = new int[n]; p.NoteMask = new int[n];
        for (int i = 0; i < n; i++) { p.NoteT[i] = D(At(notes[i], 0)); p.NoteL[i] = Lane(At(notes[i], 1)); p.NoteMask[i] = Mask(At(notes[i], 1)); }
        p.SetActs(d.TryGetValue("activations", out o) ? o as object[] : null);
        p.Chart = d.TryGetValue("chart", out o) ? o as Dictionary<string, object> : null;
        var ph = d.TryGetValue("phrases", out o) ? o as object[] : null;
        if (ph != null) { p.Phrases = new double[ph.Length][]; for (int i = 0; i < ph.Length; i++) p.Phrases[i] = new[] { D(At(ph[i], 0)), D(At(ph[i], 1)) }; }
        var lost = d.TryGetValue("lost", out o) ? o as object[] : null;
        if (lost != null) { p.Lost = new int[lost.Length]; for (int i = 0; i < lost.Length; i++) p.Lost[i] = Convert.ToInt32(lost[i]); }
        p.ScoreOptimal = d.TryGetValue("score_optimal", out o) ? D(o) : 0;
        p.ScoreBase = d.TryGetValue("score_base", out o) ? D(o) : 0;
        return p;
    }

    // every song folder; variant "safe" / "robust" = that plan where the song has it. A song that sits in two folders
    // (same title and instrument) counts once, with its newest plan.
    public static List<SongPlan> LoadAll(string songsDir, string variant)
    {
        var all = new List<SongPlan>();
        if (!Directory.Exists(songsDir)) return all;
        foreach (var dir in Directory.GetDirectories(songsDir))
        {
            string f = Path.Combine(dir, "overlay.json"), v = Path.Combine(dir, "overlay_" + variant + ".json");
            if (!File.Exists(f)) continue;
            try { all.Add(Load(variant != "" && File.Exists(v) ? v : f)); }
            catch (Exception e) { Log.Line("Song " + Path.GetFileName(dir) + " not loaded: " + e.Message); }
        }
        all.Sort((a, b) => b.Written.CompareTo(a.Written));
        var seen = new HashSet<string>(); var outp = new List<SongPlan>();
        foreach (var p in all)
            if (p.Title == "" || p.NoteT.Length == 0 || seen.Add(SongMatch.Slug(p.Title) + "|" + p.Instrument)) { if (p.NoteT.Length > 0) outp.Add(p); }
        return outp;
    }
}
