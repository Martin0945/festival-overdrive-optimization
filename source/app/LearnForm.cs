using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

// --learn: no plan, record the screen strips while a new song is played (F8 = new take, F10 = stop)
public class LearnForm : Form
{
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vk);
    public static Func<Recorder> NewTake;            // starts a recorder (a new .fcap)
    public static int[] Keys = new int[0];           // lane + OD keys to log
    public static Recorder Take; public static List<string> Files = new List<string>();
    readonly Stopwatch sw; volatile bool running = true;
    static readonly Font Mid = new Font("Segoe UI", 12), Small = new Font("Segoe UI", 9);

    public LearnForm(Stopwatch clock, int x, int y)
    {
        sw = clock;
        FormBorderStyle = FormBorderStyle.None; TopMost = true; ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual; Size = new Size(330, 92);
        var scr = Screen.PrimaryScreen.Bounds;
        Location = new Point(x < 0 ? scr.Left + (int)(scr.Width * 0.69) : x, y < 0 ? scr.Top + (int)(scr.Height * 0.66) : y);
        BackColor = Color.FromArgb(18, 18, 26); Opacity = 0.88; DoubleBuffered = true;
        var ui = new System.Windows.Forms.Timer(); ui.Interval = 250; ui.Tick += (s, e) => Invalidate(); ui.Start();
        var th = new Thread(Poll); th.IsBackground = true; th.Start();
        FormClosing += (s, e) => { running = false; StopTake(); };
    }
    protected override CreateParams CreateParams { get { var cp = base.CreateParams; cp.ExStyle |= 0x80000 | 0x20 | 0x80 | 0x08000000; return cp; } }
    protected override bool ShowWithoutActivation { get { return true; } }

    static void StopTake() { var t = Take; Take = null; if (t != null) t.Stop(); }

    void Poll()
    {
        var vks = new List<int>(Keys); vks.Add(0x77); vks.Add(0x79);
        var prev = new bool[vks.Count];
        while (running)
        {
            for (int i = 0; i < vks.Count; i++)
            {
                bool down = (GetAsyncKeyState(vks[i]) & 0x8000) != 0;
                if (down != prev[i])
                {
                    double ts = sw.Elapsed.TotalSeconds;
                    var t = Take;
                    if (t != null) t.Key(ts, vks[i], down);
                    if (down && vks[i] == 0x79) { BeginInvoke(new Action(Close)); return; }
                    if (down && vks[i] == 0x77)      // the new take is made on the UI thread
                        BeginInvoke(new Action(() => { StopTake(); Take = NewTake(); if (Take != null) Files.Add(Take.Path); }));
                }
                prev[i] = down;
            }
            Thread.Sleep(1);
        }
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        var g = e.Graphics; g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
        var t = Take;
        if (t == null)
        {
            Txt(g, "Learn: F8 = start recording", Mid, Color.White, 12, 10);
            Txt(g, "(in the lobby or the countdown)   F10 = stop", Small, Color.Gray, 14, 40);
            return;
        }
        double dur = t.LastT - t.FirstT;
        Txt(g, string.Format(CultureInfo.InvariantCulture, "REC {0:0}:{1:00}  {2}", Math.Floor(dur / 60), Math.Floor(dur % 60),
            t.Rings >= t.MinRings ? "highway" : "no highway"), Mid, Color.FromArgb(255, 90, 90), 12, 8);
        Txt(g, string.Format(CultureInfo.InvariantCulture, "{0:0} fps, {1:0.0} MB{2}", dur > 0 ? (t.Frames - 1) / dur : 0,
            t.FileBytes / 1e6, t.Errors > 0 ? ", errors: " + t.LastError : ""), Small, Color.Gray, 14, 38);
        Txt(g, "F8 = new take   F10 = stop and analyse", Small, Color.Gray, 14, 60);
    }

    static void Txt(Graphics g, string s, Font f, Color c, float x, float y)
    {
        using (var b = new SolidBrush(c)) g.DrawString(s, f, b, x, y);
    }
}
