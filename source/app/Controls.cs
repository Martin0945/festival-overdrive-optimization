using System;
using System.Collections.Generic;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;

// The dark look of the main window, its song list and the small note above the tray.
public static class Dark
{
    public static readonly Color Back = Color.FromArgb(18, 18, 26), Raised = Color.FromArgb(36, 36, 50), Hover = Color.FromArgb(28, 28, 40), Line = Color.FromArgb(60, 60, 80),
        Text = Color.FromArgb(236, 236, 244), Dim = Color.FromArgb(158, 158, 178), Accent = Color.FromArgb(110, 60, 220), Link = Color.FromArgb(172, 146, 255),
        Good = Color.FromArgb(70, 200, 110), Warn = Color.FromArgb(245, 180, 60), Bad = Color.FromArgb(255, 110, 110);

    // the window has real pixels (Program: DpiAware), so sizes follow the Windows scaling by hand; the fonts do by themselves
    static readonly float zoom = DpiZoom();
    static float DpiZoom() { using (var g = Graphics.FromHwnd(IntPtr.Zero)) return g.DpiX / 96; }
    public static int Px(int v) { return (int)Math.Round(v * zoom); }

    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int what, ref int value, int size);
    [DllImport("uxtheme.dll", CharSet = CharSet.Unicode)] static extern int SetWindowTheme(IntPtr h, string app, string ids);
    public static void TitleBar(IntPtr h) { int on = 1; DwmSetWindowAttribute(h, 20, ref on, 4); }      // older Windows: refused, the bar stays light
    public static void ScrollBar(IntPtr h) { SetWindowTheme(h, "DarkMode_Explorer", null); }

    public static Button Button(string text)
    {
        var b = new Button { Text = text, AutoSize = true, FlatStyle = FlatStyle.Flat, BackColor = Raised, ForeColor = Text,
            Padding = new Padding(Px(6), Px(1), Px(6), Px(1)), UseVisualStyleBackColor = false };
        b.FlatAppearance.BorderSize = 0; b.FlatAppearance.MouseOverBackColor = Line; b.FlatAppearance.MouseDownBackColor = Accent;
        return b;
    }

    public static ContextMenuStrip Menu() { return new ContextMenuStrip { Renderer = new Renderer(), ShowImageMargin = false, Font = new Font("Segoe UI", 10) }; }
    class Renderer : ToolStripProfessionalRenderer
    {
        public Renderer() : base(new Colors()) { RoundedEdges = false; }
        protected override void OnRenderItemText(ToolStripItemTextRenderEventArgs e) { e.TextColor = Dark.Text; base.OnRenderItemText(e); }
    }
    class Colors : ProfessionalColorTable
    {
        public override Color ToolStripDropDownBackground { get { return Raised; } }
        public override Color MenuBorder { get { return Line; } }
        public override Color MenuItemBorder { get { return Line; } }
        public override Color MenuItemSelected { get { return Line; } }
        public override Color MenuItemSelectedGradientBegin { get { return Line; } }
        public override Color MenuItemSelectedGradientEnd { get { return Line; } }
    }
}

public class SongRow { public string Folder, Dir, Title, About, Score; public SongPlan[] Plans;      // robust, best, safe (null = none)
    public DateTime Written; public bool Gap, Again; public override string ToString() { return Title; } }

// One song a row: title, artist and instrument, the score; a click = its details, "..." or a right click = its menu. A song learned with a gap
// offers "Learn again" in the row itself.
public class SongList : ListBox
{
    public event Action<SongRow, Point> Menu; public event Action<SongRow> Again, Open;
    readonly Font big = new Font("Segoe UI Semibold", 11), small = new Font("Segoe UI", 9), icons = new Font("Segoe MDL2 Assets", 11);
    int hover = -1; bool overDots, overTag;

