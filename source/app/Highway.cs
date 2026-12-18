using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

// The marks on the game's highway (v0.9): a frame around the note Overdrive is pressed on.
// Geometry: the 1920x1080 highway is a fixed perspective (video_config.json "highway_view"). tau = seconds since the note crossed the
// scan row, at track speed 1 (another speed only scales it).
public static class Highway
{
    public static double Horizon, A; public static double[] Near, Far; public static int Scan, RingRow;      // Far = lane centres on the scan row, Near = on the ring row
    public const double First = -0.56, Last = 0.365;   // drawn from here to here: the hit-line rings (y 860-880) are read by the recorder, the marks stay above
    public const double ColumnAt = 0.052;              // the lanes are read in a thin column this far left of their centre (x distance / distance from the horizon)
    public const int Px = 3;                           // pixels averaged per row of a column

    public static double Y(double tau) { return Horizon + A / (A / (Scan - Horizon) - tau); }
    public static double Tau(double y) { return A / (Scan - Horizon) - A / (y - Horizon); }
    public static double X(int lane, double y) { return Far[lane] + (Near[lane] - Far[lane]) * (y - Scan) / (RingRow - Scan); }
    public static double Column(int lane, double y) { return X(lane, y) - ColumnAt * (y - Horizon); }

    // the part of the screen with the columns (read live; lane 4's centre reaches x 1233 at the bottom)
    public static readonly CapRegion Region = new CapRegion { Id = 9, Name = "lanes", Y0 = 450, Y1 = 794, X0 = 650, X1 = 1240, Step = 2 };
    // What a take keeps of it (since 2026-12-18, for dense lifts): per row of Region and lane two pixels, the mean of the Px pixels of the
    // column the tracker reads and of Px pixels at the lane's centre - a lift's triangle is only there. Not a part of the screen: the
    // header's y0..y1/x0..x1 only give its size.
    public static readonly CapRegion Saved = new CapRegion { Id = 9, Name = "lanes", Y0 = 0, Y1 = 1, X0 = 0, X1 = Region.Rows * 5 * 2 };
    public static int Centre(int lane, double y) { return (int)X(lane, y) - Px / 2; }

    // d = Region read from the screen -> Saved at o[at..]
    public static void Pack(byte[] d, byte[] o, int at)
    {
        var r = Region; int w = r.X1 - r.X0;
        for (int i = 0; i < r.Rows; i++)
        {
            int y = r.Y0 + i * r.Step;
            for (int l = 0; l < 5; l++, at += 6)
            {
                Mean(d, (i * w + (int)Column(l, y) - 1 - r.X0) * 3, o, at);
                Mean(d, (i * w + Centre(l, y) - r.X0) * 3, o, at + 3);
            }
        }
    }
    static void Mean(byte[] d, int k, byte[] o, int at) { for (int c = 0; c < 3; c++) o[at + c] = (byte)((d[k + c] + d[k + 3 + c] + d[k + 6 + c] + 1) / 3); }
}

// Follows the notes on the highway. The game's highway stutters (all notes come up to ~40 ms late and catch up), and the chart's own
// times carry the stutter of the take they were learned from, so a calculated place is up to 25 px off the note.
public class NoteTracker
{
    const int L = 5; readonly int rows = Highway.Region.Rows;
    readonly double[,,] empty; readonly double[,] sum; bool started;       // the empty highway; running total of the change from it [lane, row]
    public double Late, TargetLate, Speed = 1; public bool Sees;           // Late = how much later than calculated all notes are now (s); TargetLate = the target note
    double own; int target = -1;                       // own = the target's own difference from Late (its chart time)
    readonly List<KeyValuePair<double, double>> recent = new List<KeyValuePair<double, double>>();   // the target's measured values of the last 45 ms
    double smoothT = double.NaN, lastT = double.NaN;   // when the smoothing of this target began, the last picture
    readonly byte[] last = new byte[5 * Highway.Region.Rows * 3 * Highway.Px];
    static readonly double[] Rel = Speeds(); readonly double[] speedScore = new double[Rel.Length]; int speedFrames; double speed0 = 1;

