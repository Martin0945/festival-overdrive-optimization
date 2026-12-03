<#
Overdrive overlay for Fortnite Festival (nothing to install, Windows PowerShell 5.1).

Usually started via the launchers in the project folder (they add -Compact):
    sh overlay.sh [SONG] [options]          (WSL)
    overlay.cmd [SONG] [options]            (Windows, or double-click = newest song)
Directly:  powershell -ExecutionPolicy Bypass -File overlay.ps1 [-Song NAME | -Json path\overlay.json] [options]
SONG is a folder in songs/ created by `python3 -m festival_od VIDEO`; without it the newest song is used.
Options:   -OdKey Space  -Lanes "D,F,J,K,L"  -X/-Y window position (-1 = default)
           -Compact     small window next to the highway at the hit line: big 3 - 2 - 1 - NOW in the note colour
           -Safe        the safe plan: activations only during a hold or on the first note after a pause
           -Robust      the robust plan: still works when the Overdrive press is up to 50 ms early or late
           -NoSound     no audio count-in (otherwise a warning tone, clicks before the activation and a high tone on the note)
           -AudioLeadMs play sounds this much earlier (Windows audio latency, default 60; raise it if the tone is late)
           -Volume      volume 0-1 (default 0.6)
           -CountEvery  beats between count-in clicks (default 2, about 0.76 s at 158 BPM; 1 = every beat)
           -CountClicks number of clicks before the tone (default 3)
           -WarnS       low warning tone this many seconds before the activation (default 4, 0 = off)

Keys (work while the game has focus):
    F8  = get ready / restart (press it in the lobby or during the countdown before the song)
    F10 = close the overlay
Sync: the first press of D/F/J/K/L after F8 is the first note of the song. Later presses keep fine-tuning the clock
(median offset from the notes). The game must run in Windowed Fullscreen (not exclusive fullscreen).
After the song the overlay shows a summary. With -Log it also saves overlay_log_*.csv (key press times) next to
the JSON file.
#>
param(
    [string]$Song = "",
    [string]$Json = "",
    [string]$OdKey = "Space",
    [string]$Lanes = "D,F,J,K,L",
    [int]$X = -1,
    [int]$Y = -1,
    [switch]$Compact,
    [switch]$NoSound,
    [switch]$Safe,                 # use the safe plan (overlay_safe.json: activations during holds or after pauses)
    [switch]$Robust,               # use the robust plan (overlay_robust.json: tolerates a press 50 ms off)
    [int]$AudioLeadMs = 60,
    [double]$Volume = 0.6,
    [int]$CountEvery = 2,
    [int]$CountClicks = 3,
    [double]$WarnS = 4,
    [double]$DemoAt = -1,          # test: start already synced at this song time, screenshot after 2.5 s, close
    [string]$DemoShot = "",
    [switch]$Log,                  # save overlay_log_*.csv (key press times) next to the JSON file
    [string]$ReplayLog = ""        # test: print the after-song report for a saved overlay_log_*.csv and exit
)

$cs = @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

