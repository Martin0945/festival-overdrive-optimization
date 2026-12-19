using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

// the overlay window: the sync, the cues and the automatic mode (AutoMode.cs starts it)
public class OdOverlay : Form
{
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vk);
    [DllImport("winmm.dll")] static extern uint timeBeginPeriod(uint ms);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    static readonly Color[] LaneCol = { Color.FromArgb(60, 220, 80), Color.FromArgb(235, 50, 60),
        Color.FromArgb(240, 210, 40), Color.FromArgb(50, 160, 245), Color.FromArgb(250, 140, 30) };
    public static readonly string[] LaneName = { "green", "red", "yellow", "blue", "orange" };

    SongPlan plan;
    double[] nt = new double[0]; int[] nl = new int[0], noteMask;   // noteMask: bit per lane of every note (chords have several)
    double[] aT = new double[0], aLo, aHi, aPrevT, aNextT = new double[0], aEnd, aSpb; int[] aPrevL, aNextL; bool[] aHold;
    int[] laneVk; int odVk; string odName; string logDir = "", planFile = "";
    const int ArmVk = 0x77, AgainVk = 0x78, QuitVk = 0x79;   // F8, F9, F10

    // one clock for the window, the key hook and the screen capture: the window used to start its own stopwatch,
    // and screen notes (on the script's clock) put the overlay ~0.7 s late (the time between the two starts)
    public static readonly Stopwatch Clock = Stopwatch.StartNew();
    readonly Stopwatch sw = Clock;
    readonly object lk = new object();
    bool armed; double t0 = double.NaN, corr;
    readonly List<double> raw = new List<double>();          // press - note (s), for sync
    readonly List<double> odPress = new List<double>();      // song time of OD presses
    readonly List<KeyValuePair<double, string>> log = new List<KeyValuePair<double, string>>();  // stopwatch time, key
    bool saved; string savedPath = "";
    volatile bool running = true;
    public static double DemoAt = -1; public static string DemoShot = ""; public static bool SaveLog;
    public static bool Compact, Sound = true; public static double LeadS = 0.06, Volume = 0.6;
    public static int CountEvery = 2, CountClicks = 3; public static double WarnS = 4;
    public static Recorder Cap; public static LiveOnsets Live; public static double TravelS = double.NaN, NewTravelS = double.NaN;   // New: just measured, used from the next song on
    static bool ScreenSync { get { return Live != null && !double.IsNaN(TravelS); } }
    bool locked, screenSeen;    // the sync matched 8+ notes; a note was seen on the screen since F8
    volatile List<KeyValuePair<double, int>> cues = new List<KeyValuePair<double, int>>();   // song time, 0 = click / 1 = accent
    int cueIdx; System.Media.SoundPlayer clickP, accentP, warnP;

    // the options of the window, the sounds and the test pictures (before Start / Create)
    public static void Set(Options o)
    {
        DemoAt = o.DemoAt; DemoShot = o.DemoShot; SaveLog = o.KeepLog; Compact = o.Compact; Sound = o.Sound; Marks = o.Marks; ShowBadge = o.PlanBadge; MarkLog = o.MarkLog; RestartAt = o.RestartAt;
        LeadS = o.AudioLeadMs / 1000.0; Volume = o.Volume; CountEvery = o.CountEvery; CountClicks = o.CountClicks; WarnS = o.WarnS;
    }

    // the overlay until it is closed (blocks: its own message loop)
    public static void Start(SongPlan plan, int[] lanes, int od, string odName, int x, int y)
    {
        Application.Run(Create(plan, lanes, od, odName, x, y));
    }

    // plan = one song (F8 arms it); null = the automatic mode: every song on the screen is recognised or learned. The
    // key thread (and in the automatic mode the capture) runs from here; the caller shows the window.
    public static OdOverlay Create(SongPlan plan, int[] lanes, int od, string odName, int x, int y)
    {
        timeBeginPeriod(1);
        SetProcessDPIAware();     // real pixels: sharp text, no scaling by Windows
        Application.EnableVisualStyles();
        var f = new OdOverlay();
        f.laneVk = lanes; f.odVk = od; f.odName = odName;
        var scr = Screen.PrimaryScreen.Bounds;
        if (Compact)
        {   // right of the highway, at the height of the hit line (1920x1080 layout, scaled to the screen)
            f.Size = new Size(250, 120);
            f.Location = new Point(x < 0 ? scr.Left + (int)(scr.Width * 0.69) : x, y < 0 ? scr.Top + (int)(scr.Height * 0.66) : y);
        }
        else f.Location = new Point(x < 0 ? scr.Left + (scr.Width - f.Width) / 2 : x, scr.Top + (y < 0 ? 70 : y));   // below the captured pause-menu strip (y 10-55)
        if (Sound) { f.clickP = Tone(1000, 0.025, 0.55 * Volume); f.accentP = Tone(1760, 0.09, Volume); f.warnP = Tone(440, 0.25, 0.7 * Volume); }
        if (plan != null) f.SetPlan(plan, true);
        var th = new Thread(f.Poll); th.IsBackground = true; th.Priority = ThreadPriority.Highest; th.Start();
        if (ScreenSync) Live.OnNote = f.OnScreenNote;
        f.WireRing();
        f.WireMarks();
        if (plan == null) { f.WireAuto(); Cap.Start(); }
        if (DemoAt >= 0)
        {
            f.armed = true; f.t0 = f.sw.Elapsed.TotalSeconds - DemoAt;
            var shot = new System.Windows.Forms.Timer(); shot.Interval = 2500;
            shot.Tick += (s, e) => {
                shot.Stop();
                using (var bmp = new Bitmap(f.Width, f.Height))
                {
                    using (var gg = Graphics.FromImage(bmp)) gg.CopyFromScreen(f.Location, Point.Empty, f.Size);
                    if (DemoShot != "") bmp.Save(DemoShot);
                }
                f.Close();
            };
            shot.Start();
        }
        if (ReplaySrc != null)
        {   // test (--replay FILE): a picture of the window 1.5 s into every state (--shot BASE), close at the file's end
            int was = -2; double since = 0, shotA = double.NaN, shotB = double.NaN; bool done = false;
            var rp = new System.Windows.Forms.Timer(); rp.Interval = 100;
            rp.Tick += (s, e) => {
                int st = f.state; double now = f.sw.Elapsed.TotalSeconds;
                if (st != was) { was = st; since = now; done = false; }
                if (!done && now - since > 1.5 && DemoShot != "")
                {
                    done = true;
                    using (var bmp = new Bitmap(f.Width, f.Height))
                    {
                        f.DrawToBitmap(bmp, new Rectangle(0, 0, f.Width, f.Height));
                        bmp.Save(DemoShot + "_" + (int)(now - TimeShift) + "s_" + new[] { "waiting", "listening", "advice", "learning", "after" }[st] + ".png");
                    }
                }
                double ch = f.changedS;          // and one 1 s after every new plan, and 4 s after (the badge, then the dot)
                if (DemoShot != "" && !double.IsNaN(ch) && !double.IsNaN(f.t0))
                {
                    double age = f.Now() - ch;
                    string tag = age >= 1.0 && shotA != ch ? "newplan" : age >= 4.0 && shotB != ch ? "newplan_later" : null;
                    if (tag != null)
                    {
                        if (tag == "newplan") shotA = ch; else shotB = ch;
                        using (var bmp = new Bitmap(f.Width, f.Height))
                        {
                            f.DrawToBitmap(bmp, new Rectangle(0, 0, f.Width, f.Height));
                            bmp.Save(DemoShot + "_" + (int)(now - TimeShift) + "s_" + tag + ".png");
                        }
                    }
                }
                if (ReplaySrc.Ended) { rp.Stop(); f.Close(); }
            };
            rp.Start();
        }
        return f;
    }

    // ---------------------------------------------------------------- for the main window
    static readonly string[] StateNames = { "Waiting", "Listening", "Advice", "Learning", "After" };
    public string StateName { get { return state == Fixed ? "Song" : StateNames[state]; } }
    public SongPlan Plan { get { return plan; } }                  // the song being advised on, or null
    public string LastResult { get { return lastResult; } }        // the line shown while waiting
    public bool LearnNext { get { return forceLearn; } }           // F8 was pressed while waiting
    public void PressF8() { OnPress(ArmVk, sw.Elapsed.TotalSeconds); }
    public static HashSet<string> LearnAgain = new HashSet<string>();      // song folders to learn at their next play (its users lock it)
    string againFolder = "";
    public static bool IsChart(string file) { string x = Path.GetExtension(file).ToLowerInvariant(); return x == ".mid" || x == ".midi" || x == ".chart"; }

    // the window lets the mouse through; movable = it can be dragged to another place
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h, int i);
    [DllImport("user32.dll")] static extern int SetWindowLong(IntPtr h, int i, int v);
    bool movable; Point grab;
    public bool Movable
    {
        get { return movable; }
        set
        {
            movable = value; int ex = GetWindowLong(Handle, -20);
            SetWindowLong(Handle, -20, value ? ex & ~0x20 : ex | 0x20);
            BackColor = value ? Color.FromArgb(60, 40, 110) : Color.FromArgb(18, 18, 26); Cursor = value ? Cursors.SizeAll : Cursors.Default;
        }
    }
    protected override void OnMouseDown(MouseEventArgs e) { grab = e.Location; base.OnMouseDown(e); }
    protected override void OnMouseMove(MouseEventArgs e)
    {
        if (movable && e.Button == MouseButtons.Left) Location = new Point(Left + e.X - grab.X, Top + e.Y - grab.Y);
        base.OnMouseMove(e);
    }

    public static void ReloadSongs() { Songs = SongPlan.LoadAll(SongsDir, Variant); }

    // the song to advise on (or, withCues false, to follow while it is learned again): a fresh clock
    void SetPlan(SongPlan p, bool withCues)
    {
        lock (lk)
        {
            plan = p; nt = p.NoteT; nl = p.NoteL; noteMask = p.NoteMask; aT = p.T; aLo = p.Lo; aHi = p.Hi; aPrevT = p.PrevT; aPrevL = p.PrevL;
            aNextT = p.NextT; aNextL = p.NextL; aEnd = p.End; aSpb = p.Spb; aHold = p.Hold; logDir = p.Dir; planFile = Path.GetFileName(p.JsonFile);
            t0 = double.NaN; corr = 0; raw.Clear(); hist.Clear(); odPress.Clear(); log.Clear(); saved = false; cueIdx = 0; locked = false; screenSeen = false; wrongLock = 0; afterPause = false; pauseFrom = double.NaN;
            rp = null; missS = double.NegativeInfinity; barBase = 0; barBaseS = double.NegativeInfinity; barRaw = -1; lostNow.Clear(); misses.Clear(); changes.Clear(); changedS = double.NaN; flawless = p;
            if (withCues && p.Chart != null)
                try { rp = Replan.FromJson(p.Chart); }
                catch (Exception e) { Log.Line("Re-planning off for this song: " + e.Message); }
            cues = withCues ? BuildCues() : new List<KeyValuePair<double, int>>();
        }
    }

    // the count-in clicks of every activation (song time, 0 = click / 1 = accent / 2 = warning)
    List<KeyValuePair<double, int>> BuildCues()
    {
        {
            var list = new List<KeyValuePair<double, int>>();
            for (int k = 0; k < aNextT.Length; k++)
            {
                double sp = (aSpb != null && k < aSpb.Length && aSpb[k] > 0) ? aSpb[k] : 0.38;
                double step = Math.Max(1, CountEvery) * sp, prevAct = k > 0 ? aNextT[k - 1] + 0.5 : double.NegativeInfinity;
                if (WarnS > 0 && aNextT[k] - WarnS > prevAct && WarnS > CountClicks * step + 0.4)
                    list.Add(new KeyValuePair<double, int>(aNextT[k] - WarnS, 2));
                for (int b = CountClicks; b >= 1; b--)
                    if (aNextT[k] - b * step > prevAct) list.Add(new KeyValuePair<double, int>(aNextT[k] - b * step, 0));
                list.Add(new KeyValuePair<double, int>(aNextT[k], 1));
            }
            list.Sort((a, b) => a.Key.CompareTo(b.Key));
            return list;
        }
    }

    // ---------------------------------------------------------------- v0.10: a new plan after a missed note
    // The multiplier ring (Ring.cs) shows every miss, 1x included. From that moment the streak is 0, a phrase being played is
    // lost (all its glowing notes are needed), and the plan is computed again from the real state (Replan.cs, the same DP as
    // optimizer.py). An activation due in the next KeepS stays as it is: the player is already counting it in.
    Replan rp; SongPlan flawless; double missS = double.NegativeInfinity, changedS = double.NaN;
    readonly List<int> lostNow = new List<int>();                      // phrases (0-based) lost by misses in this song
    readonly List<string> misses = new List<string>(), changes = new List<string>();
    public const double KeepS = 1.5;

    // the ring changes ~0.49 s after the missed note crossed the scan row (videos: 0.485-0.51), its event comes RingConfirmS later
    public const double RingAfterScanS = 0.49, RingConfirmS = 0.4;

    void WireRing()
    {
        if (Cap == null || Cap.Mult == null) return;
        var prev = Cap.Mult.OnEvent;
        Cap.Mult.OnEvent = e => { if (prev != null) prev(e); if (e.Kind == "miss") OnMiss(e.T, e.Level); };
    }

    void OnMiss(double t, int levelBefore)       // capture thread: t = the frame the ring emptied
    {
        lock (lk)
        {
            if (state != Advice || plan == null || double.IsNaN(t0) || !locked) return;
            // song time of the missed note (the overlay's song time = the note at the hit line, TravelS after the scan row)
            double s = t - t0 - corr - (RingAfterScanS - (double.IsNaN(TravelS) ? 0.31 : TravelS));
            if (s < (nt.Length > 0 ? nt[0] - 1 : 0) || (nt.Length > 0 && s > nt[nt.Length - 1] + 1)) return;
            missS = s;
            int ph = -1;
            for (int i = 0; i < plan.Phrases.Length; i++)
                if (plan.Phrases[i][0] - 0.1 <= s && s <= plan.Phrases[i][1] + 0.1) { ph = i; break; }
            bool newLost = ph >= 0 && !lostNow.Contains(ph);
            if (newLost) lostNow.Add(ph);
            misses.Add(string.Format(CultureInfo.InvariantCulture, "{0:0.00} s at {1}x{2}", s, levelBefore, newLost ? " (phrase " + (ph + 1) + " lost)" : ""));
            Say(t, string.Format(CultureInfo.InvariantCulture, "Missed note at {0:0.00} s ({1}x){2}", s, levelBefore, newLost ? ", phrase " + (ph + 1) + " lost" : ""));
            if (rp != null) NewPlan(t + RingConfirmS, t + RingConfirmS - t0 - corr);
        }
    }

    void NewPlan(double t, double s)          // inside lk: s = song time now
    {
        // the activation running now (its OD key was pressed) and the one due within KeepS are kept
        int keep = 0; double activeUntil = double.NaN, last = double.NegativeInfinity;
        for (int k = 0; k < aNextT.Length; k++)
        {
            bool pressed = false;
            foreach (var o in odPress) if (Math.Abs(o - aNextT[k]) < 1.5) pressed = true;
            if (aNextT[k] < s - 0.2 && !pressed) { keep = k + 1; continue; }   // passed without a press: the plan moves on
            if (aNextT[k] <= s + KeepS) { keep = k + 1; if (pressed || aNextT[k] >= s) { activeUntil = aEnd[k]; last = aEnd[k]; } }
        }
        if (!double.IsNaN(activeUntil) && activeUntil <= s) activeUntil = double.NaN;
        // the bar: read from the screen when it shows a whole quarter (not draining), else the model
        double bar = ModelBar(s);
        string barFrom = barBaseS > double.NegativeInfinity ? "screen + model" : "model";
        int streak = 0;
        for (int i = 0; i < nt.Length && nt[i] <= s; i++) if (nt[i] > missS + 0.03) streak += Bits(noteMask[i]);
        double fromS = double.IsNaN(activeUntil) ? s : activeUntil;
        var res = rp.Solve(s, bar, streak, lostNow, activeUntil);
        var np = plan.WithActs(keep, res.Activations);
        int kept = keep;
        plan = np; aT = np.T; aLo = np.Lo; aHi = np.Hi; aPrevT = np.PrevT; aPrevL = np.PrevL; aNextT = np.NextT; aNextL = np.NextL;
        aEnd = np.End; aSpb = np.Spb; aHold = np.Hold;
        var cs = BuildCues(); int ci = 0; while (ci < cs.Count && cs[ci].Key <= s + 0.05) ci++;
        cues = cs; cueIdx = ci;
        changedS = s;
        var at = new List<string>();
        foreach (var a in res.Acts) at.Add(a.Target.ToString("0.0", CultureInfo.InvariantCulture));
        string line = string.Format(CultureInfo.InvariantCulture, "plan changed at {0:0.00} s: bar {1:0.##} ({7}), streak {2}, {3} activations from {4:0.00} s{5}{8}, the rest of the song {6:N0} points",
            s, bar, streak, res.Activations.Length, fromS, kept > 0 ? " (" + kept + " kept)" : "", res.Score, barFrom,
            at.Count > 0 ? " at " + string.Join(", ", at) : "");
        changes.Add(line); Say(t, "New plan" + line.Substring(12));
    }

    static int Bits(int m) { int n = 0; while (m != 0) { n += m & 1; m >>= 1; } return n; }

    // the bar the plan counts on at song time s: the last bar read from the screen (barBase at barBaseS, 0 at the song start)
    // plus a quarter for every phrase completed (not lost) after it; a pressed activation that ended in between starts it from 0.
    // (A miss next to a phrase's end can wrongly mark it lost: Bling-Bang-Bang-Born 2026-12-18, the screen showed it added, the
    // plan waited with a bar it thought was 3/4 and the next phrase fell on a full one.)
    double barBase, barBaseS = double.NegativeInfinity;
    double ModelBar(double s)
    {
        double from = barBaseS, bar = barBase;
        for (int k = 0; k < aNextT.Length; k++)
            if (aEnd[k] > from && aEnd[k] <= s && !double.IsNaN(Pressed(k))) { from = aEnd[k]; bar = 0; }
        for (int i = 0; i < plan.Phrases.Length; i++)
            if (!lostNow.Contains(i) && plan.Phrases[i][1] > from && plan.Phrases[i][1] <= s) bar += 0.25;
        return Math.Min(1, bar);
    }


    // the screen's bar as whole quarters, -1 = not read, or between quarters (draining during an Overdrive, filling up)
    double ScreenBar()
    {
        float b = Cap == null ? -1 : Cap.OdBar;
        if (b < 0) return -1;
        double q = Math.Round(b * 4) / 4;
        return Math.Abs(b - q) <= 0.06 ? q : -1;
    }

    bool Running(double s)      // an Overdrive is on (a planned one pressed and not ended, or any press in the last 1.5 s)
    {
        foreach (var o in odPress) if (s - o >= -0.2 && s - o < 1.5) return true;
        for (int k = 0; k < aNextT.Length; k++) if (aNextT[k] - 1.5 <= s && aEnd[k] > s && !double.IsNaN(Pressed(k))) return true;
        return false;
    }

    // ~5 times a second (inside lk): the screen's bar, steady for 0.6 s outside an Overdrive, against the plan's; a difference
    // = the screen's value becomes the base and a new plan is made
    float barRaw = -1; double barRawS, hwOnS = double.NaN;
    void CheckBar(double t)
    {
        if (state != Advice || plan == null || rp == null || double.IsNaN(t0) || !locked) return;
        double s = t - t0 - corr, q = ScreenBar();
        float raw = Cap.OdBar;
        // only on the highway, 1 s after it came back: at a break the HUD fades out and the bar's strip shows the stage
        // (Imperial March 2026-12-18: read as an empty bar, two needless new plans)
        if (Cap.Rings < Cap.MinRings || Cap.Paused) { barRaw = -1; hwOnS = double.NaN; return; }
        if (double.IsNaN(hwOnS)) hwOnS = s;
        if (s - hwOnS < 1.0) { barRaw = -1; return; }
        bool filling = false;      // the bar fills up a few tenths after a phrase's last note: the plan counts it at once
        foreach (var ph in plan.Phrases) if (ph[1] > s - 1.0 && ph[1] <= s + 0.1) filling = true;
        if (nt.Length == 0 || s < nt[0] || s > nt[nt.Length - 1] || Running(s) || q < 0 || filling) { barRaw = -1; return; }
        if (barRaw < 0 || Math.Abs(raw - barRaw) > 0.02) { barRaw = raw; barRawS = s; return; }
        if (s - barRawS < 0.6) return;
        double m = ModelBar(s);
        if (Math.Abs(m - q) < 0.01) return;
        barBase = q; barBaseS = s;
        Say(t, string.Format(CultureInfo.InvariantCulture, "Overdrive bar on the screen {0:0}%, the plan counted on {1:0}%", q * 100, m * 100));
        misses.Add(string.Format(CultureInfo.InvariantCulture, "{0:0.00} s: the bar on the screen {1:0}% (the plan: {2:0}%)", s, q * 100, m * 100));
        NewPlan(t, s);
    }

    OdOverlay()
    {
        FormBorderStyle = FormBorderStyle.None; TopMost = true; ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual; Size = new Size(600, 178);
        BackColor = Color.FromArgb(18, 18, 26); Opacity = 0.88; DoubleBuffered = true;
        var ui = new System.Windows.Forms.Timer(); ui.Interval = 15; ui.Tick += (s, e) => Invalidate(); ui.Start();
        FormClosed += (s, e) => { running = false; ui.Dispose(); };
        FormClosing += (s, e) => { if (state == Fixed) { Save(); if (DemoAt < 0) Report = BuildReport(); } else AutoClosing(); };
    }

    protected override CreateParams CreateParams
    {   // layered + click-through + tool window (no taskbar/alt-tab) + never takes focus
        get { var cp = base.CreateParams; cp.ExStyle |= 0x80000 | 0x20 | 0x80 | 0x08000000; return cp; }
    }
    protected override bool ShowWithoutActivation { get { return true; } }

    // ---------------------------------------------------------------- input
    void Poll()
    {
        var vks = new List<int>(laneVk); vks.Add(odVk); vks.Add(ArmVk); if (!vks.Contains(AgainVk)) vks.Add(AgainVk); vks.Add(QuitVk);
        var prev = new bool[vks.Count];
        while (running)
        {
            for (int i = 0; i < vks.Count; i++)
            {
                bool down = (GetAsyncKeyState(vks[i]) & 0x8000) != 0;
                if (down && !prev[i]) OnPress(vks[i], sw.Elapsed.TotalSeconds);
                else if (!down && prev[i] && Cap != null && i < laneVk.Length) Cap.Key(sw.Elapsed.TotalSeconds, vks[i], false);   // a lift can be played by letting go
                prev[i] = down;
            }
            if (Sound) PlayCues();
            Thread.Sleep(1);
        }
    }

    void OnPress(int vk, double ts)
    {
        if (Cap != null) Cap.Key(ts, vk, true);
        if (vk == QuitVk) { try { BeginInvoke(new Action(Close)); } catch (InvalidOperationException) { } return; }   // already closed
        lock (lk)
        {
            if (vk == ArmVk)
            {
                if (state != Fixed) { AutoF8(ts); return; }
                if (armed && !double.IsNaN(t0)) Save();
                armed = true; t0 = double.NaN; corr = 0; raw.Clear(); hist.Clear(); odPress.Clear(); log.Clear(); saved = false; cueIdx = 0; locked = false; screenSeen = false; wrongLock = 0; afterPause = false; pauseFrom = double.NaN;
                return;
            }
            if (vk == AgainVk && vk != odVk && Array.IndexOf(laneVk, vk) < 0) { if (state != Fixed) StartOver(ts); return; }
            if (!armed)
            {   // automatic mode, song not recognised yet: the presses are replayed once it is
                if (state == Listening && earlyKeys.Count < 400) earlyKeys.Add(new KeyValuePair<double, int>(ts, vk));
                return;
            }
            Press(vk, ts);
        }
    }

    void Press(int vk, double ts)          // a lane or Overdrive key while a plan runs (inside lk)
    {
        int lane = Array.IndexOf(laneVk, vk);
        bool isOd = vk == odVk;
        if (lane < 0 && !isOd) return;
        log.Add(new KeyValuePair<double, string>(ts, lane >= 0 ? "lane" + lane : "OD"));
        // the screen keeps the clock and presses are only logged - once it has shown a note. Until then the presses
        // run the clock (the game on another monitor, no rings found ...: the overlay would wait for ever)
        if (ScreenSync && screenSeen)
        {
            if (isOd && !double.IsNaN(t0)) odPress.Add(ts - t0 - corr);
            return;
        }
        // the OD key also plays the note it activates on -> use it for sync too
        if (double.IsNaN(t0)) { if (lane >= 0) t0 = ts; return; }    // first note of the song
        double song = ts - t0 - corr;
        hist.Add(new KeyValuePair<double, int>(ts - t0, lane));      // lane -1 = OD key (any lane)
        if (hist.Count > 24) hist.RemoveAt(0);
        Resync();
        if (isOd) odPress.Add(song);
    }

    void PlayCues()
    {
        double now; int ci; var cs = cues;
        lock (lk) { if (!armed || double.IsNaN(t0)) { cueIdx = 0; return; } now = Now(); ci = cueIdx; }
        while (ci < cs.Count && cs[ci].Key - LeadS <= now)
        {
            if (now - (cs[ci].Key - LeadS) < 0.08) (cs[ci].Value == 1 ? accentP : cs[ci].Value == 2 ? warnP : clickP).Play();
            ci++;
        }
        lock (lk) if (cs == cues) cueIdx = ci;
    }

    static System.Media.SoundPlayer Tone(double hz, double dur, double vol)
    {   // in-memory 16-bit mono WAV with a fast decay (a click / beep)
        int rate = 44100, n = (int)(rate * dur);
        var ms = new MemoryStream(); var w = new BinaryWriter(ms);
        w.Write(Encoding.ASCII.GetBytes("RIFF")); w.Write(36 + n * 2); w.Write(Encoding.ASCII.GetBytes("WAVEfmt "));
        w.Write(16); w.Write((short)1); w.Write((short)1); w.Write(rate); w.Write(rate * 2); w.Write((short)2); w.Write((short)16);
        w.Write(Encoding.ASCII.GetBytes("data")); w.Write(n * 2);
        for (int i = 0; i < n; i++)
        {
            double env = Math.Exp(-5.0 * i / n) * Math.Min(1.0, i / 44.0);
            w.Write((short)(Math.Max(-1, Math.Min(1, vol)) * 30000 * env * Math.Sin(2 * Math.PI * hz * i / rate)));
        }
        ms.Position = 0; var p = new System.Media.SoundPlayer(ms); p.Load(); return p;
    }

    // Sync: find the clock offset at which the most of the last presses hit a note IN THE SAME LANE (within 60 ms),
    // then refine it with the median residual. Matching by lane keeps dense passages from locking onto a
    // neighbouring note (a plain nearest-note fit drifted by 150 ms on a fast song).
    readonly List<KeyValuePair<double, int>> hist = new List<KeyValuePair<double, int>>();

    bool LaneMatch(double s, int lane, List<double> res)
    {
        int i = Array.BinarySearch(nt, s);
        if (i < 0) i = ~i;
        double best = 0.06; int bj = -1;
        for (int j = Math.Max(0, i - 4); j < Math.Min(nt.Length, i + 4); j++)
        {
            bool ok = lane < 0 || (noteMask != null ? ((noteMask[j] >> lane) & 1) == 1 : nl[j] == lane);
            if (ok && Math.Abs(s - nt[j]) < best) { best = Math.Abs(s - nt[j]); bj = j; }
        }
        if (bj >= 0 && res != null) res.Add(s - nt[bj]);
        return bj >= 0;
    }

    void Resync()
    {
        if (hist.Count < 3) return;
        double bestO = corr; int bestN = -1;
        double range = screenSeen && !locked ? 2.0 : 0.5;   // screen: the first onset may have been a missed or false one
        Search(corr - range, corr + range, ref bestO, ref bestN);   // around the current clock
        if (screenSeen && !locked && hist.Count >= 12 && bestN * 2 < hist.Count)
        {   // no fit: a flash on the scan row before the song may have started the clock early, so the notes sit later
            // in the chart than the clock says. Look up to 30 s further, the earliest clear fit (3/4 of the notes) wins.
            double o2 = corr; int n2 = -1;
            Search(corr + range, corr + 30.0, ref o2, ref n2);
            if (n2 * 4 >= hist.Count * 3) { bestO = o2; bestN = n2; }
        }
        if (screenSeen && hist.Count >= 8)
        {   // a song that repeats itself fits a shifted clock too (Cheap Thrills 2026-12-18: 2 bars = 5.33 s later fit half of
            // its notes, the clock locked 5.3 s off and the advice was for other notes). Before the lock: the best offset within
            // 8 s must beat every other one (0.3 s away) by 4 notes. After it: an offset 4 notes better for 3 notes in a row wins.
            double gO = bestO; int gN = -1, sN = -1;
            Wide(corr, ref gO, ref gN);
            double sO = gO; if (!locked) Wide(corr, ref sO, ref sN, gO);
            if (!locked)
            {
                if (gN > bestN) { bestO = gO; bestN = gN; }
                if (bestN >= 8 && Math.Abs(bestO - gO) < 0.3 && sN <= gN - 4) locked = true;
            }
            else if (Math.Abs(gO - bestO) >= 0.3 && gN >= bestN + 4)
            {
                if (++wrongLock >= 3)
                {
                    Say(screenT + 0.0, string.Format(CultureInfo.InvariantCulture, "The notes fit the plan {0:+0.00;-0.00} s off: the clock is moved", gO - corr));
                    bestO = gO; bestN = gN; wrongLock = 0;
                }
            }
            else wrongLock = 0;
        }
        if (bestN < 3 || bestN * 2 < hist.Count)                  // not convincing yet (or the player is lost)
        {   // automatic mode, song named by the HUD text: 20 notes on the screen and no fit = not this chart
            if (byText && screenSeen && !locked && hist.Count >= 20) Mismatch();
            return;
        }
        var res = new List<double>();
        foreach (var h in hist) LaneMatch(h.Key - bestO, h.Value, res);
        res.Sort();
        corr = bestO + res[res.Count / 2];
        raw.Clear(); raw.AddRange(res);                           // shown as "sync N presses"
        if (bestN >= 8 && !screenSeen) locked = true;
    }

    int wrongLock;

    // ---- the pause menu: resumed, or the song started over from it (the game's "Restart", without F9)
    // After the pause the first PostNotes screen notes on the highway are fitted to the song's start (+-3 s): with advice to the
    // plan's first notes, else (a song being recognised or learned) to the first notes seen in this take. With advice they
    // are also fitted to the song going on (the clock moved by the pause, a few seconds back for the countdown). The start
    // wins with 70 % of the notes (and with advice 3 more than going on): the take holds the song from the pause on
    // (Recorder.StartFrom) and the advice starts over with the flawless plan, as after F9; going on moves the clock if needed.
    const int PostNotes = 10;
    double pauseFrom = double.NaN, pauseEnd, pauseLen; bool afterPause;
    readonly List<KeyValuePair<double, int>> post = new List<KeyValuePair<double, int>>();      // screen notes after the pause
    readonly List<KeyValuePair<double, int>> songStart = new List<KeyValuePair<double, int>>(); // the take's first screen notes
    bool Advised { get { return state == Advice && armed && !double.IsNaN(t0); } }
    void WatchPause(double t)      // inside lk, ~5 times a second
    {
        bool on = Cap != null && (Advised || (state == Listening || state == Learning) && songStart.Count >= PostNotes);
        if (!on) { pauseFrom = double.NaN; return; }
        if (Cap.Paused) { if (double.IsNaN(pauseFrom)) { pauseFrom = t; Say(t, "Pause menu"); } return; }
        if (double.IsNaN(pauseFrom)) return;
        pauseEnd = t; pauseLen = t - pauseFrom; pauseFrom = double.NaN; afterPause = true; post.Clear();
        Say(t, string.Format(CultureInfo.InvariantCulture, "Pause menu closed after {0:0.0} s", pauseLen));
    }

    int PostFit(double o) { int n = 0; foreach (var p in post) if (LaneMatch(p.Key + TravelS - t0 - o, p.Value, null)) n++; return n; }
    int StartFit(double o)         // post notes matching the take's first notes shifted by o (same lane, 60 ms)
    {
        int n = 0;
        foreach (var p in post)
            foreach (var s in songStart)
                if (s.Value == p.Value && Math.Abs(p.Key - o - s.Key) <= 0.06) { n++; break; }
        return n;
    }
    bool AfterPause()              // inside lk, from PostNotes notes on; true = started over with advice (the notes went in)
    {
        int need = (int)Math.Ceiling(0.7 * post.Count);
        if (!Advised)
        {   // recognising or learning: no plan, the song's own start
            if (state != Listening && state != Learning || songStart.Count < PostNotes) { afterPause = false; return false; }
            double o0 = post[0].Key - songStart[0].Key; int nS = -1;
            for (double o = o0 - 3; o <= o0 + 3; o += 0.01) nS = Math.Max(nS, StartFit(o));
            if (nS >= need)
            {
                afterPause = false;
                Say(post[0].Key, string.Format(CultureInfo.InvariantCulture, "The song was started over from the pause menu ({0} of {1} notes fit its start): the take starts again at {2:0.0} s", nS, post.Count, pauseEnd));
                Cap.StartFrom(pauseEnd);
                songStart.Clear(); songStart.AddRange(post);
                if (state == Listening) { early.Clear(); early.AddRange(post); }
            }
            else if (post.Count >= 30) afterPause = false;      // the song went on
            return false;
        }
        double oR = corr; int nR = -1;
        for (double o = corr - 4; o <= corr + pauseLen + 2; o += 0.01) { int n = PostFit(o); if (n > nR) { nR = n; oR = o; } }
        double o1 = post[0].Key + TravelS - t0 - nt[0]; int nA = -1;
        for (double o = o1 - 3; o <= o1 + 3; o += 0.01) nA = Math.Max(nA, PostFit(o));
        if (nA >= need && nA >= nR + 3)
        {
            afterPause = false;
            Say(post[0].Key, string.Format(CultureInfo.InvariantCulture, "The song was started over from the pause menu ({0} of {1} notes fit its start, {2} the song going on): the advice starts over", nA, post.Count, nR));
            Cap.StartFrom(pauseEnd);
            var notes = new List<KeyValuePair<double, int>>(post);
            songStart.Clear(); songStart.AddRange(post);
            SetPlan(flawless, true);                         // t0 = NaN: the first of these notes sets the clock again
            foreach (var p in notes) ScreenNote(p.Key, p.Value);
            return true;
        }
        if (nR >= need && nR >= nA + 3)
        {   // the song went on
            afterPause = false;
            if (Math.Abs(oR - corr) > 0.3)
            {   // the pause moved the clock
                hist.Clear(); foreach (var p in post) hist.Add(new KeyValuePair<double, int>(p.Key + TravelS - t0, p.Value));
                Say(post[0].Key, string.Format(CultureInfo.InvariantCulture, "After the pause the notes fit {0:+0.00;-0.00} s off: the clock is moved", oR - corr));
                corr = oR; Resync();
            }
        }
        else if (post.Count >= 30) afterPause = false;        // undecided: left to the usual sync
        return false;
    }
    // the best offset within 8 s of `around` (10 ms steps), or the best one at least 0.3 s away from `away`
    void Wide(double around, ref double bestO, ref int bestN, double away = double.NaN)
    {
        for (double o = around - 8; o <= around + 8.0001; o += 0.01)
        {
            if (!double.IsNaN(away) && Math.Abs(o - away) < 0.3) continue;
            int n = 0;
            foreach (var h in hist) if (LaneMatch(h.Key - o, h.Value, null)) n++;
            if (n > bestN) { bestN = n; bestO = o; }
        }
    }

    // the offset in [from, to] where the most of hist hit a note of their lane; ties: the one nearest to corr
    void Search(double from, double to, ref double bestO, ref int bestN)
    {
        for (double o = from; o <= to + 0.0001; o += 0.005)
        {
            int n = 0;
            foreach (var h in hist) if (LaneMatch(h.Key - o, h.Value, null)) n++;
            if (n > bestN || (n == bestN && Math.Abs(o - corr) < Math.Abs(bestO - corr))) { bestN = n; bestO = o; }
        }
    }

    // a note crossed the scan row (screen sync): it reaches the hit line TravelS later
    void OnScreenNote(double ts, int lane)
    {
        List<KeyValuePair<double, int>> check = null;
        lock (lk)
        {
            if (state != Fixed)
            {
                takeNotes++;
                if (Cap != null && Cap.Watch != null) Cap.Watch.Note();
                if (state == Listening || (state == Learning && plan == null))
                {
                    if (early.Count < 400) early.Add(new KeyValuePair<double, int>(ts, lane));
                    int n = early.Count;
                    if (state == Listening && (n == 10 || n == 15 || n == 20 || n == 30)) check = new List<KeyValuePair<double, int>>(early);
                }
            }
            if (state != Fixed && !afterPause && songStart.Count < 60) songStart.Add(new KeyValuePair<double, int>(ts, lane));
            bool fed = false;
            if (afterPause && Cap != null && Cap.Rings >= Cap.MinRings)      // flashes before the highway is back are no notes
            {
                post.Add(new KeyValuePair<double, int>(ts, lane));
                if (post.Count >= PostNotes) fed = AfterPause();             // started over in Advice: these notes went in already
            }
            if (armed && !fed) ScreenNote(ts, lane);
        }
        if (check == null) return;
        if (SyncOcr) ByNotes(check, ts); else ThreadPool.QueueUserWorkItem(o => ByNotes(check, ts));
    }

    void ScreenNote(double ts, int lane)       // inside lk, a plan is running
    {
        double hit = ts + TravelS; screenT = ts;
        if (!screenSeen)
        {   // the screen takes over from the presses (if they started the clock): the search starts afresh
            screenSeen = true; hist.Clear(); locked = false;
        }
        if (double.IsNaN(t0)) { t0 = hit; return; }                 // first note of the song
        hist.Add(new KeyValuePair<double, int>(hit - t0, lane));
        if (hist.Count > 24) hist.RemoveAt(0);
        Resync();
    }

    int Nearest(double t)
    {
        int i = Array.BinarySearch(nt, t);
        if (i >= 0) return i;
        i = ~i;
        if (i == 0) return 0;
        if (i >= nt.Length) return nt.Length - 1;
        return (t - nt[i - 1] < nt[i] - t) ? i - 1 : i;
    }

    double Now() { return sw.Elapsed.TotalSeconds - t0 - corr; }

    // ---------------------------------------------------------------- automatic mode
    // Waiting (no song) -> Listening (the highway is on: which song is it?) -> Advice (a known song: its plan runs) or
    // Learning (a new song, F8, or notes that do not fit the plan: the take is analysed afterwards) -> After (the song is
    // over, the results screen is still being recorded) -> Waiting.
    public static List<SongPlan> Songs = new List<SongPlan>();
    public static string SongsDir = "", DataDir = "", Variant = "";
    public static bool DryRun, SyncOcr, Verbose;      // tests (--replay): no take is kept or analysed; wait for each OCR; print every reading (--log too)
    public static double TimeShift;                   // tests: printed times are capture-file times
    public static bool OcrOn;                         // the OCR worker runs (Ocr.cs)
    public static List<double[]> ReplayKeys; int keyIdx;    // tests: the take's recorded keys are pressed again
    public static FcapReplay ReplaySrc;               // tests (--replay without --fast): the window closes at the end of the file
    public static readonly BlockingCollection<OcrJob> OcrJobs = new BlockingCollection<OcrJob>();
    const int Fixed = -1, Waiting = 0, Listening = 1, Advice = 2, Learning = 3, After = 4;
    volatile int state = Fixed;
    readonly List<KeyValuePair<double, int>> early = new List<KeyValuePair<double, int>>();      // screen notes before the song is known
    readonly List<KeyValuePair<double, int>> earlyKeys = new List<KeyValuePair<double, int>>();  // key presses before that
    SongMatch match; bool byText, forceLearn, fixedLearn;
    double songT, endT, ocrT, screenT; int takeNotes, statsHits; string note = "", lastResult = "", hudRead = "";
    readonly HashSet<string> hudTexts = new HashSet<string>(); double roadT; int otherText;      // EndCheck: the artist and title read, the highway last seen

    static void Say(double t, string msg)
    {
        string at = Verbose ? (t - TimeShift).ToString("0.00", CultureInfo.InvariantCulture).PadLeft(7) : DateTime.Now.ToString("HH:mm:ss");
        Log.Line("[" + at + "] " + msg);
    }

    void WireAuto()
    {
        state = Waiting;
        Cap.LanesNow = () => state == Learning;       // the whole highway only for songs being learned (dense lifts), ~35 MB a song
        Cap.Watch = new SongWatch();
        Cap.NewPath = () =>
        {
            string stamp = DateTime.Now.ToString("yyyyMMdd_HHmmss"), p = Path.Combine(DataDir, "live_" + stamp + ".fcap");
            for (int i = 2; File.Exists(p); i++) p = Path.Combine(DataDir, "live_" + stamp + "_" + i + ".fcap");
            return p;
        };
        Cap.SongStart = OnSongStart; Cap.SongEnd = OnSongEnd; Cap.Tick = OnTick; Cap.TakeClosed = OnTakeClosed;
        Analyses.Done = OnAnalysed;
    }

    void OnSongStart(double t)
    {
        lock (lk)
        {
            state = forceLearn ? Learning : Listening; fixedLearn = forceLearn; forceLearn = false;
            armed = false; plan = null; byText = false; note = fixedLearn ? "learning it again (F8)" : ""; againFolder = "";
            if (!double.IsNaN(NewTravelS)) { TravelS = NewTravelS; NewTravelS = double.NaN; }
            early.Clear(); earlyKeys.Clear(); songStart.Clear(); afterPause = false; pauseFrom = double.NaN; match = new SongMatch(Songs);
            songT = t; ocrT = -1e9; endT = double.NaN; takeNotes = 0; statsHits = 0; hudRead = ""; hudTexts.Clear(); roadT = t; otherText = 0;
        }
        Say(t, "Song started" + (fixedLearn ? ": learning it again (F8)" : ""));
    }

    // the song is known: its plan runs from here; the notes and presses seen so far set its clock
    void Choose(SongPlan p, bool fromText, double t, string how)
    {
        SetPlan(p, true);
        state = Advice; armed = true; byText = fromText; note = "";
        Say(t, "Recognised " + how + ": " + p.Label + "  [" + p.Folder + "]" +
               (p.Variant != Variant ? " - no " + Variant + " plan, using the best one" : "") + (p.Complete ? "" :
               " - its plan is incomplete (" + (p.Problem != "" ? p.Problem : "see plan.txt") + "): advice from it anyway, F8 = learn the song again"));
        var seen = early.ToArray(); var keys = earlyKeys.ToArray();
        early.Clear(); earlyKeys.Clear();
        foreach (var e in seen) { if (plan != p) break; ScreenNote(e.Key, e.Value); }      // Mismatch drops the plan
        foreach (var k in keys) { if (plan != p) break; Press(k.Value, k.Key); }
        bool again; lock (LearnAgain) again = LearnAgain.Contains(p.Folder);
        if (again && plan == p) { againFolder = p.Folder; AutoF8(t); }      // marked in the main window
    }

    void Mismatch()          // inside lk: the plan named by the HUD text does not fit the notes on the screen
    {
        Say(screenT, "The notes on the screen do not fit the plan of " + plan.Folder +
            " (another difficulty?): no advice, learning the song");
        state = Learning; armed = false; plan = null; byText = false; fixedLearn = true; note = "notes do not match the plan";
    }

    void ByNotes(List<KeyValuePair<double, int>> seen, double t)
    {
        double best, second; SongPlan p;
        try { p = match.Notes(seen, out best, out second); } catch (Exception e) { Log.Line("Note match: " + e.Message); return; }
        lock (lk)
        {
            if (state != Listening) return;
            string fit = string.Format(CultureInfo.InvariantCulture, "{0:0}% of the first {1} notes fit, next chart {2:0}%", best * 100, seen.Count, second * 100);
            if (p != null) Choose(p, false, t, "from the notes (" + fit + ")");
            else if (seen.Count >= 20)
            {
                state = Learning; note = "";
                Say(t, "Unknown song (" + (Songs.Count == 0 ? "no songs known yet" : "best chart: " + fit) + "): learning it - no Overdrive, complete every phrase");
            }
            else if (Verbose || SaveLog) Say(t, "Notes: not sure yet (" + fit + ")");
        }
    }

    OcrJob Strip(byte[] data, CapRegion r, int row0, int row1, int scale, bool mask, int bx, int by, OcrJob job)
    {
        if (data == null || r == null || data.Length != r.Bytes) return job;
        int W, H;
        job.Add(HudLook.OcrImage(data, r.X1 - r.X0, 0, row0, r.X1 - r.X0, Math.Min(row1, r.Rows), scale, mask, bx, by, out W, out H), W, H);
        return job;
    }

    // Is the song over although something white is still where its title was? (The stage after a song can be bright:
    // Alien Boy, 2026-12-17: the song never ended and the next one was played as its rest.) Without the highway:
    // the plan's last note is played, or five readings in a row show neither the artist nor the title, or 60 s are gone.
    OcrJob EndCheck(double t)     // inside lk
    {
        if (state < Listening || state > Learning || Cap.SongOver) return null;
        if (Cap.Rings >= Cap.MinRings || Cap.Paused) { roadT = t; otherText = 0; return null; }
        if (t - roadT < Recorder.NoHighwayS) return null;
        bool synced = state == Advice && plan != null && locked && !double.IsNaN(t0);
        if (synced ? t - t0 - corr > nt[nt.Length - 1] + 2 : t - roadT >= 60) { Cap.SongOver = true; return null; }
        if (synced || !OcrOn || !Cap.HasHudText || hudTexts.Count == 0 || t - ocrT < 1.0) return null;
        ocrT = t; return HudJob(t, OnEndRead);
    }

    void OnEndRead(OcrJob job)    // OCR thread
    {
        if (job.Texts.Length < 2) return;
        lock (lk)
        {
            if (state < Listening || state > Learning || job.T < songT) return;
            string a = SongMatch.Slug(job.Texts[0]), b = SongMatch.Slug(job.Texts[1]); bool same = false;
            foreach (var x in hudTexts) same |= SongMatch.Alike(x, a) || SongMatch.Alike(x, b);
            if (same) otherText = 0; else if (++otherText >= 5) Cap.SongOver = true;
        }
    }

    // artist (rows y 700-728) and title (728-762) as black on white, the instrument in its colours
    OcrJob HudJob(double t, Action<OcrJob> then)
    {
        var job = new OcrJob { T = t, Then = then };
        var r = Cap.HudTextRegion; int split = r != null ? Math.Max(1, Math.Min(r.Rows - 1, 728 - r.Y0)) : 0;
        Strip(Cap.HudText, r, 0, split, 3, true, 90, 20, job);
        Strip(Cap.HudText, r, split, 9999, 3, true, 90, 20, job);
        Strip(Cap.HudInstrument, Cap.HudInstrumentRegion, 0, 9999, 2, false, 40, 20, job);
        return job.Images.Count < 3 ? null : job;
    }

    bool Naming { get { return state == Listening || (state == Learning && plan == null && !fixedLearn); } }

    void OnTick(double t)         // capture thread, ~5 times a second
    {
        OcrJob job = null; bool close = false;
        if (RestartAt >= 0 && t - TimeShift >= RestartAt) { RestartAt = -1; OnPress(AgainVk, t); }
        lock (lk)
        {
            while (ReplayKeys != null && keyIdx < ReplayKeys.Count && ReplayKeys[keyIdx][0] + TimeShift <= t)
            {   // tests: the take's own presses (Overdrive and lanes), as the key hook would give them
                var kk = ReplayKeys[keyIdx++]; int vk = (int)kk[1];
                if (kk[2] > 0 && (vk == odVk || Array.IndexOf(laneVk, vk) >= 0)) OnPress(vk, kk[0] + TimeShift);
            }
            WatchPause(t);
            CheckBar(t);
            job = EndCheck(t);
            if (job == null && (Naming || state == Learning && hudTexts.Count < 6) && Cap.Rings >= Cap.MinRings && OcrOn && Cap.HasHudText && t - ocrT >= 1.0 && t - songT < 40)
            {
                ocrT = t; job = HudJob(t, OnHudRead);
            }
            else if (state == After)
            {
                if (t - endT >= 240) close = true;       // nobody opened the results
                else if (OcrOn && t - ocrT >= 2.0 && t - endT >= Recorder.NoHighwayS)
                {
                    ocrT = t; job = Strip(Cap.Results, Cap.ResultsRegion, 0, 9999, 2, true, 90, 30, new OcrJob { T = t, Then = OnResultsRead });
                    if (job.Images.Count < 1) job = null;
                }
            }
        }
        if (close) Cap.CloseTake();
        if (job == null) return;
        OcrJobs.Add(job);
        if (SyncOcr) job.Ready.WaitOne(10000);
    }

    void OnHudRead(OcrJob job)    // OCR thread
    {
        if (job.Texts.Length < 3) return;
        lock (lk)
        {
            if (state != Listening && state != Learning) return;
            for (int i = 0; i < 2; i++) { string x = SongMatch.Slug(job.Texts[i]); if (x.Length >= 3) hudTexts.Add(x); }      // EndCheck
            if (!Naming) return;
            hudRead = job.Texts[1].Trim();
            var p = match.Text(job.Texts[0], job.Texts[1], job.Texts[2]);
            if (Verbose || SaveLog) Say(job.T, "HUD: '" + job.Texts[0] + "' / '" + job.Texts[1] + "' / '" + job.Texts[2] + "'" + (p != null ? " -> " + p.Folder : ""));
            if (p != null) Choose(p, true, job.T, "from the HUD text");
        }
    }

    void OnResultsRead(OcrJob job)    // the STATS panel of the results screen is up: a few records of it, then the take is done
    {
        bool close = false;
        lock (lk)
        {
            if (Verbose || SaveLog) Say(job.T, "Results: '" + (job.Texts.Length > 0 ? Clip(job.Texts[0], 70) : "") + "'");
            if (state != After || job.Texts.Length < 1 || job.Texts[0].ToLowerInvariant().IndexOf("total notes") < 0) return;
            if (++statsHits == 3) { close = true; Say(job.T, "Results screen read"); }    // 2 s apart: 3 records for hud.read_results
        }
        if (close) Cap.CloseTake();
    }

    void OnSongEnd(double t, bool dropped)      // capture thread; the take stays open for the results screen
    {
        string rep = "";
        lock (lk)
        {
            if (state == Waiting) { Cap.TakeMode = "drop"; Cap.CloseTake(); return; }      // F9 came at the same moment
            bool play = state == Advice;
            if (play && !double.IsNaN(t0))
            {
                Say(t, string.Format(CultureInfo.InvariantCulture, "Song ended: {0} (first note at {1:0.000}, sync {2} {3})", plan.Folder,
                    t0 + corr - TimeShift, raw.Count, screenSeen ? "screen notes" : "presses"));
                Save(); rep = BuildReport();
                var m = Regex.Match(rep, @"on time[^\n]*: (\d+/\d+)");
                lastResult = plan.Title + (m.Success ? ": Overdrive on time " + m.Groups[1].Value : ": finished");
            }
            else Say(t, "Song ended" + (dropped || takeNotes < 20 ? " (no song was played)" : ""));
            armed = false; endT = t; ocrT = t; statsHits = 0;
            if (dropped || takeNotes < 20) { Cap.TakeMode = "drop"; Cap.CloseTake(); state = Waiting; }
            else if (!play)
            {
                Cap.TakeMode = DryRun ? "drop" : "learn"; state = After;
                lastResult = "";
                if (!DryRun && againFolder != "") lock (LearnAgain) LearnAgain.Remove(againFolder);
            }
            else { Cap.TakeMode = SaveLog && !DryRun ? "play" : "drop"; Cap.CloseTake(); state = Waiting; }      // a known song needs no results: nothing is recorded any more
            plan = null;
        }
        if (rep != "" && !rep.StartsWith("No song")) Log.Line(rep);
    }

    void OnTakeClosed(string path, string mode)      // the take's writer thread; the file is closed
    {
        lock (lk) if (state == After) state = Waiting;
        if (mode == "learn") Analyses.Add(path);
        else if (mode == "play") Log.Line("Screen strips: " + path);
        else try { File.Delete(path); } catch { }
    }

    void OnAnalysed(string file, string json)        // analysis thread
    {
        string text = IsChart(file) ? Path.GetFileName(file) + ": its plan is in the log" : "Analysis of " + Path.GetFileName(file) + " failed (see the log)";
        try
        {
            if (json != null)
            {
                var d = (Dictionary<string, object>)new JavaScriptSerializer().DeserializeObject(json);
                Func<string, string> get = k => { object v; return d.TryGetValue(k, out v) && v != null ? v.ToString() : ""; };
                string st = get("status"), msg = get("message");
                text = get("title") + ": " + (get("kept") == "True" ? msg
                     : st == "ok" ? "learned, " + get("notes") + " notes, " + get("phrases") + " phrases"
                     : st == "unchecked" ? "learned - " + msg
                     : st == "incomplete" ? "learned, INCOMPLETE - " + msg + " (advice anyway, F8 = learn again)"
                     : "analysis failed - " + msg);
            }
        }
        catch (Exception e) { text += ": " + e.Message; }
        ReloadSongs();
        double tr = TravelS;         // a learned take measures it: the highway speed is a setting of the game
        try { tr = global::Capture.Travel(SongsDir); } catch (Exception e) { Log.Line("Note travel: " + e.Message); }
        if (tr != 0 && tr != TravelS) Log.Line(string.Format("Note travel {0:N0} ms from the next song on (was {1:N0} ms).", tr * 1000, TravelS * 1000));
        lock (lk) { lastResult = text; if (tr != 0) NewTravelS = tr; }
        Log.Line(); Log.Line(text + "   (" + Songs.Count + " songs known)");
    }

    void AutoF8(double ts)       // inside lk
    {
        if (state == After) { Cap.CloseTake(); Say(ts, "F8: not waiting for the results screen"); return; }
        if (state == Waiting) { forceLearn = !forceLearn; return; }
        if (state == Learning && fixedLearn) return;
        Say(ts, "F8: learning this song again (no advice)");
        bool countdown = state == Advice && plan != null && plan.Lost.Length > 0 && !double.IsNaN(t0);
        state = Learning; byText = false; fixedLearn = true; note = "learning it again (F8)";
        if (countdown) cues = new List<KeyValuePair<double, int>>();   // the plan stays for the countdown to its lost phrases
        else { armed = false; plan = null; }
    }

    void StartOver(double ts)    // F9 (inside lk): this try is given up, back to Waiting
    {
        if (state == Waiting) { forceLearn = false; return; }
        if (state == After) { Cap.CloseTake(); Say(ts, "F9: not waiting for the results screen"); return; }
        Say(ts, "F9: this try is given up, waiting for the song to start again");
        state = Waiting; armed = false; plan = null; byText = false; note = ""; lastResult = ""; againFolder = "";
        Cap.Restart();
    }

    void AutoClosing()           // F10
    {
        lock (lk)
        {
            if (Cap == null || Cap.Watch == null || !Cap.Watch.InSong) return;
            // a song is still running: a part of a song is no chart
            bool play = state == Advice;
            if (play) { Save(); string rep = BuildReport(); if (!rep.StartsWith("No song")) Log.Line(rep); }
            else if (Cap.Recording) Log.Line("The take in progress is dropped (F10 before the song ended).");
            Cap.TakeMode = play && SaveLog && !DryRun ? "play" : "drop";
        }
    }

    // test (--replay FILE --fast): the automatic mode fed by a capture file as fast as it reads, without a window
    public static void RunReplay(int[] lanes, int od, FcapReplay src)
    {
        var f = new OdOverlay(); f.laneVk = lanes; f.odVk = od; f.odName = "OD";
        if (ScreenSync) Live.OnNote = f.OnScreenNote;
        f.WireRing();
        f.WireMarks(); f.WireAuto(); Cap.Start();
        while (!src.Ended) Thread.Sleep(20);
        Thread.Sleep(300);
        f.AutoClosing();
        Cap.Stop();
        if (MarkLog != "") File.WriteAllText(MarkLog, f.markLog.ToString());
        if (Marks) Log.Line(string.Format(CultureInfo.InvariantCulture, "The frame is drawn {0:0} ms ahead (seen in {1} pictures). Following the notes: {2:0.00} ms per picture, at most {3:0.0} ms.", MarkPainter.Lead * 1000, f.behind.Count, f.trackMs / Math.Max(1, f.trackN), f.trackMax));
    }

    // ---------------------------------------------------------------- the marks on the highway (Highway.cs)
    public static bool Marks = true, ShowBadge = true; public static string MarkLog = ""; public static double RestartAt = -1;      // tests
    readonly NoteTracker track = new NoteTracker(); SongPlan tracked; readonly StringBuilder markLog = new StringBuilder("t,tau,lane,late,target_late,sees,speed\n");
    readonly List<double> behind = new List<double>();       // the frame against the note in the captured pictures, for the log
    double trackMs, trackMax; int trackN;          // what following the notes costs per picture, for the report
    static int leadSeen;                     // pictures the lead was measured in since the program started
    const double TravelAt1 = 0.309;          // the measured note travel at track speed 1 (only the first guess of the speed)

    // a plan runs and the screen keeps its clock
    bool Marking { get { return armed && plan != null && (state == Fixed || state == Advice) && ScreenSync && screenSeen && locked && !double.IsNaN(t0); } }

    void WireMarks()
    {
        if (!Marks || !ScreenSync || Cap == null || Cap.Lanes == null) return;
        Cap.LanesOn = () => state == Fixed || state == Listening || state == Advice;
        var src = Cap.Source as FcapReplay; MarkPainter test = null; var delay = new Queue<KeyValuePair<double, Marks>>();       // a test screen shows our picture 33 ms late
        if (src != null && SyncOcr) { test = new MarkPainter(odName); src.Over = test.Over; }
        else MarkPainter.Run(odName, () => sw.Elapsed.TotalSeconds, LookAt, () => running);
        Cap.OnLanes = (t, d) =>
        {
            long c0 = Stopwatch.GetTimestamp();
            try { lock (lk)
            {
                if (!track.Look(d)) return;
                if (!Marking) tracked = null;
                else
                {
                    if (tracked != plan) { tracked = plan; behind.Clear(); trackMs = trackMax = 0; trackN = 0; track.Reset(TravelAt1 / TravelS); }
                    int k = Target(t), aim = k < 0 || (aHold != null && k < aHold.Length && aHold[k]) ? -1 : Array.BinarySearch(nt, aNextT[k]);
                    track.Follow(t, nt, t0 + corr - TravelS, noteMask, Math.Max(-1, aim));
                    if (track.Sees)
                    {   // our frame and the note in one picture: the difference goes into the lead, slowly
                        double b = MarkPainter.Behind(d, aNextL[k], (t - aNextT[k] - (t0 + corr - TravelS) - track.TargetLate) * track.Speed) / track.Speed;
                        if (!double.IsNaN(b)) { MarkPainter.Lead = Math.Max(0, Math.Min(0.08, MarkPainter.Lead + (leadSeen++ < 30 ? 0.15 : 0.05) * b)); behind.Add(b); }
                    }
                }
            } }
            finally
            {
                double ms = (Stopwatch.GetTimestamp() - c0) * 1000.0 / Stopwatch.Frequency;
                trackMs += ms; trackN++; if (ms > trackMax) trackMax = ms;
            }
            if (test == null) return;
            delay.Enqueue(new KeyValuePair<double, Marks>(t, LookAt(t + MarkPainter.Lead)));
            if (t - delay.Peek().Key < 0.0167 - 1e-4) return;          // + the next picture = 33 ms
            Marks m = delay.Dequeue().Value; while (delay.Count > 0 && t - delay.Peek().Key >= 0.0167 - 1e-4) m = delay.Dequeue().Value;
            test.Draw(m);
            if (MarkLog != "" && !double.IsNaN(m.Tau))
                markLog.AppendLine(string.Format(CultureInfo.InvariantCulture, "{0:0.0000},{1:0.0000},{2},{3:0.0000},{4:0.0000},{5},{6:0.000}",
                    t + 1 / 60.0 - TimeShift, m.Tau, m.Lane, track.Late, track.TargetLate, track.Sees ? 1 : 0, track.Speed));
        };
    }

    double Pressed(int k)       // the Overdrive press of activation k (song time), NaN = none yet
    {
        double b = double.NaN;
        foreach (var o in odPress) if (Math.Abs(o - aNextT[k]) < 1.5 && (double.IsNaN(b) || Math.Abs(o - aNextT[k]) < Math.Abs(b - aNextT[k]))) b = o;
        return b;
    }

    int Target(double t)        // the next activation whose note is still on the highway or to come
    {
        for (int k = 0; k < aNextT.Length; k++) if ((t - (t0 + corr + aNextT[k] - TravelS) - track.TargetLate) * track.Speed < Highway.Last) return k;
        return -1;
    }

    Marks LookAt(double t)
    {
        var m = new Marks { Tau = double.NaN };
        lock (lk)
        {
            if (!Marking || tracked != plan) return m;
            double shift = t0 + corr - TravelS; int k = Target(t);
            if (k >= 0 && double.IsNaN(Pressed(k)))
            {
                double tau = (t - aNextT[k] - shift - track.TargetLate) * track.Speed;
                if (tau > Highway.First && tau < Highway.Last) { m.Tau = tau; m.Lane = aNextL[k]; }
            }
        }
        return m;
    }

    // ---------------------------------------------------------------- drawing
    static readonly Font Big = new Font("Segoe UI", 20, FontStyle.Bold);
    static readonly Font Mid = new Font("Segoe UI", 12);
    static readonly Font Small = new Font("Segoe UI", 9);

    static string Clip(string s, int n) { return s.Length <= n ? s : s.Substring(0, n - 1) + "…"; }
    static string Mmss(double s) { return string.Format(CultureInfo.InvariantCulture, "{0:0}:{1:00}", Math.Floor(s / 60), Math.Floor(s % 60)); }

    // -> true when the automatic mode drew the window (false: a plan is running, the caller draws it)
    bool DrawAuto(Graphics g)
    {
        double nowC = sw.Elapsed.TotalSeconds;
        Func<string, string, string> c = (full, small) => Compact ? small : full;      // the small window holds ~28 characters
        string busy = Analyses.Running != "" ? c("analysing the last song ", "analysing ") + Analyses.Percent + " %" : "";
        if (state == Waiting)
        {
            Txt(g, "Waiting for a song", Mid, Color.White, 12, 8);
            Txt(g, forceLearn ? c("the next song is LEARNED again (F8 = no)", "next song: LEARN (F8 = no)")
                              : Songs.Count + c(" songs known   F8 = learn again", " songs   F8 = learn again"), Small,
                forceLearn ? Color.Gold : Color.Gray, 14, 36);
            string info = busy != "" ? busy : lastResult, first = Fit(g, info, Small, true);
            Txt(g, first, Small, Color.Silver, 14, 56);
            if (first.Length < info.Length) Txt(g, Fit(g, info.Substring(first.Length).TrimStart(), Small, false), Small, Color.Silver, 14, 74);
            if (!Compact) Txt(g, "F10 = close", Small, Color.Gray, 14, 154);
            return true;
        }
        if (state == Listening)
        {
            Txt(g, "Listening ...", Mid, Color.White, 12, 8);
            Txt(g, Fit(g, hudRead != "" ? "reads: " + hudRead : early.Count + " notes seen", Small, false), Small, Color.Gray, 14, 36);
            Txt(g, c("no Overdrive until the song is known   F9 = start over", "F9 = start over"), Small, Color.Gray, 14, 56);
            return true;
        }
        if (state == After)
        {
            Txt(g, "Song finished", Mid, Color.White, 12, 8);
            Txt(g, c("open the results (STATS) now", "open STATS now"), Small, Color.Gold, 14, 36);
            Txt(g, statsHits > 0 ? "reading the results ..." : c("F8 = do not wait for the results", "F8 = do not wait"), Small, Color.Gray, 14, 56);
            if (busy != "") Txt(g, busy, Small, Color.Gray, 14, 74);
            return true;
        }
        if (state != Learning) return false;
        Txt(g, "LEARNING  " + Mmss(Math.Max(0, Cap.LastT - songT)), Mid, Color.FromArgb(255, 90, 90), 12, 8);
        Txt(g, c("no Overdrive - complete every phrase", "no Overdrive, every phrase"), Small, Color.Silver, 14, 36);
        string line = note != "" ? note : c("then open the results (STATS)", "then open STATS"); Color lc = Color.Gray;
        if (plan != null && !double.IsNaN(t0) && plan.Lost.Length > 0)
        {   // the phrases that were lost last time: a countdown, so they get the attention now
            double now = Now();
            foreach (int k in plan.Lost)
            {
                if (k < 1 || k > plan.Phrases.Length || plan.Phrases[k - 1][1] < now - 0.3) continue;
                double dt = plan.Phrases[k - 1][0] - now;
                if (dt > 0) line = string.Format(CultureInfo.InvariantCulture, c("phrase {0} (lost last time) in {1:0} s", "phrase {0} (lost) in {1:0} s"), k, Math.Ceiling(dt));
                else { line = "PHRASE " + k + c(" NOW - hit every glowing note", " NOW - every note"); lc = Color.Gold; }
                break;
            }
        }
        Txt(g, Fit(g, line, Small, false), Small, lc, 14, 56);
        Txt(g, "F9 = start over   F10 = close", Small, Color.Gray, 14, Compact ? 76 : 154);
        return true;
    }

    // the text cut to the window's width: at a space (the rest goes on the next line) or with "…"
    string Fit(Graphics g, string s, Font f, bool atSpace)
    {
        float max = ClientSize.Width - 22;
        if (g.MeasureString(s, f).Width <= max) return s;
        int n = s.Length;
        while (n > 1 && g.MeasureString(s.Substring(0, n) + (atSpace ? "" : "…"), f).Width > max) n--;
        if (!atSpace) return s.Substring(0, n) + "…";
        int sp = s.LastIndexOf(' ', n - 1);
        return s.Substring(0, sp > 0 ? sp : n);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
        lock (lk)
        {
            if (state != Fixed && DrawAuto(g)) return;
            if (!armed) { Txt(g, Compact ? "F8 = get ready" : "F8 = get ready (before the song starts)", Mid, Color.White, 14, 14); Txt(g, "F10 = close", Small, Color.Gray, 14, 50); return; }
            if (double.IsNaN(t0) && Compact) { Txt(g, "Ready", Big, Color.White, 10, 10);
                Txt(g, state == Fixed ? "first note: " + LaneName[nl[0]] : Clip(plan.Title, 30), Mid, Color.Silver, 14, 60); return; }
            if (double.IsNaN(t0)) { Txt(g, state == Fixed ? "Ready – play the first note" : Clip("Ready – " + plan.Title, 34), Big, Color.White, 14, 10);
                Txt(g, "first note: " + LaneName[nl[0]] + (state == Fixed ? "   (F8 = restart, F10 = close)" : "   (F9 = start over, F10 = close)"), Mid, Color.Silver, 14, 56); return; }
            double now = Now();
            int k = -1;
            for (int i = 0; i < aT.Length; i++) if (aT[i] > now - 0.4) { k = i; break; }
            if (now > nt[nt.Length - 1] + 2.0)    // log is saved only after the LAST NOTE
            {
                if (Compact) { Save(); Txt(g, "Done", Big, Color.White, 10, 10); Txt(g, (SaveLog ? "log saved" : "song finished") + (state == Fixed ? " (F8 / F10)" : ""), Small, Color.Gray, 14, 60); }
                else Summary(g, now);
                return;
            }
            if (k < 0) { Txt(g, "No more activations – finish the song", Mid, Color.Silver, 14, 14);
                         Txt(g, string.Format(CultureInfo.InvariantCulture, "end in {0:0} s", nt[nt.Length - 1] + 2.0 - now), Small, Color.Gray, 14, 50);
                         PlanBadge(g, now); return; }
            if (Compact) DrawCompact(g, now, k); else DrawLane(g, now, k);
            PlanBadge(g, now);
        }
    }

    // the plan was computed again after a miss: a small gold "new plan" in the corner for a few seconds, then a gold dot for the
    // rest of the song (the advice no longer is the flawless plan)
    const double BadgeS = 3.0;
    void PlanBadge(Graphics g, double now)
    {
        if (!ShowBadge || double.IsNaN(changedS) || now < changedS) return;
        double age = now - changedS;
        if (age < BadgeS)
        {
            int a = (int)(255 * Math.Min(1.0, (BadgeS - age) / 0.5));         // fades out in its last half second
            const string s = "new plan";
            var sz = g.MeasureString(s, Small);
            float w = sz.Width + 12, h = sz.Height + 4, x = Width - w - 8, y = Height - h - 6;     // bottom right: clear of the texts
            using (var path = new System.Drawing.Drawing2D.GraphicsPath())
            {
                float r = h;
                path.AddArc(x, y, r, r, 90, 180); path.AddArc(x + w - r, y, r, r, 270, 180); path.CloseFigure();
                g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
                using (var b = new SolidBrush(Color.FromArgb(a, 230, 180, 40))) g.FillPath(b, path);
            }
            using (var b = new SolidBrush(Color.FromArgb(a, 25, 20, 10))) g.DrawString(s, Small, b, x + 6, y + 2);
        }
        else
        {
            g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            using (var b = new SolidBrush(Color.FromArgb(200, 230, 180, 40))) g.FillEllipse(b, Width - 16, Height - 15, 7, 7);
        }
    }

    static readonly Font Huge = new Font("Segoe UI", 44, FontStyle.Bold);

    void DrawCompact(Graphics g, double now, int k)
    {
        double dt = aNextT[k] - now, sp = (aSpb != null && aSpb[k] > 0) ? aSpb[k] : 0.38;
        Color c = LaneCol[aNextL[k]];
        double step = Math.Max(1, CountEvery) * sp;
        if (dt > CountClicks * step + 0.15 * step)
        {
            if (WarnS > 0 && dt <= WarnS)    // get-ready phase, matches the low warning tone
                using (var b = new SolidBrush(Color.FromArgb(70, 60, 20))) g.FillRectangle(b, 0, 0, Width, Height);
            Txt(g, string.Format(CultureInfo.InvariantCulture, "OD {0}/{1} in {2:0} s", k + 1, aT.Length, Math.Ceiling(dt)), Mid, Color.Gray, 12, 10);
            using (var b = new SolidBrush(c)) g.FillRectangle(b, 14, 48, 26, 14);
            Txt(g, LaneName[aNextL[k]] + " (after " + LaneName[aPrevL[k]] + ")", Small, Color.Gray, 46, 46);
            if (state == Advice) Txt(g, Fit(g, plan.Complete ? "F9 = start over" : "incomplete, F8 = relearn", Small, false), Small, plan.Complete ? Color.Gray : Color.Gold, 14, 72);
            return;
        }
        if (dt > 0.07)
        {
            int n = (int)Math.Min(CountClicks, Math.Ceiling(dt / step - 0.15));
            if (n < 1) n = 1;
            Txt(g, n.ToString(), Huge, c, 8, 4);
            Txt(g, odName.ToUpper() + ":", Small, Color.Silver, 96, 20);
            Txt(g, LaneName[aNextL[k]], Mid, c, 96, 40);
        }
        else
        {
            using (var b = new SolidBrush(Color.FromArgb(40, 160, 60))) g.FillRectangle(b, 0, 0, Width, Height);
            Txt(g, "NOW", Huge, Color.White, 8, 4);
        }
    }

    void DrawLane(Graphics g, double now, int k)
    {
        double dt = aNextT[k] - now;     // activation = playing this note with the OD key
        Color head = Math.Abs(dt) < 0.07 ? Color.LimeGreen : dt < 1.0 ? Color.Gold : Color.White;
        string when = Math.Abs(dt) < 0.07 ? "NOW!" : dt < 0 ? "" : string.Format(CultureInfo.InvariantCulture, "in {0:0.0} s", dt);
        Txt(g, string.Format("Activation {0}/{1}  {2}", k + 1, aT.Length, when), Big, head, 12, 4);

        if (aHold != null && k < aHold.Length && aHold[k])
            Txt(g, "press " + odName.ToUpper() + " while holding the " + LaneName[aNextL[k]] + " note", Mid, Color.Silver, 14, 44);
        else
            Txt(g, "play the " + LaneName[aNextL[k]] + " note with " + odName.ToUpper() + "  (after " + LaneName[aPrevL[k]] + ")", Mid, Color.Silver, 14, 44);

        // mini highway: time runs right -> left, the white line is "now"
        const float L = 16, R = 584, top = 76, bot = 136; const double back = 0.5, ahead = 2.5;
        Func<double, float> X = t => (float)(L + (t - (now - back)) / (back + ahead) * (R - L));
        using (var b = new SolidBrush(Color.FromArgb(40, 40, 56))) g.FillRectangle(b, L, top, R - L, bot - top);
        // OD window of this activation
        float w0 = Math.Max(L, X(aT[k])), w1 = Math.Min(R, X(aEnd[k]));
        if (w1 > w0) using (var b = new SolidBrush(Color.FromArgb(70, 120, 200, 255))) g.FillRectangle(b, w0, top, w1 - w0, bot - top);
        for (int i = 0; i < nt.Length; i++)
        {
            if (nt[i] < now - back || nt[i] > now + ahead) continue;
            float x = X(nt[i]); float yy = top + 6 + nl[i] * 10;
            using (var b = new SolidBrush(LaneCol[nl[i]])) g.FillRectangle(b, x - 5, yy, 10, 8);
            if (Math.Abs(nt[i] - aNextT[k]) < 1e-6) using (var p = new Pen(Color.White, 2)) g.DrawRectangle(p, x - 7, yy - 2, 14, 12);
        }
        float xt = X(aNextT[k]);
        if (xt >= L && xt <= R) using (var p = new Pen(head, 4)) g.DrawLine(p, xt, top - 4, xt, bot + 4);
        using (var p = new Pen(Color.White, 2)) g.DrawLine(p, X(now), top - 8, X(now), bot + 8);

        string last = "";
        foreach (var o in odPress) if (o > aT[0] - 3) last = Err(o);
        Txt(g, string.Format(CultureInfo.InvariantCulture, "sync {0} {1}, offset {2:+0;-0} ms   {3}", raw.Count, screenSeen ? "notes (screen)" : "presses", corr * 1000,
            last == "" ? "" : "last OD: " + last) + (state == Advice && !plan.Complete ? "   plan incomplete: F8 = learn it again" : ""),
            Small, Color.Gray, 14, 154);
    }

    string Err(double press)
    {
        int k = 0; double best = 1e9;
        for (int i = 0; i < aT.Length; i++) if (Math.Abs(press - aNextT[i]) < best) { best = Math.Abs(press - aNextT[i]); k = i; }
        double ms = (press - aNextT[k]) * 1000;      // vs. the note the activation is played on
        bool ok = Math.Abs(ms) <= 100;
        return string.Format(CultureInfo.InvariantCulture, "#{0} {1:+0;-0} ms {2}", k + 1, ms, ok ? "OK" : ms < 0 ? "early" : "late");
    }

    void Summary(Graphics g, double now)
    {
        Save();
        Txt(g, "Done – activation summary", Mid, Color.White, 12, 4);
        var sb = new StringBuilder();
        for (int i = 0; i < aT.Length; i++)
        {
            double best = double.NaN;
            foreach (var o in odPress) if (Math.Abs(o - aNextT[i]) < 1.5 && (double.IsNaN(best) || Math.Abs(o - aNextT[i]) < Math.Abs(best - aNextT[i]))) best = o;
            sb.Append(double.IsNaN(best) ? string.Format("#{0} –   ", i + 1) : Err(best) + "   ");
            if (i % 4 == 3) sb.Append("\n");
        }
        Txt(g, sb.ToString(), Small, Color.Silver, 12, 32);
        Txt(g, "log: " + savedPath + (state == Fixed ? "   (F8 = next try, F10 = close)" : ""), Small, Color.Gray, 12, 154);
    }

    // ---------------------------------------------------------------- console report (printed after F10)
    public static string Report = "";

    // test without the game: the report for a saved key log (song_time_s,key)
    public static string ReplayReport(SongPlan p, string[] keyTimes, string[] keys)
    {
        var f = new OdOverlay();
        f.SetPlan(p, false); f.armed = true; f.t0 = 0;
        for (int i = 0; i < keys.Length; i++)
        {
            double s = double.Parse(keyTimes[i], CultureInfo.InvariantCulture);
            f.log.Add(new KeyValuePair<double, string>(s, keys[i]));
            if (keys[i] == "OD") f.odPress.Add(s);
        }
        return f.BuildReport();
    }

    string BuildReport()
    {
        lock (lk)
        {
            if (!armed || double.IsNaN(t0) || log.Count == 0) return "No song was played (F8, then the first note starts the clock).";
            string timing = "";
            if (screenSeen)
            {   // how the presses sit against the notes on the screen clock (a constant offset = TravelS is off)
                var res = new List<double>();
                foreach (var kv in log)
                    if (kv.Value != "OD") LaneMatch(kv.Key - t0 - corr, kv.Value[4] - '0', res);
                if (res.Count >= 10)
                {
                    res.Sort();
                    timing = string.Format(CultureInfo.InvariantCulture, "Key presses vs notes (screen clock): median {0:+0;-0} ms over {1} presses\n",
                        res[res.Count / 2] * 1000, res.Count);
                }
            }
            else if (ScreenSync)
            {
                timing = "No note was seen on the screen (is the game at 1920x1080 on the main monitor?): synced from key presses.\n";
            }
            if (behind.Count > 10)
            {
                var v = new List<double>(behind); v.Sort();
                timing += string.Format(CultureInfo.InvariantCulture, "The frame vs the note on the screen: median {0:+0;-0} ms (+ = behind), 10-90 % {1:+0;-0} to {2:+0;-0} ms over {3} pictures, drawn {4:0} ms ahead\n",
                    v[v.Count / 2] * 1000, v[v.Count / 10] * 1000, v[v.Count * 9 / 10] * 1000, v.Count, MarkPainter.Lead * 1000);
            }
            if (trackN > 0) timing += string.Format(CultureInfo.InvariantCulture, "Following the notes: {0:0.00} ms per picture, at most {1:0.0} ms, {2} pictures\n", trackMs / trackN, trackMax, trackN);
            var presses = new List<KeyValuePair<double, int>>();        // song time, lane (-1 = OD key)
            foreach (var kv in log)
                presses.Add(new KeyValuePair<double, int>(kv.Key - t0 - corr, kv.Value == "OD" ? -1 : kv.Value[4] - '0'));
            double lastPress = presses[presses.Count - 1].Key;      // closed early: only the activations that were due
            var sb = new StringBuilder();
            int onTime = 0, due = 0; var acts = new StringBuilder();
            for (int i = 0; i < aT.Length; i++)
            {
                if (aNextT[i] > lastPress + 0.2) break;
                due++;
                double b = double.NaN;
                foreach (var o in odPress) if (Math.Abs(o - aNextT[i]) < 1.5 && (double.IsNaN(b) || Math.Abs(o - aNextT[i]) < Math.Abs(b - aNextT[i]))) b = o;
                if (double.IsNaN(b)) { acts.Append(string.Format("  #{0} not pressed\n", i + 1)); continue; }
                string e = Err(b);
                if (e.EndsWith("OK")) onTime++;
                acts.Append("  " + e + "\n");
            }
            sb.Append(timing);
            sb.AppendLine(string.Format("Overdrive activations on time (+-100 ms): {0}/{1}", onTime, due));
            sb.Append(acts.ToString());
            if (misses.Count > 0)
            {
                sb.AppendLine("Missed notes seen on the multiplier: " + misses.Count);
                foreach (var m in misses) sb.AppendLine("  " + m);
                foreach (var c in changes) sb.AppendLine("  " + c);
                if (flawless != null) sb.AppendLine(string.Format(CultureInfo.InvariantCulture, "  (the flawless plan: {0:N0})", flawless.ScoreOptimal));
            }
            if (SaveLog && savedPath != "") sb.AppendLine("Key log: " + savedPath);
            return sb.ToString().TrimEnd();
        }
    }

    void Save()
    {
        lock (lk)
        {
            if (saved || double.IsNaN(t0) || log.Count == 0) return;
            saved = true;
            if (!SaveLog) { savedPath = "not saved (the setting is off)"; return; }
            savedPath = Path.Combine(logDir, "overlay_log_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".csv");
            var sb = new StringBuilder("song_time_s,key\n");
            foreach (var kv in log)
                sb.AppendFormat(CultureInfo.InvariantCulture, "{0:0.0000},{1}\n", kv.Key - t0 - corr, kv.Value);
            sb.AppendFormat(CultureInfo.InvariantCulture, "# corr_ms={0:0.0} sync_{1}={2} plan={3}\n", corr * 1000, screenSeen ? "screen" : "presses", raw.Count, planFile);
            File.WriteAllText(savedPath, sb.ToString());
        }
    }

    static void Txt(Graphics g, string s, Font f, Color c, float x, float y)
    {
        using (var b = new SolidBrush(c)) g.DrawString(s, f, b, x, y);
    }
}