    static double[] Speeds() { var v = new double[41]; for (int i = 0; i < 41; i++) v[i] = Math.Pow(1.02, i - 20); return v; }

    public NoteTracker() { empty = new double[L, rows, 3]; sum = new double[L, rows + 1]; }

    // a new song; speed = the first guess, from the measured note travel
    public void Reset(double speed) { Speed = speed0 = speed; Late = TargetLate = own = 0; target = -1; speedFrames = 0; Array.Clear(speedScore, 0, speedScore.Length); }

    // The columns of one frame (BGR of Highway.Region). False = the game's picture is the old one, only something else on the screen has
    // changed (our own windows): the notes would seem to come later.
    public bool Look(byte[] d)
    {
        var r = Highway.Region; int w = r.X1 - r.X0, q = 0; bool changed = false;
        for (int i = 0; i < rows; i++)
            for (int l = 0; l < L; l++)
            {
                int k = (i * w + (int)Highway.Column(l, r.Y0 + i * r.Step) - 1 - r.X0) * 3;
                for (int c = 0; c < 3 * Highway.Px; c++, q++) { if (Math.Abs(d[k + c] - last[q]) > 2) changed = true; last[q] = d[k + c]; }
            }
        if (!changed) return false;
        for (int l = 0; l < L; l++)
            for (int i = 0; i < rows; i++)
            {
                int y = r.Y0 + i * r.Step, x = (int)Highway.Column(l, y) - 1 - r.X0, k = (i * w + x) * 3; double s = 0;
                for (int c = 0; c < 3; c++)
                {
                    double v = (d[k + c] + d[k + 3 + c] + d[k + 6 + c]) / 3.0, b = started ? empty[l, i, c] : v;
                    s += Math.Abs(v - b);
                    empty[l, i, c] = b + Math.Max(-0.5, Math.Min(0.5, v - b));       // follows the median: notes pass quickly
                }
                sum[l, i + 1] = sum[l, i] + Math.Min(100, s / 3);
            }
        started = true; return true;
    }

    double Total(int l, double p) { int i = Math.Min(rows - 1, (int)p); return sum[l, i] + (p - i) * (sum[l, i + 1] - sum[l, i]); }
    double Mean(int l, double y0, double y1)
    {
        var r = Highway.Region;
        double a = Math.Max(0, (y0 - r.Y0) / r.Step), b = Math.Min(rows, (y1 - r.Y0) / r.Step);
        return b - a < 0.5 ? 0 : (Total(l, b) - Total(l, a)) / (b - a);
    }

    // how much it looks like a note there: brighter than the highway right in front of it and behind it
    double Score(int lane, double tau)
    {
        double y = Highway.Y(tau), h = y - Highway.Horizon;
        double on = Mean(lane, y - 0.02 * h, y + 0.02 * h), off = (Mean(lane, y - 0.06 * h, y - 0.035 * h) + Mean(lane, y + 0.035 * h, y + 0.06 * h)) / 2;
        return on - off;
    }

    const double Reach = 0.092, Step = 0.004;
    double Best(double t, List<KeyValuePair<double, int>> notes, double speed, double from, double to, double near, out double late)
    {
        double best = double.NegativeInfinity; late = 0;
        for (double c = from; c <= to + 1e-9; c += Step)
        {
            double s = 0;
            foreach (var n in notes) for (int l = 0; l < L; l++) if ((n.Value >> l & 1) != 0) s += Score(l, (t - n.Key - c) * speed);
            s -= 30 * Math.Abs(c - near);              // ties: the place nearest to the last one
            if (s > best) { best = s; late = c; }
        }
        return best;
    }