public class OdOverlay : Form
{
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vk);
    [DllImport("winmm.dll")] static extern uint timeBeginPeriod(uint ms);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    static readonly Color[] LaneCol = { Color.FromArgb(60, 220, 80), Color.FromArgb(235, 50, 60),
        Color.FromArgb(240, 210, 40), Color.FromArgb(50, 160, 245), Color.FromArgb(250, 140, 30) };
    static readonly string[] LaneName = { "green", "red", "yellow", "blue", "orange" };

    double[] nt; int[] nl;
    double[] aT, aLo, aHi, aPrevT, aNextT, aEnd; int[] aPrevL, aNextL;
    int[] laneVk; int odVk; string odName; string logDir;
    const int ArmVk = 0x77, QuitVk = 0x79;   // F8, F10

    readonly Stopwatch sw = Stopwatch.StartNew();
    readonly object lk = new object();
    bool armed; double t0 = double.NaN, corr;
    readonly List<double> raw = new List<double>();          // press - note (s), for sync
    readonly List<double> odPress = new List<double>();      // song time of OD presses
    readonly List<KeyValuePair<double, string>> log = new List<KeyValuePair<double, string>>();  // stopwatch time, key
    bool saved; string savedPath = "";
    volatile bool running = true;
    public static double DemoAt = -1; public static string DemoShot = ""; public static bool SaveLog;
    public static bool Compact, Sound = true; public static double LeadS = 0.06, Volume = 0.6; public static double[] ASpb; public static bool[] AHold;
    public static int CountEvery = 2, CountClicks = 3; public static double WarnS = 4;
    readonly List<KeyValuePair<double, int>> cues = new List<KeyValuePair<double, int>>();   // song time, 0 = click / 1 = accent
    int cueIdx; System.Media.SoundPlayer clickP, accentP, warnP;

    public static void Start(double[] noteT, int[] noteL, double[] t, double[] lo, double[] hi, double[] prevT, int[] prevL,
                             double[] nextT, int[] nextL, double[] end, int[] lanes, int od, string odName, int x, int y, string logDir)
    {
        timeBeginPeriod(1);
        SetProcessDPIAware();     // real pixels: sharp text, no scaling by Windows
        Application.EnableVisualStyles();
        var f = new OdOverlay();
        f.nt = noteT; f.nl = noteL; f.aT = t; f.aLo = lo; f.aHi = hi; f.aPrevT = prevT; f.aPrevL = prevL;
        f.aNextT = nextT; f.aNextL = nextL; f.aEnd = end; f.laneVk = lanes; f.odVk = od; f.odName = odName; f.logDir = logDir;
        var scr = Screen.PrimaryScreen.Bounds;
        if (Compact)
        {   // right of the highway, at the height of the hit line (1920x1080 layout, scaled to the screen)
            f.Size = new Size(250, 120);
            f.Location = new Point(x < 0 ? scr.Left + (int)(scr.Width * 0.69) : x, y < 0 ? scr.Top + (int)(scr.Height * 0.66) : y);
        }
        else f.Location = new Point(x < 0 ? scr.Left + (scr.Width - f.Width) / 2 : x, scr.Top + (y < 0 ? 40 : y));
        for (int k = 0; k < nextT.Length; k++)
        {
            double sp = (ASpb != null && k < ASpb.Length && ASpb[k] > 0) ? ASpb[k] : 0.38;
            double step = Math.Max(1, CountEvery) * sp, prevAct = k > 0 ? nextT[k - 1] + 0.5 : double.NegativeInfinity;
            if (WarnS > 0 && nextT[k] - WarnS > prevAct && WarnS > CountClicks * step + 0.4)
                f.cues.Add(new KeyValuePair<double, int>(nextT[k] - WarnS, 2));
            for (int b = CountClicks; b >= 1; b--)
                if (nextT[k] - b * step > prevAct) f.cues.Add(new KeyValuePair<double, int>(nextT[k] - b * step, 0));
            f.cues.Add(new KeyValuePair<double, int>(nextT[k], 1));
        }
        f.cues.Sort((a, b) => a.Key.CompareTo(b.Key));
        if (Sound) { f.clickP = Tone(1000, 0.025, 0.55 * Volume); f.accentP = Tone(1760, 0.09, Volume); f.warnP = Tone(440, 0.25, 0.7 * Volume); }
        var th = new Thread(f.Poll); th.IsBackground = true; th.Priority = ThreadPriority.Highest; th.Start();
        if (DemoAt >= 0)
        {
            f.armed = true; f.t0 = f.sw.Elapsed.TotalSeconds - DemoAt;
            var shot = new System.Windows.Forms.Timer(); shot.Interval = 2500;
            shot.Tick += (s, e) => {
                shot.Stop();
                using (var bmp = new Bitmap(f.Width, f.Height))
                {
                    using (var gg = Graphics.FromImage(bmp)) gg.CopyFromScreen(f.Location, Point.Empty, f.Size);
                    bmp.Save(DemoShot);
                }
                f.Close();
            };
            shot.Start();
        }
        Application.Run(f);
        f.running = false;
    }

    OdOverlay()
    {
        FormBorderStyle = FormBorderStyle.None; TopMost = true; ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual; Size = new Size(600, 178);
        BackColor = Color.FromArgb(18, 18, 26); Opacity = 0.88; DoubleBuffered = true;
        var ui = new System.Windows.Forms.Timer(); ui.Interval = 15; ui.Tick += (s, e) => Invalidate(); ui.Start();
        FormClosing += (s, e) => { Save(); if (DemoAt < 0) Report = BuildReport(); };
    }

    protected override CreateParams CreateParams
    {   // layered + click-through + tool window (no taskbar/alt-tab) + never takes focus
        get { var cp = base.CreateParams; cp.ExStyle |= 0x80000 | 0x20 | 0x80 | 0x08000000; return cp; }
    }
    protected override bool ShowWithoutActivation { get { return true; } }

    // ---------------------------------------------------------------- input
    void Poll()
    {
        var vks = new List<int>(laneVk); vks.Add(odVk); vks.Add(ArmVk); vks.Add(QuitVk);
        var prev = new bool[vks.Count];
        while (running)
        {
            for (int i = 0; i < vks.Count; i++)
            {
                bool down = (GetAsyncKeyState(vks[i]) & 0x8000) != 0;
                if (down && !prev[i]) OnPress(vks[i], sw.Elapsed.TotalSeconds);
                prev[i] = down;
            }
            if (Sound) PlayCues();
            Thread.Sleep(1);
        }
    }

    void OnPress(int vk, double ts)
    {
        if (vk == QuitVk) { BeginInvoke(new Action(Close)); return; }
        lock (lk)
        {
            if (vk == ArmVk)
            {
                if (armed && !double.IsNaN(t0)) Save();
                armed = true; t0 = double.NaN; corr = 0; raw.Clear(); hist.Clear(); odPress.Clear(); log.Clear(); saved = false; cueIdx = 0;
                return;
            }
            if (!armed) return;
            int lane = Array.IndexOf(laneVk, vk);
            log.Add(new KeyValuePair<double, string>(ts, lane >= 0 ? "lane" + lane : "OD"));
            bool isOd = vk == odVk;
            if (lane >= 0 || isOd)          // the OD key also plays the note it activates on -> use it for sync too
            {
                if (double.IsNaN(t0)) { if (lane >= 0) t0 = ts; return; }    // first note of the song
                double song = ts - t0 - corr;
                hist.Add(new KeyValuePair<double, int>(ts - t0, lane));      // lane -1 = OD key (any lane)
                if (hist.Count > 24) hist.RemoveAt(0);
                Resync();
                if (isOd) odPress.Add(song);
            }
        }
    }

    void PlayCues()
    {
        double now; int ci;
        lock (lk) { if (!armed || double.IsNaN(t0)) { cueIdx = 0; return; } now = Now(); ci = cueIdx; }
        while (ci < cues.Count && cues[ci].Key - LeadS <= now)
        {
            if (now - (cues[ci].Key - LeadS) < 0.08) (cues[ci].Value == 1 ? accentP : cues[ci].Value == 2 ? warnP : clickP).Play();
            ci++;
        }
        lock (lk) cueIdx = ci;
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
    public static int[] NoteMask;   // bit per lane of every note (chords have several)

    bool LaneMatch(double s, int lane, List<double> res)
    {
        int i = Array.BinarySearch(nt, s);
        if (i < 0) i = ~i;
        double best = 0.06; int bj = -1;
        for (int j = Math.Max(0, i - 4); j < Math.Min(nt.Length, i + 4); j++)
        {
            bool ok = lane < 0 || (NoteMask != null ? ((NoteMask[j] >> lane) & 1) == 1 : nl[j] == lane);
            if (ok && Math.Abs(s - nt[j]) < best) { best = Math.Abs(s - nt[j]); bj = j; }
        }
        if (bj >= 0 && res != null) res.Add(s - nt[bj]);
        return bj >= 0;
    }

    void Resync()
    {
        if (hist.Count < 3) return;
        double bestO = corr; int bestN = -1;
        for (double o = corr - 0.5; o <= corr + 0.5001; o += 0.005)   // around the current clock
        {
            int n = 0;
            foreach (var h in hist) if (LaneMatch(h.Key - o, h.Value, null)) n++;
            if (n > bestN || (n == bestN && Math.Abs(o - corr) < Math.Abs(bestO - corr))) { bestN = n; bestO = o; }
        }
        if (bestN < 3 || bestN * 2 < hist.Count) return;          // not convincing yet (or the player is lost)
        var res = new List<double>();
        foreach (var h in hist) LaneMatch(h.Key - bestO, h.Value, res);
        res.Sort();
        corr = bestO + res[res.Count / 2];
        raw.Clear(); raw.AddRange(res);                           // shown as "sync N presses"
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

    // ---------------------------------------------------------------- drawing
    static readonly Font Big = new Font("Segoe UI", 20, FontStyle.Bold);
    static readonly Font Mid = new Font("Segoe UI", 12);
    static readonly Font Small = new Font("Segoe UI", 9);

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
        lock (lk)
        {
            if (!armed) { Txt(g, Compact ? "F8 = get ready" : "F8 = get ready (before the song starts)", Mid, Color.White, 14, 14); Txt(g, "F10 = close", Small, Color.Gray, 14, 50); return; }
            if (double.IsNaN(t0) && Compact) { Txt(g, "Ready", Big, Color.White, 10, 10);
                Txt(g, "first note: " + LaneName[nl[0]], Mid, Color.Silver, 14, 60); return; }
            if (double.IsNaN(t0)) { Txt(g, "Ready – play the first note", Big, Color.White, 14, 10);
                Txt(g, "first note: " + LaneName[nl[0]] + "   (F8 = restart, F10 = close)", Mid, Color.Silver, 14, 56); return; }
            double now = Now();
            int k = -1;
            for (int i = 0; i < aT.Length; i++) if (aT[i] > now - 0.4) { k = i; break; }
            if (now > nt[nt.Length - 1] + 2.0)    // log is saved only after the LAST NOTE
            {
                if (Compact) { Save(); Txt(g, "Done", Big, Color.White, 10, 10); Txt(g, (SaveLog ? "log saved" : "song finished") + " (F8 / F10)", Small, Color.Gray, 14, 60); }
                else Summary(g, now);
                return;
            }
            if (k < 0) { Txt(g, "No more activations – finish the song", Mid, Color.Silver, 14, 14);
                         Txt(g, string.Format(CultureInfo.InvariantCulture, "end in {0:0} s", nt[nt.Length - 1] + 2.0 - now), Small, Color.Gray, 14, 50);
                         return; }
            if (Compact) DrawCompact(g, now, k); else DrawLane(g, now, k);
        }
    }

    static readonly Font Huge = new Font("Segoe UI", 44, FontStyle.Bold);

    void DrawCompact(Graphics g, double now, int k)
    {
        double dt = aNextT[k] - now, sp = (ASpb != null && ASpb[k] > 0) ? ASpb[k] : 0.38;
        Color c = LaneCol[aNextL[k]];
        double step = Math.Max(1, CountEvery) * sp;
        if (dt > CountClicks * step + 0.15 * step)
        {
            if (WarnS > 0 && dt <= WarnS)    // get-ready phase, matches the low warning tone
                using (var b = new SolidBrush(Color.FromArgb(70, 60, 20))) g.FillRectangle(b, 0, 0, Width, Height);
            Txt(g, string.Format(CultureInfo.InvariantCulture, "OD {0}/{1} in {2:0} s", k + 1, aT.Length, Math.Ceiling(dt)), Mid, Color.Gray, 12, 10);
            using (var b = new SolidBrush(c)) g.FillRectangle(b, 14, 48, 26, 14);
            Txt(g, LaneName[aNextL[k]] + " (after " + LaneName[aPrevL[k]] + ")", Small, Color.Gray, 46, 46);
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
        if (AHold != null && k < AHold.Length && AHold[k])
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
        Txt(g, string.Format(CultureInfo.InvariantCulture, "sync {0} presses, offset {1:+0;-0} ms   {2}", raw.Count, corr * 1000,
            last == "" ? "" : "last OD: " + last), Small, Color.Gray, 14, 154);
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
        Txt(g, "log: " + savedPath + "   (F8 = next try, F10 = close)", Small, Color.Gray, 12, 154);
    }

    // ---------------------------------------------------------------- console report (printed after F10)
    public static string Report = "";

    // test without the game: the report for a saved key log (song_time_s,key)
    public static string ReplayReport(double[] noteT, int[] noteL, double[] t, double[] nextT, string[] keyTimes, string[] keys)
    {
        var f = new OdOverlay();
        f.nt = noteT; f.nl = noteL; f.aT = t; f.aNextT = nextT; f.armed = true; f.t0 = 0;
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
            sb.AppendLine(string.Format("Overdrive activations on time (+-100 ms): {0}/{1}", onTime, due));
            sb.Append(acts.ToString());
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
            if (!SaveLog) { savedPath = "not saved (start with -Log)"; return; }
            savedPath = Path.Combine(logDir, "overlay_log_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".csv");
            var sb = new StringBuilder("song_time_s,key\n");
            foreach (var kv in log)
                sb.AppendFormat(CultureInfo.InvariantCulture, "{0:0.0000},{1}\n", kv.Key - t0 - corr, kv.Value);
            sb.AppendFormat(CultureInfo.InvariantCulture, "# corr_ms={0:0.0} sync_presses={1}\n", corr * 1000, raw.Count);
            File.WriteAllText(savedPath, sb.ToString());
        }
    }

    static void Txt(Graphics g, string s, Font f, Color c, float x, float y)
    {
        using (var b = new SolidBrush(c)) g.DrawString(s, f, b, x, y);
    }
}
'@

Add-Type -TypeDefinition $cs -ReferencedAssemblies System.Windows.Forms, System.Drawing

if (-not $Json) {
    $songsDir = Join-Path $PSScriptRoot "songs"
    if ($Song) {
        $Json = Join-Path (Join-Path $songsDir $Song) "overlay.json"
    } else {
        $newest = Get-ChildItem -Path $songsDir -Filter overlay.json -Recurse -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($newest) { $Json = $newest.FullName }
    }
}
if ($Safe -and $Robust) { Write-Host "Use either -Safe or -Robust, not both."; exit 1 }
if (-not $Json -or -not (Test-Path $Json)) {
    $have = @(Get-ChildItem -Path (Join-Path $PSScriptRoot "songs") -Directory -ErrorAction SilentlyContinue |
        Where-Object { Test-Path (Join-Path $_.FullName "overlay.json") } | ForEach-Object { $_.Name })
    Write-Host ("Song not found: '{0}'. Available: {1}" -f $(if ($Song) { $Song } else { $Json }), ($(if ($have) { $have -join ", " } else { "none - run python3 -m festival_od VIDEO first" })))
    exit 1
}
$variant = if ($Safe) { "safe" } elseif ($Robust) { "robust" } else { "" }
if ($variant) {         # the other plan next to the given or found overlay.json
    $other = Join-Path (Split-Path -Parent (Resolve-Path $Json)) "overlay_$variant.json"
    if (Test-Path $other) { $Json = $other }
    else { Write-Host "No $variant plan for this song yet (overlay_$variant.json) - run python3 -m festival_od VIDEO again."; exit 1 }
}
$d = Get-Content -Raw -Encoding UTF8 $Json | ConvertFrom-Json
$folder = Split-Path -Leaf (Split-Path -Parent (Resolve-Path $Json))
if ($d.title) {
    $who = if ($d.artist) { "{0} - {1}" -f $d.artist, $d.title } else { $d.title }
    Write-Host ("Song: {0} ({1})   [{2}]" -f $who, $d.instrument, $folder)
}
else { Write-Host ("Song: {0}" -f $folder) }
function First-Lane($l) { if ($l -and @($l).Count -gt 0) { [int]@($l)[0] } else { 0 } }
$noteT = [double[]]@($d.notes | ForEach-Object { [double]$_[0] })
$noteL = [int[]]@($d.notes | ForEach-Object { First-Lane $_[1] })
function Lane-Mask($l) { $m = 0; foreach ($x in @($l)) { if ($null -ne $x) { $m = $m -bor (1 -shl [int]$x) } }; if ($m -eq 0) { 1 } else { $m } }
$noteMask = [int[]]@($d.notes | ForEach-Object { Lane-Mask $_[1] })
$A = @($d.activations)
$aT = [double[]]@($A | ForEach-Object { [double]$_.target })
$aLo = [double[]]@($A | ForEach-Object { [double]$_.lo })
$aHi = [double[]]@($A | ForEach-Object { [double]$_.hi })
$aPT = [double[]]@($A | ForEach-Object { [double]$_.prev[0] })
$aPL = [int[]]@($A | ForEach-Object { First-Lane $_.prev[1] })
$aNT = [double[]]@($A | ForEach-Object { [double]$_.next[0] })
$aNL = [int[]]@($A | ForEach-Object { First-Lane $_.next[1] })
$aE = [double[]]@($A | ForEach-Object { [double]$_.end })
$laneVk = [int[]]@($Lanes.Split(",") | ForEach-Object { [int][System.Windows.Forms.Keys]$_.Trim() })
$odVk = [int][System.Windows.Forms.Keys]$OdKey

[OdOverlay]::DemoAt = $DemoAt; [OdOverlay]::DemoShot = $DemoShot; [OdOverlay]::SaveLog = [bool]$Log; [OdOverlay]::NoteMask = $noteMask
[OdOverlay]::Compact = [bool]$Compact; [OdOverlay]::Sound = -not $NoSound
[OdOverlay]::LeadS = $AudioLeadMs / 1000.0; [OdOverlay]::Volume = $Volume
[OdOverlay]::CountEvery = $CountEvery; [OdOverlay]::CountClicks = $CountClicks; [OdOverlay]::WarnS = $WarnS
[OdOverlay]::ASpb = [double[]]@($A | ForEach-Object { if ($_.spb) { [double]$_.spb } else { 0.0 } })
[OdOverlay]::AHold = [bool[]]@($A | ForEach-Object { [bool]$_.hold })
Write-Host ("Notes: {0}, activations: {1}, OD key: {2}, lanes: {3}. F8 = get ready, F10 = close." -f $noteT.Length, $aT.Length, $OdKey, $Lanes)
# scores of all plans of this song (perfect run), the one in use marked
$songDir = Split-Path -Parent (Resolve-Path $Json)
$inv = [Globalization.CultureInfo]::InvariantCulture
Write-Host "Plans (score with a perfect run):"
foreach ($p in @(@("", "best", ""), @("safe", "safe", "-Safe"), @("robust", "robust", "-Robust"))) {
    $f = Join-Path $songDir $(if ($p[0]) { "overlay_$($p[0]).json" } else { "overlay.json" })
    if (-not (Test-Path $f)) { continue }
    $sc = (Get-Content -Raw -Encoding UTF8 $f | ConvertFrom-Json).score_optimal
    $mark = if ($p[0] -eq $variant) { "   <- this run" } else { "" }
    Write-Host ("  {0,-7} {1,-8} {2,8}{3}" -f $p[1], $p[2], ([double]$sc).ToString("N0", $inv), $mark)
}

if ($ReplayLog) {
    $rows = @(Get-Content $ReplayLog | Where-Object { $_ -match '^[0-9.-]+,' } | ForEach-Object { , ($_ -split ',') })
    $rep = [OdOverlay]::ReplayReport($noteT, $noteL, $aT, $aNT, [string[]]@($rows | ForEach-Object { $_[0] }), [string[]]@($rows | ForEach-Object { $_[1] }))
} else {
    [OdOverlay]::Start($noteT, $noteL, $aT, $aLo, $aHi, $aPT, $aPL, $aNT, $aNL, $aE, $laneVk, $odVk, $OdKey, $X, $Y, (Split-Path -Parent (Resolve-Path $Json)))
    $rep = [OdOverlay]::Report
}
if ($rep) {
    Write-Host ""
    Write-Host $rep
}