    public SongList()
    {
        DrawMode = DrawMode.OwnerDrawFixed; ItemHeight = Dark.Px(58); BorderStyle = BorderStyle.None; BackColor = Dark.Back; ForeColor = Dark.Text;
        IntegralHeight = false; ResizeRedraw = true;
    }
    protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); Dark.ScrollBar(Handle); }

    public SongRow Selected { get { return SelectedItem as SongRow; } }
    public void Fill(List<SongRow> rows, string folder)
    {
        int top = TopIndex; BeginUpdate(); Items.Clear();
        foreach (var r in rows) { Items.Add(r); if (r.Folder == folder) SelectedIndex = Items.Count - 1; }
        if (Items.Count > 0) TopIndex = Math.Max(0, Math.Min(top, Items.Count - 1));
        EndUpdate();
    }

    static string TagText(SongRow r) { return r.Again ? "Will be learned again" : r.Gap ? "Learn again" : ""; }
    Rectangle Dots(Rectangle row) { int w = Dark.Px(40); return new Rectangle(row.Right - w - Dark.Px(8), row.Top, w, row.Height); }
    Rectangle TagBox(Rectangle row, SongRow r)
    {
        string t = TagText(r); if (t == "") return Rectangle.Empty;
        var s = TextRenderer.MeasureText(t, small);
        return new Rectangle(Dots(row).Left - s.Width, row.Top + row.Height / 2 + Dark.Px(1), s.Width, s.Height);
    }

    protected override void OnDrawItem(DrawItemEventArgs e)
    {
        if (e.Index < 0 || e.Index >= Items.Count || e.Bounds.Width <= 0 || e.Bounds.Height <= 0) return;
        var r = (SongRow)Items[e.Index]; var row = new Rectangle(Point.Empty, e.Bounds.Size);
        using (var buffer = new Bitmap(row.Width, row.Height)) using (var g = Graphics.FromImage(buffer))      // shown at once: no flicker
        {
            bool hot = e.Index == hover;
            using (var b = new SolidBrush((e.State & DrawItemState.Selected) != 0 && Focused ? Dark.Raised : hot ? Dark.Hover : Dark.Back)) g.FillRectangle(b, row);
            const TextFormatFlags One = TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis;
            var dots = Dots(row); var tag = TagBox(row, r); int left = row.Left + Dark.Px(20), mid = row.Top + row.Height / 2, gap = Dark.Px(8);
            int scoreW = TextRenderer.MeasureText(r.Score, big).Width;
            TextRenderer.DrawText(g, r.Title, big, new Rectangle(left, row.Top + Dark.Px(7), dots.Left - scoreW - gap - left, Dark.Px(24)), Dark.Text, One);
            TextRenderer.DrawText(g, r.Score, big, new Rectangle(dots.Left - scoreW, row.Top + Dark.Px(7), scoreW, Dark.Px(24)), Dark.Text, One | TextFormatFlags.Right);
            TextRenderer.DrawText(g, r.About, small, new Rectangle(left, mid + Dark.Px(1), (tag.IsEmpty ? dots.Left : tag.Left) - gap - left, Dark.Px(22)), Dark.Dim, One);
            if (!tag.IsEmpty) TextRenderer.DrawText(g, TagText(r), small, tag, hot && overTag ? Dark.Text : r.Again ? Dark.Link : Dark.Warn, One | TextFormatFlags.Right);
            TextRenderer.DrawText(g, "", icons, dots, hot && overDots ? Dark.Text : Dark.Dim, One | TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
            e.Graphics.DrawImageUnscaled(buffer, e.Bounds.Location);
        }
    }

    int At(Point p) { int i = IndexFromPoint(p); return i >= 0 && i < Items.Count && GetItemRectangle(i).Contains(p) ? i : -1; }
    void Over(int i, bool dots, bool tag)
    {
        if (i == hover && dots == overDots && tag == overTag) return;
        int was = hover; hover = i; overDots = dots; overTag = tag; Cursor = i >= 0 ? Cursors.Hand : Cursors.Default;
        foreach (int k in new[] { was, i }) if (k >= 0 && k < Items.Count) Invalidate(GetItemRectangle(k));
    }
    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e); int i = At(e.Location); var row = i >= 0 ? GetItemRectangle(i) : Rectangle.Empty;
        Over(i, i >= 0 && Dots(row).Contains(e.Location), i >= 0 && TagBox(row, (SongRow)Items[i]).Contains(e.Location));
    }
    protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); Over(-1, false, false); }
    protected override void OnMouseUp(MouseEventArgs e)
    {
        base.OnMouseUp(e); int i = At(e.Location); if (i < 0) return;
        var r = (SongRow)Items[i]; var row = GetItemRectangle(i);
        if (e.Button == MouseButtons.Right || e.Button == MouseButtons.Left && Dots(row).Contains(e.Location)) { SelectedIndex = i; if (Menu != null) Menu(r, e.Location); }
        else if (e.Button != MouseButtons.Left) return;
        else if (TagBox(row, r).Contains(e.Location)) { if (Again != null) Again(r); }
        else if (Open != null) Open(r);
    }
    protected override void OnKeyDown(KeyEventArgs e)
    {
        base.OnKeyDown(e);
        if (Selected == null) return;
        if (e.KeyCode == Keys.Enter && Open != null) { e.Handled = true; Open(Selected); return; }
        if (e.KeyCode != Keys.Apps || Menu == null) return;
        var row = GetItemRectangle(SelectedIndex); e.Handled = true; Menu(Selected, new Point(Dots(row).Left, row.Top + row.Height / 2));
    }
}

// A note in the corner above the tray for a few seconds. Our own window, because the notifications of Windows play a sound.
public class Toast : Form
{
    readonly Timer timer = new Timer { Interval = 5000 };
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override CreateParams CreateParams { get { var p = base.CreateParams; p.ExStyle |= 0x08000000 | 0x80 | 0x8; return p; } }      // no focus, not in Alt+Tab, on top

    public Toast(string title, string text, Action click)
    {
        FormBorderStyle = FormBorderStyle.None; AutoScaleMode = AutoScaleMode.None; ShowInTaskbar = false; StartPosition = FormStartPosition.Manual; BackColor = Dark.Raised;
        var a = new Label { Text = title, Font = new Font("Segoe UI Semibold", 11), ForeColor = Dark.Text, AutoSize = true, Location = new Point(Dark.Px(16), Dark.Px(12)) };
        var b = new Label { Text = text, Font = new Font("Segoe UI", 9), ForeColor = Dark.Dim, AutoSize = true, Location = new Point(Dark.Px(16), Dark.Px(38)) };
        Controls.Add(a); Controls.Add(b);
        ClientSize = new Size(Math.Max(a.PreferredWidth, b.PreferredWidth) + Dark.Px(32), Dark.Px(70));
        var room = Screen.PrimaryScreen.WorkingArea; Location = new Point(room.Right - Width - Dark.Px(12), room.Bottom - Height - Dark.Px(12));
        EventHandler go = (s, e) => { Close(); click(); };
        Click += go; a.Click += go; b.Click += go;
        timer.Tick += (s, e) => Close(); timer.Start(); FormClosed += (s, e) => timer.Dispose();
    }
}
