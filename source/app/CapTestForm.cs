using System;
using System.Drawing;
using System.Threading;
using System.Windows.Forms;

// --capture-test: a window like the overlay (redrawn every 15 ms). (Hiding a window from the capture with
// SetWindowDisplayAffinity cost most of the frame rate in game: 5 fps; the overlay windows stay off the strips instead.)
public class CapTestForm : Form
{
    int n;
    public CapTestForm()
    {
        FormBorderStyle = FormBorderStyle.None; TopMost = true; ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual; Size = new Size(250, 120);
        var scr = Screen.PrimaryScreen.Bounds;
        Location = new Point(scr.Left + (int)(scr.Width * 0.69), scr.Top + (int)(scr.Height * 0.66));
        BackColor = Color.FromArgb(18, 18, 26); Opacity = 0.88; DoubleBuffered = true;
        var ui = new System.Windows.Forms.Timer(); ui.Interval = 15; ui.Tick += (s, e) => { n++; Invalidate(); }; ui.Start();
    }
    protected override CreateParams CreateParams { get { var cp = base.CreateParams; cp.ExStyle |= 0x80000 | 0x20 | 0x80 | 0x08000000; return cp; } }
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override void OnPaint(PaintEventArgs e)
    {
        using (var b = new SolidBrush(Color.White))
            e.Graphics.DrawString("capture test " + n, Font, b, 10, 10);
    }
    // shows the window on its own UI thread; -> a function that closes it
    public static Action Open()
    {
        CapTestForm f = null; var ready = new ManualResetEvent(false);
        var th = new Thread(() => { f = new CapTestForm(); f.Shown += (s, e) => ready.Set(); Application.Run(f); });
        th.SetApartmentState(ApartmentState.STA); th.IsBackground = true; th.Start();
        ready.WaitOne(5000);
        return () => { try { f.Invoke(new Action(f.Close)); } catch { } };
    }
}