    // notes (sorted) + shift = the clock time a chart note should cross the scan row, mask = its lanes; aim = the target note or -1
    public void Follow(double t, double[] notes, double shift, int[] mask, int aim)
    {
        double dt = double.IsNaN(lastT) ? 1 / 60.0 : Math.Max(0.001, Math.Min(0.1, t - lastT)), f60 = dt * 60;   // the steps were tuned at 60 pictures/s
        lastT = t; double fade = Math.Pow(0.9, f60);
        var seen = new List<KeyValuePair<double, int>>(); double first = double.NaN, last = 0, late;
        int i = Array.BinarySearch(notes, t - shift - 0.20 / Speed); if (i < 0) i = ~i;
        for (; i < notes.Length && notes[i] + shift < t + 0.55 / Speed && seen.Count < 10; i++)
        {
            seen.Add(new KeyValuePair<double, int>(notes[i] + shift, mask[i])); last = notes[i]; if (double.IsNaN(first)) first = last;
        }
        if (seen.Count == 0) Late *= fade;
        else
        {
            bool sure = Best(t, seen, Speed, -Reach, Reach, Late, out late) > 12 * seen.Count;
            Late = sure ? late : Late * fade;
            if (sure && speedFrames < 400 && (last - first) * Speed > 0.25) LearnSpeed(t, seen);
        }
        Sees = false;
        if (aim != target) { target = aim; own = 0; smoothT = double.NaN; recent.Clear(); }
        double raw = Late + own;
        if (aim >= 0)
        {
            double tau = (t - notes[aim] - shift) * Speed;
            if (tau > -0.57 && tau < 0.22)
            {
                var one = new List<KeyValuePair<double, int>> { new KeyValuePair<double, int>(notes[aim] + shift, mask[aim]) };
                if (Best(t, one, Speed, Late - 0.048, Late + 0.048, Late + own, out late) > 15) { Sees = true; own += (1 - Math.Pow(0.7, f60)) * (late - Late - own); raw = late; }
            }
        }
        Smooth(t, raw, f60);
    }

    // The measured lateness jumps (4 ms steps, single repeated frames 16 ms late), so the frame would shake: the median of the last 45 ms
    // (3 pictures at 60/s), then a slow approach. On 14 activations of two videos the frame shakes 15 x less and is as far from the note as
    // without it. Counted in time, not in pictures: a game at 120 fps gives twice as many.
    void Smooth(double t, double raw, double f60)
    {
        recent.Add(new KeyValuePair<double, double>(t, raw));
        while (t - recent[0].Key > 0.045) recent.RemoveAt(0);
        var v = new List<double>(); foreach (var r in recent) v.Add(r.Value); v.Sort();
        double mid = v.Count % 2 == 1 ? v[v.Count / 2] : (v[v.Count / 2 - 1] + v[v.Count / 2]) / 2;
        if (double.IsNaN(smoothT)) { smoothT = t; TargetLate = mid; return; }
        double age = t - smoothT;                    // the first 0.1 s: the plain mean, then the slow approach
        if (age < 0.1) TargetLate += (mid - TargetLate) * f60 / (age * 60 + f60);       // = 1/n at an even pace
        else TargetLate += (1 - Math.Pow(0.85, f60)) * Math.Max(-0.015, Math.Min(0.015, mid - TargetLate));
    }


    void LearnSpeed(double t, List<KeyValuePair<double, int>> seen)
    {
        double x;
        for (int k = 0; k < Rel.Length; k++) speedScore[k] += Best(t, seen, speed0 * Rel[k], -Reach, Reach, 0, out x);
        if (++speedFrames % 40 != 0) return;
        int b = 0; for (int k = 1; k < Rel.Length; k++) if (speedScore[k] > speedScore[b]) b = k;
        Speed = speed0 * Rel[b];
    }
}

// what to draw: the frame around the target note (NaN = nothing)
public struct Marks { public double Tau; public int Lane; }

