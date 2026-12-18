using System;
using System.Collections.Generic;
using System.IO;

// The automatic mode: the screen capture, the overlay window and the recognition of songs together. A song it knows gets
// advice, any other song is learned (recorded, then analysed in the background). One at a time; after Closed a new one
// can be opened with other options.
//   console:      var m = AutoMode.Open(o); if (m != null) m.Run();       blocks until F10
//   main window:  m.Closed += ...; m.Show();  m.State, m.Fps(), m.Overlay ...;  m.Close();     all on the UI thread
public class AutoMode
{
    public readonly Options Opt; public Recorder Rec; public OdOverlay Overlay;      // Overlay: from Show() on
    public event Action Closed;                      // the overlay is closed (F10 or Close()) and the capture has stopped
    FcapReplay replay; double travel; bool ended; int fpsFrames; double fpsT;
    AutoMode(Options o) { Opt = o; }

    // everything but the window; null = no screen capture (the reason is in the log)
    public static AutoMode Open(Options o)
    {
        var m = new AutoMode(o);
        m.travel = Capture.Travel(o.SongsPath);
        if (o.Replay != "") m.replay = Capture.NewReplay(o);      // test: a capture file plays the screen
        bool test = m.replay != null;
        OdOverlay.DryRun = test && !o.ReplayKeep; OdOverlay.Verbose = test; OdOverlay.SyncOcr = test && o.ReplayFast;
        OdOverlay.TimeShift = test ? m.replay.Shift : 0;
        OdOverlay.ReplayKeys = test ? m.replay.Keys : null;
        OdOverlay.ReplaySrc = test && !o.ReplayFast ? m.replay : null;
        m.Rec = m.travel != 0 ? Capture.NewRecorder(o, "", "auto", false, m.replay) : null;
        if (m.Rec == null) return null;
        m.Rec.NoDrop = OdOverlay.SyncOcr;
        OdOverlay.Set(o);
        Capture.AddLiveOnsets(m.Rec, m.travel);
        Directory.CreateDirectory(o.TakesPath);
        OdOverlay.SongsDir = Analyses.OutDir = o.SongsPath; OdOverlay.DataDir = o.TakesPath; OdOverlay.Variant = o.Variant;
        OdOverlay.ReloadSongs();
        OdOverlay.OcrOn = o.Ocr && Ocr.Start();
        m.Greet(o.Variant);
        return m;
    }

    static string Folders(List<SongPlan> l) { return string.Join(", ", l.ConvertAll(s => s.Folder)); }

    void Greet(string variant)
    {
        var known = OdOverlay.Songs; var bad = known.FindAll(s => !s.Complete); var other = known.FindAll(s => s.Variant != variant);
        Log.Line(string.Format("Automatic mode: {0} songs known{1}. Play - a known song gets advice, a new one is learned.", known.Count,
            bad.Count > 0 ? string.Format(" ({0} with an incomplete plan, advice from it anyway: {1})", bad.Count, Folders(bad)) : ""));
        if (other.Count > 0) Log.Line(string.Format("  No {0} plan, the best one is used: {1}", variant, Folders(other)));
        Log.Line("  New song: play it without Overdrive, complete every phrase, then open the results (STATS).");
        Log.Line(string.Format("  F8 = learn the song again, F9 = start the song over, F10 = close. Plan: {0}. Screen: {1}, GPU priority {2}, note travel {3:N0} ms.",
            variant != "" ? variant : "best", Rec.Method, Rec.GpuPriority, travel * 1000));
        if (!Opt.KeepLog) Log.Line("  (--log also keeps the key log and the screen strips of songs played with advice)");
    }

    // until the overlay is closed and the last analysis is done (blocks)
    public void Run()
    {
        try
        {
            if (replay != null && Opt.ReplayFast) OdOverlay.RunReplay(Opt.LaneVk, Opt.OdVk, replay);
            else OdOverlay.Start(null, Opt.LaneVk, Opt.OdVk, Opt.OdKey, Opt.X, Opt.Y);
        }
        finally
        {
            Rec.Stop();
            if (Analyses.Pending > 0) Log.Line("Waiting for the analysis of the last song ...");
            Analyses.WaitAll();
        }
    }

    // the same next to another window: returns at once (the caller has the message loop)
    public void Show()
    {
        Overlay = OdOverlay.Create(null, Opt.LaneVk, Opt.OdVk, Opt.OdKey, Opt.X, Opt.Y);
        Overlay.FormClosed += (s, e) => { ended = true; Rec.Stop(); if (Closed != null) Closed(); };
        Overlay.Show();
    }

    // ends the mode as F10 does (a song in progress is dropped); a running analysis goes on
    public void Close() { if (Overlay != null && !ended) Overlay.Close(); }

    public string State { get { return Overlay == null || ended ? "" : Overlay.StateName; } }   // Waiting, Listening, Advice, Learning, After

    // capture rate since the last call (frames come only when the screen changes)
    public double Fps()
    {
        double t = OdOverlay.Clock.Elapsed.TotalSeconds, d = t - fpsT; int k = Rec.Frames - fpsFrames;
        fpsT = t; fpsFrames += k;
        return d > 0 ? k / d : 0;
    }
}
