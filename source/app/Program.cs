using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("Festival OD")]
[assembly: AssemblyProduct("Festival OD")]
[assembly: AssemblyVersion("0.10.0.0")]
[assembly: AssemblyInformationalVersion("0.10.0-beta")]

// The command line: the automatic mode, one song's plan, the capture modes and the tests (--help).
public static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        Log.OpenConsole();
        AppDomain.CurrentDomain.UnhandledException += (s, e) => Log.Line("Error: " + e.ExceptionObject);
        ScreenInfo.DpiAware();                       // before the first window: real pixels for the position and the capture
        Application.EnableVisualStyles();
        try
        {
            var o = Options.Parse(args);
            if (o.Help) { Log.Line(Options.HelpText()); return 0; }
            o.Check();
            return args.Length == 0 || o.Window || o.SettingsFile != "" ? MainWindow(args, o) : Run(o);
        }
        catch (OptionException e) { Log.Line(e.Message); return 1; }
        catch (Exception e) { Log.Line("Error: " + e.Message); return 1; }
    }

    static int Run(Options o)
    {
        if (o.ReplanTest != "") return Replan.Test(o.ReplanTest, o.States, Log.Line);
        if (o.CaptureTest) return CaptureTest(o);
        if (o.Learn) return Learn(o);
        // no song named: the automatic mode. It needs the screen capture; without it the newest song is used.
        if (o.Song == "" && o.Json == "" && o.ReplayLog == "" && o.DemoAt < 0 && o.Capture)
        {
            var auto = AutoMode.Open(o);
            if (auto != null) { auto.Run(); return 0; }
            Log.Line("The automatic mode needs the screen capture - starting the newest song instead.");
        }
        return OneSong(o);
    }

    // ---------------------------------------------------------------- the main window
    static int MainWindow(string[] args, Options test)
    {
        bool first; var show = new EventWaitHandle(false, EventResetMode.AutoReset, test.SettingsFile == "" ? "FestivalOD.show" : null, out first);
        if (!first) { show.Set(); return 0; }        // it runs already: that window comes up
        var set = Settings.Load(test.SettingsFile != "" ? test.SettingsFile : Settings.DefaultFile);
        Options.Parse(args, set.Opt);
        Application.ThreadException += (s, e) => Log.Line("Error: " + e.Exception);
        var f = new MainForm(set, test);
        var wait = new Thread(() => { while (show.WaitOne()) try { f.BeginInvoke(new Action(f.ShowUp)); } catch (InvalidOperationException) { } });
        wait.IsBackground = true; wait.Start();
        Application.Run(f);
        return 0;
    }

    // ---------------------------------------------------------------- one song's plan
    static int OneSong(Options o)
    {
        string variant = o.Variant;
        if (o.ReplayLog != "" && !o.PlanChosen && o.Json == "")      // the plan the log was played with
        {
            var m = Regex.Match(File.ReadAllText(o.ReplayLog), @"plan=overlay(?:_(\w+))?\.json", RegexOptions.IgnoreCase);
            variant = m.Groups[1].Value;
            if (!m.Success) Log.Line("The log does not say which plan was played - assuming the best one (--robust / --safe = those).");
        }
        string json = o.Json != "" ? o.Json : o.Song != "" ? Path.Combine(o.SongsPath, o.Song, "overlay.json") : Newest(o.SongsPath);
        if (!File.Exists(json))
        {
            var have = new List<string>();
            if (Directory.Exists(o.SongsPath))
                foreach (var d in Directory.GetDirectories(o.SongsPath)) if (File.Exists(Path.Combine(d, "overlay.json"))) have.Add(Path.GetFileName(d));
            Log.Line(string.Format("Song not found: '{0}'. Available: {1}", o.Song != "" ? o.Song : json,
                have.Count > 0 ? string.Join(", ", have) : "none - play a song in the automatic mode or add a video in the main window"));
            return 1;
        }
        json = Path.GetFullPath(json);
        if (variant != "")      // the other plan next to the given or found overlay.json
        {
            string other = Path.Combine(Path.GetDirectoryName(json), "overlay_" + variant + ".json");
            if (File.Exists(other)) json = other;
            else if (!o.PlanChosen) Log.Line("No " + variant + " plan for this song yet - using the best one.");
            else { Log.Line("No " + variant + " plan for this song yet (overlay_" + variant + ".json) - analyse its recording again."); return 1; }
        }
        var plan = SongPlan.Load(json);
        Log.Line(plan.Title != "" ? "Song: " + plan.Label + "   [" + plan.Folder + "]" : "Song: " + plan.Folder);
        if (!plan.Complete) Log.Line("NOTE: this plan is incomplete (" + (plan.Problem != "" ? plan.Problem : "see plan.txt") +
            ") - its advice still works; learn the song again for a better one.");
        OdOverlay.Set(o);
        Log.Line(string.Format("Notes: {0}, activations: {1}, OD key: {2}, lanes: {3}. F8 = get ready, F10 = close.", plan.NoteT.Length, plan.T.Length, o.OdKey, o.Lanes));
        // scores of all plans of this song (perfect run), the one in use marked
        Log.Line("Plans (score with a perfect run):");
        foreach (var p in new[] { new[] { "overlay_robust.json", "robust", "default" }, new[] { "overlay.json", "best", "--best" }, new[] { "overlay_safe.json", "safe", "--safe" } })
        {
            string f = Path.Combine(plan.Dir, p[0]);
            if (!File.Exists(f)) continue;
            Log.Line(string.Format("  {0,-7} {1,-8} {2,8}{3}", p[1], p[2], SongPlan.Load(f).ScoreOptimal.ToString("N0", CultureInfo.InvariantCulture),
                f.Equals(plan.JsonFile, StringComparison.OrdinalIgnoreCase) ? "   <- this run" : ""));
        }
        string report = o.ReplayLog != "" ? LogReport(o.ReplayLog, plan) : Play(o, plan);
        if (report != "") { Log.Line(); Log.Line(report); }
        return 0;
    }

    static string Newest(string songs)
    {
        string best = ""; var t = DateTime.MinValue;
        if (Directory.Exists(songs))
            foreach (var f in Directory.GetFiles(songs, "overlay.json", SearchOption.AllDirectories))
                if (File.GetLastWriteTime(f) > t) { best = f; t = File.GetLastWriteTime(f); }
        return best;
    }

    static string LogReport(string file, SongPlan plan)
    {
        var times = new List<string>(); var keys = new List<string>();
        foreach (var l in File.ReadAllLines(file))
            if (Regex.IsMatch(l, "^[0-9.-]+,")) { var c = l.Split(','); times.Add(c[0]); keys.Add(c[1]); }
        return OdOverlay.ReplayReport(plan, times.ToArray(), keys.ToArray());
    }

    // the overlay with this plan until F10 -> the report
    static string Play(Options o, SongPlan plan)
    {
        // screen sync: the scan row (+ the rings: notes count only while the highway is on screen). With --log every strip
        // is kept in recordings\live_*.fcap; otherwise the strips go to a temporary file that is deleted.
        Recorder rec = null; string file = ""; double travel = Capture.Travel(o.SongsPath);
        if (o.Capture && o.DemoAt < 0 && travel != 0)
        {
            file = o.KeepLog ? Capture.NewPath(o, "live") : Path.Combine(Path.GetTempPath(), "fod_sync_" + System.Diagnostics.Process.GetCurrentProcess().Id + ".fcap");
            rec = Capture.NewRecorder(o, file, "play", false, null, o.KeepLog ? new string[0] : new[] { "scan", "rings" });   // GDI: too slow to time notes
        }
        if (rec != null)
        {
            Capture.AddLiveOnsets(rec, travel);
            rec.Start();
            Log.Line(string.Format("Sync from the screen ({0}, GPU priority {1}), note travel to the hit line {2:N0} ms.", rec.Method, rec.GpuPriority, travel * 1000));
        }
        else if (o.Capture && o.DemoAt < 0) Log.Line("Sync from key presses.");
        try { OdOverlay.Start(plan, o.LaneVk, o.OdVk, o.OdKey, o.X, o.Y); }
        finally
        {
            if (rec != null)
            {
                rec.Stop();
                if (o.KeepLog) Log.Line("Screen strips: " + file + "  (" + rec.Stats() + ")");
                else try { File.Delete(file); } catch (IOException) { }
            }
        }
        return OdOverlay.Report;
    }

    // ---------------------------------------------------------------- capture modes
    static int Learn(Options o)
    {
        LearnForm.Keys = new List<int>(o.LaneVk) { o.OdVk }.ToArray();
        LearnForm.NewTake = () =>
        {
            var r = Capture.NewRecorder(o, Capture.NewPath(o, "live"), "learn");
            if (r != null) r.Start();
            return r;
        };
        Log.Line("Learn: start the song in the game, press F8 in the lobby or during the countdown, play, then F10.");
        Application.Run(new LearnForm(OdOverlay.Clock, o.X, o.Y));
        var files = LearnForm.Files.FindAll(File.Exists);
        if (files.Count == 0) { Log.Line("Nothing was recorded (F8 starts a take)."); return 0; }
        if (files.Count > 1) Log.Line(files.Count + @" takes recorded; analysing the last one (the others stay in recordings\).");
        Analyses.OutDir = o.SongsPath;
        Analyses.Run(files[files.Count - 1]);
        return 0;
    }

    static int CaptureTest(Options o)
    {
        string path = Capture.NewPath(o, "captest");
        var rec = Capture.NewRecorder(o, path, "test");
        if (rec == null) return 1;
        Log.Line("Capturing for " + o.Seconds + " s - switch to the game and play (Windowed Fullscreen) ...");
        Log.Line("  (the first half without a window, then with an overlay-like window)");
        Log.Line("  GPU priority: " + rec.GpuPriority);
        rec.Start();
        var phases = new List<string>();
        foreach (bool window in new[] { false, true })
        {
            Action close = window ? CapTestForm.Open() : null;
            int f0 = rec.Frames, s0 = rec.Skipped; double w0 = OdOverlay.Clock.Elapsed.TotalSeconds;
            Thread.Sleep((int)(o.Seconds * 1000.0 / 2));
            phases.Add(string.Format("  {0,-28} {1,5:N1} fps, {2} skipped", window ? "overlay window" : "no window",
                (rec.Frames - f0) / (OdOverlay.Clock.Elapsed.TotalSeconds - w0), rec.Skipped - s0));
            if (close != null) close();
        }
        rec.Stop();
        Log.Line(rec.Stats());
        foreach (var p in phases) Log.Line(p);
        Log.Line(string.Format("Highway seen: {0}   file: {1} ({2:N1} MB)", rec.Seen ? "yes" : "NO (is the game on screen at 1920x1080?)", path,
            new FileInfo(path).Length / 1048576.0));
        var an = Analyser.Find();
        an.Run("festival_od.video.source", an.Packed ? new[] { "--capture-report", path } : new[] { path }, Log.Line);      // gaps and repeated frames
        return 0;
    }
}