// One picture on the screen with its own transparency (a layered window that lets the mouse through).
public class MarkWindow : Form
{
    [StructLayout(LayoutKind.Sequential)] struct P { public int X, Y; public P(int x, int y) { X = x; Y = y; } }
    [StructLayout(LayoutKind.Sequential, Pack = 1)] struct Blend { public byte Op, Flags, Alpha, Format; }
    [DllImport("user32.dll")] static extern bool UpdateLayeredWindow(IntPtr h, IntPtr screen, ref P pos, ref P size, IntPtr dc, ref P src, int key, ref Blend b, int flags);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr dc, byte[] bmi, uint usage, out IntPtr bits, IntPtr sec, uint off);
    readonly IntPtr mem, dib, bits; readonly Bitmap bmp; readonly int W, H; bool shown;
    public readonly Graphics G; public int PosX, PosY; public bool On;

    public MarkWindow(int w, int h)
    {
        FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; StartPosition = FormStartPosition.Manual; W = w; H = h;
        mem = CreateCompatibleDC(IntPtr.Zero);
        var bmi = new byte[40];
        BitConverter.GetBytes(40).CopyTo(bmi, 0); BitConverter.GetBytes(w).CopyTo(bmi, 4); BitConverter.GetBytes(-h).CopyTo(bmi, 8);
        BitConverter.GetBytes((short)1).CopyTo(bmi, 12); BitConverter.GetBytes((short)32).CopyTo(bmi, 14);
        dib = CreateDIBSection(IntPtr.Zero, bmi, 0, out bits, IntPtr.Zero, 0); SelectObject(mem, dib);
        bmp = new Bitmap(w, h, w * 4, PixelFormat.Format32bppPArgb, bits);
        G = Graphics.FromImage(bmp); G.SmoothingMode = SmoothingMode.AntiAlias; G.PixelOffsetMode = PixelOffsetMode.HighQuality;
    }
    // layered + click-through + tool window + topmost + never takes focus
    protected override CreateParams CreateParams { get { var cp = base.CreateParams; cp.ExStyle |= 0x80000 | 0x20 | 0x80 | 0x08000000 | 0x8; return cp; } }
    protected override bool ShowWithoutActivation { get { return true; } }

    public void Begin(double x, double y)              // the drawing that follows is in screen coordinates
    {
        PosX = (int)x; PosY = (int)y; On = true;
        G.ResetTransform(); G.Clear(Color.Transparent); G.TranslateTransform(-PosX, -PosY);
    }

    public void Push()
    {
        if (!On) { if (shown) { ShowWindow(Handle, 0); shown = false; } return; }
        G.Flush(FlushIntention.Sync);
        var pos = new P(PosX, PosY); var size = new P(W, H); var src = new P(0, 0); var b = new Blend { Alpha = 255, Format = 1 };
        UpdateLayeredWindow(Handle, IntPtr.Zero, ref pos, ref size, mem, ref src, 0, ref b, 2);
        if (!shown) { ShowWindow(Handle, 8); shown = true; }
    }

    // tests: the same picture over a strip of a replayed screen (the real capture sees our windows too)
    public void Over(CapRegion r, byte[] dst)
    {
        if (!On) return;
        G.Flush(FlushIntention.Sync);
        int w = r.X1 - r.X0; var line = new byte[W * 4];
        for (int i = 0; i < r.Rows; i++)
        {
            int y = r.Y0 + i * r.Step - PosY; if (y < 0 || y >= H) continue;
            Marshal.Copy(new IntPtr(bits.ToInt64() + (long)y * W * 4), line, 0, line.Length);
            for (int x = Math.Max(0, r.X0 - PosX); x < Math.Min(W, r.X1 - PosX); x++)
            {
                int a = line[4 * x + 3], k = (i * w + x + PosX - r.X0) * 3; if (a == 0) continue;
                for (int c = 0; c < 3; c++) dst[k + c] = (byte)Math.Min(255, line[4 * x + c] + dst[k + c] * (255 - a) / 255);
            }
        }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) { G.Dispose(); bmp.Dispose(); DeleteDC(mem); DeleteObject(dib); }
        base.Dispose(disposing);
    }
}

// Draws the marks: on its own thread, once per screen refresh (Run), or one picture at a time (tests).
public class MarkPainter : IDisposable
{
    [DllImport("dwmapi.dll")] static extern int DwmFlush();
    readonly MarkWindow ring = new MarkWindow(280, 150);
    readonly GraphicsPath key = new GraphicsPath(); readonly RectangleF keyBox;
    static readonly Color Gold = Color.FromArgb(255, 205, 40);
    const double Up = 0.0045;                          // the note is seen 3 px higher than followed (median of five songs); x distance from the horizon

    public MarkPainter(string keyName)
    {
        using (var f = new FontFamily("Segoe UI"))
            key.AddString(keyName.ToUpperInvariant(), f, (int)FontStyle.Bold, 40, PointF.Empty, StringFormat.GenericTypographic);
        keyBox = key.GetBounds();
    }

    static void Text(Graphics g, GraphicsPath text, RectangleF box, double x, double y, double scale, Color col, int alpha)     // x, y = the middle of its lower edge
    {
        using (var p = (GraphicsPath)text.Clone()) using (var m = new Matrix())
        {
            m.Translate((float)(x - box.Width * scale / 2), (float)(y - box.Height * scale)); m.Scale((float)scale, (float)scale); m.Translate(-box.X, -box.Y);
            p.Transform(m);
            using (var pen = new Pen(Color.FromArgb(alpha, 0, 0, 0), 3) { LineJoin = LineJoin.Round }) g.DrawPath(pen, p);
            using (var b = new SolidBrush(Color.FromArgb(alpha, col))) g.FillPath(b, p);
        }
    }

    static void Glow(Graphics g, GraphicsPath p, Color col, float width, int alpha)
    {
        for (int i = 4; i >= 1; i--) using (var pen = new Pen(Color.FromArgb(alpha * 26 / 255, col), width + 3 * i)) g.DrawPath(pen, p);
        using (var pen = new Pen(Color.FromArgb(alpha, col), width)) g.DrawPath(pen, p);
    }

    // The screen capture sees these windows: nothing is drawn where it reads the notes (the lane strips of the scan row, the columns).
    static void Holes(Graphics g, double y0, double y1)
    {
        var mode = g.SmoothingMode; g.SmoothingMode = SmoothingMode.None; g.CompositingMode = CompositingMode.SourceCopy;
        using (var none = new SolidBrush(Color.Transparent))
            for (int l = 0; l < 5; l++)
            {
                if (y0 < Highway.Scan + 4 && y1 > Highway.Scan - 4) g.FillRectangle(none, (int)Highway.Far[l] - 12, Highway.Scan - 4, 26, 9);
                float a = (float)Highway.Column(l, y0), b = (float)Highway.Column(l, y1);
                g.FillPolygon(none, new[] { new PointF(a - 2.5f, (float)y0), new PointF(a + 3, (float)y0), new PointF(b + 3, (float)y1), new PointF(b - 2.5f, (float)y1) });
            }
        g.SmoothingMode = mode; g.CompositingMode = CompositingMode.SourceOver;
    }

    static int Fade(double tau)        // comes in at the top, goes out at the hit line
    {
        return (int)(255 * Math.Max(0, Math.Min(1, Math.Min((tau - Highway.First) / 0.05, (Highway.Last - tau) / 0.04))));
    }

    public void Draw(Marks m)
    {
        ring.On = false;
        if (m.Tau > Highway.First && m.Tau < Highway.Last)
        {
            double y = Highway.Y(m.Tau), h = y - Highway.Horizon, x = Highway.X(m.Lane, y), w = 0.071 * h, hh = 0.031 * h; int a = Fade(m.Tau);
            y -= Up * h;
            ring.Begin(x - 140, y - 100);
            using (var p = new GraphicsPath())
            {
                float d = (float)(1.6 * hh), x0 = (float)(x - w), x1 = (float)(x + w) - d, y0 = (float)(y - hh), y1 = (float)(y + hh) - d;
                p.AddArc(x0, y0, d, d, 180, 90); p.AddArc(x1, y0, d, d, 270, 90); p.AddArc(x1, y1, d, d, 0, 90); p.AddArc(x0, y1, d, d, 90, 90); p.CloseFigure();
                Glow(ring.G, p, Gold, (float)(0.0055 * h), a);
            }
            Text(ring.G, key, keyBox, x, y - hh - 0.014 * h, Math.Min(0.084 * h / keyBox.Width, 0.026 * h / keyBox.Height), Gold, a);
            Holes(ring.G, y - 100, y + 50);
        }
    }

    public void Over(CapRegion r, byte[] dst) { ring.Over(r, dst); }

    // How far ahead (s) the picture must be calculated to lie on the note when it is seen. Measured by itself: a captured frame
    // shows our frame and the note together (Behind).
    public static double Lead = 0.025;

    // The frame in a captured picture: by how many seconds (at track speed 1) it is behind the note at tau; NaN = not seen. Its upper and lower
    // edge are found by the exact colour beside the text (clear of it), where they are still straight.
    public static double Behind(byte[] d, int lane, double tau)
    {
        if (tau < -0.42 || tau > 0.13) return double.NaN;
        var r = Highway.Region; int w = r.X1 - r.X0, n = 0; double sum = 0;
        double y0 = Highway.Y(tau - 0.12), y1 = Highway.Y(tau + 0.08), lo = 0, hi = 0;       // the frame up to ~90 ms behind or ~60 ms ahead
        for (int i = 0; i < r.Rows; i++)
        {
            double y = r.Y0 + i * r.Step, h = y - Highway.Horizon; if (y < y0 - 0.034 * h || y > y1 + 0.034 * h) continue;      // + its half height
            int x = (int)(Highway.X(lane, y) + 0.054 * h) - r.X0, k = (i * w + x) * 3; bool gold = true;
            if (x < 0 || x + 1 >= w) return double.NaN;
            for (int p = 0; p < 2; p++) gold &= Math.Abs(d[k + 3 * p] - Gold.B) < 4 && Math.Abs(d[k + 3 * p + 1] - Gold.G) < 4 && Math.Abs(d[k + 3 * p + 2] - Gold.R) < 4;
            if (!gold) continue;
            if (n++ == 0) lo = y; hi = y; sum += y;
        }
        double mid = (lo + hi) / 2, hm = mid - Highway.Horizon;
        if (n < 2 || n > 8 || Math.Abs(hi - lo - 0.062 * hm) > 6) return double.NaN;       // both edges (every 2nd row: each is seen), nothing else
        return tau - Highway.Tau(Highway.Horizon + hm / (1 - Up));
    }

    // look(t) = the marks for the picture shown at clock time t; until alive() is false
    public static void Run(string keyName, Func<double> clock, Func<double, Marks> look, Func<bool> alive)
    {
        var th = new Thread(() =>
        {
            try
            {
                using (var p = new MarkPainter(keyName))
                {
                    double tick = clock(), frame = 1 / 60.0; bool busy = false;
                    while (alive())
                    {
                        Application.DoEvents();
                        var m = look(tick + Lead);
                        bool any = !double.IsNaN(m.Tau);
                        if (!any && !busy) { Thread.Sleep(10); tick = clock(); continue; }
                        p.Draw(m); p.ring.Push(); busy = any;
                        if (DwmFlush() != 0) Thread.Sleep(8);
                        // the thread wakes up 0-3 ms after the refresh: the even beat of the refreshes, not its own time
                        double d = clock() - tick; int n = Math.Max(1, (int)Math.Round(d / frame)); double off = d - n * frame;
                        if (n > 3 || Math.Abs(off) > 0.3 * frame) tick += d;
                        else { tick += n * frame + 0.1 * off; frame += 0.01 * off / n; }
                    }
                }
            }
            catch (Exception e) { Log.Line("The marks on the highway stopped: " + e.Message); }
        });
        th.SetApartmentState(ApartmentState.STA); th.IsBackground = true; th.Priority = ThreadPriority.AboveNormal; th.Start();
    }

    public void Dispose() { ring.Dispose(); key.Dispose(); }
}
