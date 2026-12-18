using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using FileIO = Microsoft.VisualBasic.FileIO;

// The main window, kept simple: what is going on, the songs with their scores (a click compares the plans), the
// settings. Details are for the log mode, the terminal and plan.txt. It runs the automatic mode (AutoMode) beside it; closing it only hides it into the tray.
public class MainForm : Form
{
    static int Px(int v) { return Dark.Px(v); }

    readonly Settings set; readonly Options test;      // test = the command line (--window, --settings): pictures
    AutoMode mode; bool quitting, restart, trayHint, filling; int marked;
    DateTime changedAt = DateTime.MaxValue;            // a setting was changed: saved when it has been left alone (Tick)
    volatile bool songsChanged; volatile string result = "";      // what the last analysis gave
    string problem = "";                               // why the overlay did not start
    readonly Timer timer = new Timer { Interval = 250 };
    readonly NotifyIcon tray = new NotifyIcon();

    readonly Panel dot = new Panel { Size = new Size(Px(12), Px(12)), Margin = new Padding(Px(4), Px(12), Px(8), 0) };
    readonly Label state = new Label { AutoEllipsis = true, Dock = DockStyle.Fill, Height = Px(34), UseMnemonic = false, Font = new Font("Segoe UI Semibold", 14) };
    readonly Label info = new Label { Dock = DockStyle.Fill, UseMnemonic = false, ForeColor = Dark.Dim };
    readonly Button gear = Dark.Button(""), onOff = Dark.Button("");
    readonly Panel songsPage = new Panel { Dock = DockStyle.Fill }, settingsPage = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Visible = false },
        songPage = new Panel { Dock = DockStyle.Fill, AutoScroll = true, Visible = false };
    string shown = "";                                 // the song folder on songPage
    // search: the list shows the songs whose title, artist or instrument hold every word typed (case and accents ignored)
    readonly TextBox search = new TextBox { Dock = DockStyle.Fill, BorderStyle = BorderStyle.None, BackColor = Dark.Raised, ForeColor = Dark.Text, Font = new Font("Segoe UI", 11) };
    readonly Panel searchBar = new Panel { Dock = DockStyle.Top, Height = Px(52), Padding = new Padding(Px(14), Px(6), Px(14), Px(10)) };
    readonly Label noMatch = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, ForeColor = Dark.Dim, Visible = false, Text = "No song matches." };
    List<SongRow> allRows = new List<SongRow>();
    readonly SongList songs = new SongList { Dock = DockStyle.Fill };
    readonly Label empty = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, ForeColor = Dark.Dim, Visible = false,
        Text = "No songs yet.\n\nPlay a song without Overdrive and complete every phrase.\nIt is learned by itself." };
    // settings
    readonly TextBox[] keys = new TextBox[6];          // five lanes, Overdrive
    readonly RadioButton[] advice = Array.ConvertAll(new[] { "Balanced (recommended)", "Highest score, needs exact timing", "Calm moments only" },      // robust, best, safe
        t => new RadioButton { Text = t, AutoSize = true });
    readonly CheckBox sound = Check("Count-in sounds"), compact = Check("Small, beside the highway"), marks = Check("Mark the Overdrive note"), logs = Check("Save everything the program does"),
        badge = Check("Show \u201Cnew plan\u201D when the plan changes");
    readonly TrackBar volume = new TrackBar { Minimum = 0, Maximum = 100, TickStyle = TickStyle.None, SmallChange = 5, LargeChange = 10, AutoSize = false, Size = new Size(Px(250), Px(28)) };
    readonly Button move = Dark.Button("Move it"), center = Dark.Button("Default place"), add = Dark.Button("Choose a video ..."), openLogs = Dark.Button("Open the logs"),
        cleanUp = Dark.Button("Clean up");
    readonly Label recSize = new Label { AutoSize = true, ForeColor = Dark.Dim, Font = new Font("Segoe UI", 9), Margin = new Padding(Px(3), Px(8), Px(3), Px(3)) };
    string note = ""; bool noteBad;                     // about the last change, shown in the header while the settings are open

    static readonly string[] PlanNames = { "Balanced", "Highest score", "Calm moments only" };      // robust, best, safe
    static CheckBox Check(string text) { return new CheckBox { Text = text, AutoSize = true, Margin = new Padding(Px(3), Px(7), Px(3), Px(3)) }; }

    public MainForm(Settings settings, Options commandLine)
    {
        set = settings; test = commandLine;
        Text = "Festival OD"; Font = new Font("Segoe UI", 10); AutoScaleMode = AutoScaleMode.None; BackColor = Dark.Back; ForeColor = Dark.Text;
        var room = Screen.PrimaryScreen.WorkingArea.Size;
        Size = new Size(Math.Min(Px(560), room.Width), Math.Min(Px(680), room.Height)); MinimumSize = new Size(Px(460), Px(420));
        StartPosition = FormStartPosition.CenterScreen; Icon = AppIcon();

        // the header: a coloured dot, the state, a line about it, the settings button
        var top = new TableLayoutPanel { Dock = DockStyle.Top, Height = Px(96), ColumnCount = 3, RowCount = 2, Padding = new Padding(Px(14), Px(12), Px(12), 0) };
        top.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize)); top.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100)); top.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        top.RowStyles.Add(new RowStyle(SizeType.AutoSize)); top.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        gear.Font = new Font("Segoe MDL2 Assets", 12); gear.AutoSize = false; gear.Padding = Padding.Empty; gear.Size = new Size(Px(38), Px(34)); gear.BackColor = Dark.Back;
        top.Controls.Add(dot, 0, 0); top.Controls.Add(state, 1, 0); top.Controls.Add(gear, 2, 0); top.Controls.Add(info, 1, 1);
        dot.Paint += (s, e) =>
        {
            e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (var b = new SolidBrush(dot.ForeColor)) e.Graphics.FillEllipse(b, 0, 0, dot.Width - 1, dot.Height - 1);
        };
        var bottom = new Panel { Dock = DockStyle.Bottom, Height = Px(60), Padding = new Padding(Px(14), Px(10), Px(14), Px(12)) };
        onOff.AutoSize = false; onOff.Dock = DockStyle.Fill; bottom.Controls.Add(onOff);

        var box = new Panel { Dock = DockStyle.Fill, BackColor = Dark.Raised, Padding = new Padding(Px(34), Px(7), 0, Px(4)) };
        var glass = new Label { Text = "\uE721", Font = new Font("Segoe MDL2 Assets", 10), ForeColor = Dark.Dim, AutoSize = false, Size = new Size(Px(30), Px(34)),
            TextAlign = ContentAlignment.MiddleCenter, Location = new Point(Px(4), 0), BackColor = Dark.Raised };
        // the cross at the right: the search is cleared and the list is back as it was before it (selection, scroll)
        var cross = new Label { Text = "\uE711", Font = new Font("Segoe MDL2 Assets", 9), ForeColor = Dark.Dim, AutoSize = false, Size = new Size(Px(34), Px(34)),
            TextAlign = ContentAlignment.MiddleCenter, Dock = DockStyle.Right, BackColor = Dark.Raised, Cursor = Cursors.Hand, Visible = false, AccessibleName = "Clear the search" };
        cross.MouseEnter += (s, e) => cross.ForeColor = Dark.Text; cross.MouseLeave += (s, e) => cross.ForeColor = Dark.Dim;
        cross.Click += (s, e) => ClearSearch();
        box.Controls.Add(search); box.Controls.Add(cross); box.Controls.Add(glass); searchBar.Controls.Add(box);
        glass.Click += (s, e) => search.Focus(); box.Click += (s, e) => search.Focus();
        search.TextChanged += (s, e) =>
        {
            bool on = search.Text != "";
            if (on && !cross.Visible) { beforeFolder = songs.Selected != null ? songs.Selected.Folder : ""; beforeTop = songs.TopIndex; }
            cross.Visible = on;
            Filter(on ? (songs.Selected != null ? songs.Selected.Folder : "") : beforeFolder);
            if (!on && beforeTop >= 0 && beforeTop < songs.Items.Count) songs.TopIndex = beforeTop;
        };
        search.KeyDown += (s, e) =>
        {
            if (e.KeyCode == Keys.Escape) { ClearSearch(); e.SuppressKeyPress = true; }
            else if ((e.KeyCode == Keys.Down || e.KeyCode == Keys.Enter) && songs.Items.Count > 0)
            {
                e.SuppressKeyPress = true; songs.Focus(); if (songs.SelectedIndex < 0) songs.SelectedIndex = 0;
                if (e.KeyCode == Keys.Enter && songs.Selected != null) ShowSong(songs.Selected);
            }
        };
        search.HandleCreated += (s, e) => SendMessage(search.Handle, 0x1501, (IntPtr)1, "Search");     // EM_SETCUEBANNER
        KeyPreview = true;
        KeyDown += (s, e) => { if (e.Control && e.KeyCode == Keys.F && songsPage.Visible && searchBar.Visible) { search.Focus(); search.SelectAll(); e.SuppressKeyPress = true; } };
        songsPage.Controls.Add(songs); songsPage.Controls.Add(noMatch); songsPage.Controls.Add(empty); songsPage.Controls.Add(searchBar); FillSettingsPage();
        Controls.Add(songsPage); Controls.Add(songPage); Controls.Add(settingsPage); Controls.Add(top); Controls.Add(bottom);
        gear.Click += (s, e) => ShowPage(songsPage.Visible ? settingsPage : songsPage);
        onOff.Click += (s, e) => Toggle();
        songs.Menu += SongMenu; songs.Again += MarkAgain; songs.Open += ShowSong;
        ShowPage(songsPage); ShowSettings(); LogMode();
        foreach (var p in new[] { songPage, settingsPage }) Dark.ScrollBar(p.Handle);

        var menu = Dark.Menu();
        menu.Items.Add("Open", null, (s, e) => ShowUp());
        menu.Items.Add("Turn the overlay on / off", null, (s, e) => Toggle());
        menu.Items.Add("Quit", null, (s, e) => Quit());
        tray.Icon = new Icon(Icon, SystemInformation.SmallIconSize); tray.Text = "Festival OD"; tray.ContextMenuStrip = menu; tray.DoubleClick += (s, e) => ShowUp(); tray.Visible = true;

        Analyses.Finished += (f, json) => { result = Say(json); songsChanged = true; };
        timer.Tick += (s, e) => Tick();
        FormClosing += OnClosing;
        Load += (s, e) => { LoadSongs(); StartMode(); timer.Start(); songs.Select(); if (test.DemoShot != "") Pictures(); };
    }
    protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); Dark.TitleBar(Handle); }

    // ---------------------------------------------------------------- pages
    void ShowPage(Panel page)
    {
        if (page != settingsPage && mode != null && mode.Overlay.Movable) MoveOverlay();      // left while moving it: the place counts
        foreach (var p in new[] { songsPage, songPage, settingsPage }) p.Visible = p == page;
        note = ""; bool back = page != songsPage;
        gear.Text = back ? "\uE72B" : "\uE713"; gear.AccessibleName = back ? "Back" : "Settings";
    }

    void FillSettingsPage()
    {
        var t = new TableLayoutPanel { AutoSize = true, ColumnCount = 2, Dock = DockStyle.Top, Padding = new Padding(Px(14), Px(4), Px(14), Px(14)) };
        Func<string, Control[], FlowLayoutPanel> row = (label, controls) =>
        {
            t.Controls.Add(new Label { Text = label, AutoSize = true, ForeColor = Dark.Dim, Margin = new Padding(Px(3), Px(15), Px(16), Px(3)) });
            var f = new FlowLayoutPanel { AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = new Padding(0, Px(8), 0, Px(4)) };
            f.Controls.AddRange(controls); t.Controls.Add(f); return f;
        };
        for (int i = 0; i < 6; i++)
        {
            var k = keys[i] = new TextBox { Width = Px(i < 5 ? 44 : 110), ReadOnly = true, TextAlign = HorizontalAlignment.Center, BackColor = Dark.Raised,
                ForeColor = Dark.Text, BorderStyle = BorderStyle.FixedSingle, Margin = new Padding(Px(3), Px(4), Px(3), Px(3)) };
            k.PreviewKeyDown += (s, e) => e.IsInputKey = true;
            k.KeyDown += (s, e) => { e.SuppressKeyPress = e.Handled = true; if (e.KeyCode != Keys.F8 && e.KeyCode != Keys.F9 && e.KeyCode != Keys.F10) k.Text = e.KeyCode.ToString(); };
            k.Enter += (s, e) => { k.BackColor = Dark.Accent; Note("Press the new key.", false); };
            k.Leave += (s, e) => { k.BackColor = Dark.Raised; Note("", false); };
            k.TextChanged += Changed;
        }
        foreach (var b in new[] { move, center, add, openLogs, cleanUp }) b.Margin = new Padding(Px(3), Px(2), Px(5), Px(3));
        row("Advice", advice).FlowDirection = FlowDirection.TopDown; advice[0].Margin = new Padding(Px(3), Px(7), Px(3), Px(3));
        row("Lane keys", new Control[] { keys[0], keys[1], keys[2], keys[3], keys[4] });
        row("Overdrive key", new Control[] { keys[5] });
        row("Sound", new Control[] { sound }); row("Volume", new Control[] { volume });
        row("Overlay", new Control[] { compact }); row("", new Control[] { move, center }); row("", new Control[] { badge }); row("On the highway", new Control[] { marks });
        row("Add a song", new Control[] { add });
        var size = new Label { Text = "For finding a problem, about 50 MB a song with the recordings.", AutoSize = true, ForeColor = Dark.Dim, Font = new Font("Segoe UI", 9) };
        var logRow = row("Log mode", new Control[] { logs, openLogs, size }); logRow.SetFlowBreak(openLogs, true);
        var recRow = row("Recordings", new Control[] { cleanUp, recSize }); recRow.SetFlowBreak(cleanUp, true);
        cleanUp.Click += (s, e) => CleanUp();
        settingsPage.Controls.Add(t);
        foreach (var a in advice) a.CheckedChanged += Changed; sound.CheckedChanged += Changed; compact.CheckedChanged += Changed; marks.CheckedChanged += Changed; badge.CheckedChanged += Changed; logs.CheckedChanged += Changed; volume.ValueChanged += Changed;
        move.Click += (s, e) => MoveOverlay(); add.Click += (s, e) => AddVideo();
        openLogs.Click += (s, e) => { Directory.CreateDirectory(LogsDir); Process.Start("explorer.exe", "\"" + LogsDir + "\""); };
        center.Click += (s, e) =>
        {
            if (mode != null && mode.Overlay.Movable) MoveOverlay();
            set.Opt.X = set.Opt.Y = -1; SaveAndRestart(); Note("Back at the default place.", false);
        };
    }

    static Icon AppIcon()        // app\icon.ico, embedded by build.cmd (also the icon of the exe)
    {
        using (var f = typeof(MainForm).Assembly.GetManifestResourceStream("icon.ico")) return new Icon(f);
    }

    // ---------------------------------------------------------------- the automatic mode
    void Toggle() { if (mode != null) { restart = false; mode.Close(); } else StartMode(); }

    void StartMode()
    {
        restart = false;
        if (mode != null || quitting) return;
        Analyses.OutDir = set.Opt.SongsPath; OdOverlay.LearnAgain = set.LearnAgain; marked = set.LearnAgain.Count;
        AutoMode m = null; string last = ""; Action<string> listen = l => { if (l.Trim() != "") last = l; };
        Log.Written += listen;
        try { m = AutoMode.Open(set.Opt); }
        catch (Exception e) { Log.Line(e.Message); }
        finally { Log.Written -= listen; }
        problem = m == null ? last : "";
        if (m == null) return;
        mode = m;
        m.Closed += () => { mode = null; move.Text = "Move it"; if (restart) BeginInvoke(new Action(StartMode)); };
        m.Show();
    }

    // new settings: the overlay starts again, but never in the middle of a song (Tick)
    void SaveAndRestart() { set.Save(); restart = mode != null; LoadSongs(); }

    void Tick()
    {
        if (changedAt != DateTime.MaxValue && (DateTime.Now - changedAt).TotalMilliseconds > 600) ApplySettings();
        int n; lock (set.LearnAgain) n = set.LearnAgain.Count;
        if (n != marked) { marked = n; set.Save(); songsChanged = true; }        // a marked song has been learned
        if (songsChanged) { songsChanged = false; LoadSongs(); }
        if (quitting) { if (mode == null && Analyses.Pending == 0) { timer.Stop(); tray.Visible = false; Application.Exit(); return; } }
        else if (restart && mode != null && mode.State == "Waiting") mode.Close();
        ShowState();
    }

    // the RESULT line of an analysis in plain words
    static string Say(string json)
    {
        object v; Dictionary<string, object> d = null;
        try { if (json != null) d = new JavaScriptSerializer().DeserializeObject(json) as Dictionary<string, object>; } catch (ArgumentException) { }
        string status = d != null && d.TryGetValue("status", out v) ? v as string : "failed", title = d != null && d.TryGetValue("title", out v) ? v as string : "";
        if (status == "failed") return "The last song could not be learned. Play it again.";
        if (d.ContainsKey("kept")) return "The earlier advice was better and stays: " + title;
        return status == "incomplete" ? "Learned with a gap: " + title + "\nChoose \"Learn again\" and play it once more." : "Learned: " + title;
    }

    void ShowState()
    {
        string st = mode == null ? "" : mode.State, text, more; Color c = Dark.Good;
        var ov = mode == null ? null : mode.Overlay; var plan = ov == null ? null : ov.Plan;
        string song = plan == null ? "" : plan.Title != "" ? plan.Title : plan.Folder;
        switch (st)
        {
            case "Waiting":
                text = "Waiting for a song";
                more = ov.LearnNext ? "The next song will be learned again." : result != "" ? result : "Just play. New songs are learned, known ones get advice."; break;
            case "Listening": text = "Which song is it?"; more = "It is recognised in a few seconds."; break;
            case "Advice": text = song; more = "Follow the overlay for Overdrive."; break;
            case "Learning":
                c = Dark.Bad; text = song != "" ? "Learning " + song : "Learning a new song"; more = "Play without Overdrive and complete every phrase."; result = ""; break;
            case "After": text = "Song over"; more = "Open STATS on the results screen for a few seconds."; break;
            default:
                c = problem != "" ? Dark.Bad : Dark.Dim;
                text = quitting ? "Closing ..." : problem != "" ? "The overlay cannot start" : "The overlay is off";
                more = quitting ? "The last song is still being analysed." : problem != "" ? problem : "Turn it on to get advice and to learn songs."; break;
        }
        if (Analyses.Running != "" && !quitting && (st == "Waiting" || st == "" && problem == ""))
        {
            more = string.Format("Analysing a song ... {0} %\nYou can go on playing.", Analyses.Percent);
        }
        bool later = restart && st != "Waiting", say = settingsPage.Visible && note != "" && !(later && note == "Saved.");
        if (later) more = "The new settings apply after this song.";
        info.ForeColor = !say ? Dark.Dim : noteBad ? Dark.Bad : Dark.Good;
        SetText(state, text); SetText(info, say ? note : more);
        if (dot.ForeColor != c) { dot.ForeColor = c; dot.Invalidate(); }
        onOff.Enabled = !quitting; SetText(onOff, mode == null ? "Turn the overlay on" : "Turn the overlay off");
    }
    static void SetText(Control c, string t) { if (c.Text != t) c.Text = t; }

    // ---------------------------------------------------------------- songs
    void LoadSongs()
    {
        string was = songs.Selected != null ? songs.Selected.Folder : ""; var rows = new List<SongRow>();
        if (Directory.Exists(set.Opt.SongsPath))
            foreach (var d in Directory.GetDirectories(set.Opt.SongsPath))
                try
                {
                    var plans = Array.ConvertAll(new[] { "overlay_robust.json", "overlay.json", "overlay_safe.json" }, f => Path.Combine(d, f));
                    var p = File.Exists(plans[1]) ? SongPlan.Load(plans[1]) : null;
                    if (p == null) continue; bool again; lock (set.LearnAgain) again = set.LearnAgain.Contains(p.Folder);
                    var all = new[] { File.Exists(plans[0]) ? SongPlan.Load(plans[0]) : null, p, File.Exists(plans[2]) ? SongPlan.Load(plans[2]) : null };
                    rows.Add(new SongRow { Plans = all, Folder = p.Folder, Dir = p.Dir, Title = p.Title != "" ? p.Title : p.Folder, Written = p.Written, Again = again, Gap = !p.Complete,
                        About = p.Artist + (p.Artist != "" && p.Instrument != "" ? "  \u00B7  " : "") + p.Instrument, Score = Num((all[Used] ?? p).ScoreOptimal) });
                }
                catch (Exception e) { Log.Line("Song " + Path.GetFileName(d) + " cannot be read: " + e.Message); }
        rows.Sort((a, b) => b.Written.CompareTo(a.Written));
        allRows = rows; Filter(was);
        if (!songPage.Visible) return;                  // the open song: its new numbers
        var open = rows.Find(r => r.Folder == shown);
        if (open != null) ShowSong(open); else ShowPage(songsPage);
    }
    string beforeFolder = ""; int beforeTop = -1;      // the list before the search
    void ClearSearch() { search.Text = ""; songs.Focus(); }

    void Filter(string folder)
    {
        var words = search.Text.Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries);
        var ci = CultureInfo.InvariantCulture.CompareInfo; var how = CompareOptions.IgnoreCase | CompareOptions.IgnoreNonSpace;
        var rows = allRows.FindAll(r => Array.TrueForAll(words, w => ci.IndexOf(r.Title + " " + r.About + " " + r.Folder, w, how) >= 0));
        songs.Fill(rows, folder);
        searchBar.Visible = allRows.Count > 0; empty.Visible = allRows.Count == 0;
        songs.Visible = rows.Count > 0; noMatch.Visible = allRows.Count > 0 && rows.Count == 0;
    }
    [System.Runtime.InteropServices.DllImport("user32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)]
    static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr w, string l);

    int Used { get { return set.Opt.Safe ? 2 : set.Opt.Best ? 1 : 0; } }      // the plan the advice follows
    static string Num(double v) { return v.ToString("N0", CultureInfo.InvariantCulture); }

    // the page of one song: the scores of its plans against the one in use
    void ShowSong(SongRow r)
    {
        shown = r.Folder; int used = r.Plans[Used] != null ? Used : 1; double mine = r.Plans[used].ScoreOptimal;
        songPage.SuspendLayout();
        while (songPage.Controls.Count > 0) songPage.Controls[0].Dispose();
        var t = new TableLayoutPanel { AutoSize = true, ColumnCount = 3, Dock = DockStyle.Top, Padding = new Padding(Px(17), 0, Px(20), Px(14)) };
        t.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100)); t.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize)); t.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        Font big = new Font("Segoe UI Semibold", 11), small = new Font("Segoe UI", 9);
        t.Disposed += (s, e) => { big.Dispose(); small.Dispose(); };
        Func<string, Font, Color, int, Label> text = (s, f, c, above) => new Label { Text = s, Font = f, ForeColor = c, AutoSize = true, UseMnemonic = false,
            MaximumSize = new Size(Px(480), 0), Margin = new Padding(Px(3), Px(above), Px(3), 0) };
        Action<Control> wide = c => { t.Controls.Add(c); t.SetColumnSpan(c, 3); };
        Action<string, string, string, string, Color> row = (name, about, score, diff, c) =>
        {
            t.Controls.Add(text(name, big, c, 14));
            foreach (var l in new[] { text(score, big, c, 14), text(diff, small, Dark.Dim, 17) }) { l.Anchor = AnchorStyles.Top | AnchorStyles.Right; t.Controls.Add(l); }
            wide(text(about, small, Dark.Dim, 1));
        };
        wide(text(r.Title, state.Font, Dark.Text, 0)); wide(text(r.About, Font, Dark.Dim, 2));
        wide(text("Score of a perfect run", small, Dark.Dim, 22));
        for (int i = 0; i < 3; i++)
        {
            var p = r.Plans[i];
            if (p == null) { row(PlanNames[i], "Learn the song again to get it.", "-", "", Dark.Dim); continue; }
            double d = p.ScoreOptimal - mine; int n = p.T.Length;
            row(PlanNames[i], n + (n == 1 ? " activation" : " activations") + (i == used ? "  \u00B7  the overlay follows this one" : ""), Num(p.ScoreOptimal),
                i == used ? "" : d == 0 ? "the same" : (d > 0 ? "+" : "\u2212") + Num(Math.Abs(d)), i == used ? Dark.Link : Dark.Text);
        }
        double none = r.Plans[used].ScoreBase;
        if (none > 0) row("Without Overdrive", "", Num(none), "\u2212" + Num(mine - none), Dark.Text);
        if (r.Again) wide(text("It will be learned again the next time you play it.", Font, Dark.Link, 12));
        else if (r.Gap) wide(text("A part of the song was missed when it was learned. The advice works, one more run without Overdrive completes it.", Font, Dark.Warn, 12));
        var again = Dark.Button(r.Again ? "Do not learn it again" : "Learn it again next time"); again.Margin = new Padding(Px(3), Px(16), Px(3), Px(3));
        again.Click += (s, e) => BeginInvoke(new Action(() => MarkAgain(r)));      // it rebuilds this page
        wide(again); songPage.Controls.Add(t); songPage.ResumeLayout(); ShowPage(songPage);
    }

    void SongMenu(SongRow r, Point at)
    {
        var m = Dark.Menu();
        m.Items.Add("Compare the scores", null, (s, e) => ShowSong(r));
        m.Items.Add(r.Again ? "Do not learn it again" : "Learn it again next time", null, (s, e) => MarkAgain(r));
        m.Items.Add("Delete ...", null, (s, e) => DeleteSong(r));
        m.Closed += (s, e) => BeginInvoke(new Action(m.Dispose));      // after its click has run
        m.Show(songs, at);
    }

    void MarkAgain(SongRow r)             // the next time this song is recognised it is learned instead of advised on
    {
        lock (set.LearnAgain) { if (!set.LearnAgain.Remove(r.Folder)) set.LearnAgain.Add(r.Folder); marked = set.LearnAgain.Count; }
        set.Save(); LoadSongs();
    }

    void DeleteSong(SongRow r)
    {
        if (Analyses.Pending > 0) { MessageBox.Show(this, "A song is being analysed. Try again when it is done.", "Festival OD"); return; }
        if (MessageBox.Show(this, "Move \"" + r.Title + "\" to the Recycle Bin?\n\nIt will be learned again the next time you play it.", "Delete the song",
            MessageBoxButtons.OKCancel, MessageBoxIcon.None, MessageBoxDefaultButton.Button2) != DialogResult.OK) return;
        try
        {
            FileIO.FileSystem.DeleteDirectory(r.Dir, FileIO.UIOption.OnlyErrorDialogs, FileIO.RecycleOption.SendToRecycleBin);
            Log.Line("Moved to the Recycle Bin: " + r.Dir);
            lock (set.LearnAgain) set.LearnAgain.Remove(r.Folder);       // Tick saves it
        }
        catch (Exception e) { Log.Line("Not deleted: " + e.Message); MessageBox.Show(this, e.Message, "Not deleted"); }
        if (OdOverlay.SongsDir != "") OdOverlay.ReloadSongs();
        LoadSongs();
    }

    void AddVideo()
    {
        using (var d = new OpenFileDialog { Title = "A recording of one whole song (1920x1080), played without Overdrive", Filter = "Videos|*.mp4;*.mkv;*.mov|All files|*.*" })
        {
            if (d.ShowDialog(this) != DialogResult.OK) return;
            Directory.CreateDirectory(set.Opt.SongsPath); Analyses.OutDir = set.Opt.SongsPath;
            Analyses.Add(d.FileName); ShowPage(songsPage);
        }
    }

    // ---------------------------------------------------------------- settings
    void Changed(object sender, EventArgs e) { if (!filling) changedAt = DateTime.Now; }

    void ShowSettings()
    {
        filling = true;
        var o = set.Opt; var lanes = o.Lanes.Split(',');
        for (int i = 0; i < 5; i++) keys[i].Text = lanes[i].Trim();
        keys[5].Text = o.OdKey; sound.Checked = o.Sound; compact.Checked = o.Compact; marks.Checked = o.Marks; badge.Checked = o.PlanBadge; logs.Checked = o.KeepLog;
        volume.Value = Math.Max(0, Math.Min(100, (int)Math.Round(o.Volume * 100))); advice[o.Safe ? 2 : o.Best ? 1 : 0].Checked = true;
        filling = false;
        ShowRecordings();
    }

    // ---- the screen recordings: a learned song keeps the takes listed in its plan.txt ("Learn captures: ..."), needed to
    // merge a later take. The others (runs in Log mode, replaced or broken takes of deleted songs, capture tests) are not
    // needed by anything; Clean up moves them to the Recycle Bin. Videos and other files are never touched.
    List<FileInfo> Unneeded(out long all)
    {
        all = 0; var r = new List<FileInfo>();
        var dir = new DirectoryInfo(set.Opt.TakesPath);
        if (!dir.Exists) return r;
        var listed = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        if (Directory.Exists(set.Opt.SongsPath))
            foreach (var d in Directory.GetDirectories(set.Opt.SongsPath))
            {
                string p = Path.Combine(d, "plan.txt");
                if (!File.Exists(p)) continue;
                try
                {
                    foreach (var l in File.ReadAllLines(p))
                        if (l.StartsWith("Learn captures: ")) foreach (var x in l.Substring(16).Split(',')) listed.Add(x.Trim());
                }
                catch (IOException) { }
            }
        var young = DateTime.Now.AddMinutes(-30);           // a take being recorded or waiting for its analysis
        foreach (var f in dir.GetFiles())
        {
            all += f.Length;
            if (f.Name.StartsWith("live_", StringComparison.OrdinalIgnoreCase) && f.Extension.Equals(".fcap", StringComparison.OrdinalIgnoreCase)
                && !listed.Contains(f.Name) && f.LastWriteTime < young) r.Add(f);
        }
        return r;
    }

    static string Bytes(long b) { return b >= 1L << 30 ? (b / (double)(1L << 30)).ToString("0.0", CultureInfo.InvariantCulture) + " GB" : (b >> 20) + " MB"; }

    void ShowRecordings()
    {
        long all; var u = Unneeded(out all); long free = 0; foreach (var f in u) free += f.Length;
        recSize.Text = u.Count == 0 ? Bytes(all) + ", all of it needed by your songs or your own files."
            : Bytes(all) + ", of it " + Bytes(free) + " (" + u.Count + (u.Count == 1 ? " recording" : " recordings") + ") no song needs.";
        cleanUp.Enabled = u.Count > 0;
    }

    void CleanUp()
    {
        if (Analyses.Pending > 0) { MessageBox.Show(this, "A song is being analysed. Try again when it is done.", "Festival OD"); return; }
        long all; var u = Unneeded(out all); long free = 0; foreach (var f in u) free += f.Length;
        if (u.Count == 0) { ShowRecordings(); return; }
        if (MessageBox.Show(this, "Move " + u.Count + (u.Count == 1 ? " recording" : " recordings") + " (" + Bytes(free) + ") to the Recycle Bin?\n\n"
            + "No song needs them: runs in Log mode, older takes and tests. The takes of your songs stay.", "Clean up the recordings",
            MessageBoxButtons.OKCancel, MessageBoxIcon.None, MessageBoxDefaultButton.Button2) != DialogResult.OK) return;
        int n = 0;
        foreach (var f in u)
            try { FileIO.FileSystem.DeleteFile(f.FullName, FileIO.UIOption.OnlyErrorDialogs, FileIO.RecycleOption.SendToRecycleBin); n++; }
            catch (Exception e) { Log.Line("Not deleted: " + f.Name + ": " + e.Message); }
        Log.Line("Moved " + n + " recordings to the Recycle Bin (" + Bytes(free) + ")");
        ShowRecordings(); Note("Moved " + n + (n == 1 ? " recording" : " recordings") + " to the Recycle Bin.", false);
    }

    void ApplySettings()
    {
        changedAt = DateTime.MaxValue;
        var names = Array.ConvertAll(keys, k => k.Text);
        if (new HashSet<string>(names).Count < 6) { Note("Every key must be different. Not saved.", true); return; }
        var o = set.Opt; var n = o.Copy();
        n.Lanes = string.Join(",", names, 0, 5); n.OdKey = names[5]; n.Sound = sound.Checked; n.Compact = compact.Checked; n.Marks = marks.Checked; n.PlanBadge = badge.Checked; n.KeepLog = logs.Checked; n.Volume = volume.Value / 100.0;
        n.Robust = false; n.Best = advice[1].Checked; n.Safe = advice[2].Checked;
        if (o.Compact != n.Compact) n.X = n.Y = -1;                 // the two windows have different places
        try { n.Check(); } catch (OptionException e) { Note(e.Message, true); return; }
        set.Opt = n; LogMode(); SaveAndRestart(); Note("Saved.", false);
    }

    // the log mode: the program's lines in logs\ next to songs\; the key log and the screen strips of every song come with KeepLog
    string LogsDir { get { string s = set.Opt.SongsPath.TrimEnd('\\'); return Path.Combine(Path.GetDirectoryName(s) ?? s, "logs"); } }
    void LogMode()
    {
        try { Log.ToFile(set.Opt.KeepLog ? LogsDir : null); }
        catch (Exception e) { Note("The log cannot be written: " + e.Message, true); return; }
        if (!set.Opt.KeepLog) return;
        var size = ScreenInfo.Size();
        Log.Line(string.Format("Festival OD {0}, {1}, screen {2}x{3}, scaling {4} %", Application.ProductVersion, Environment.OSVersion.VersionString, size[0], size[1], Px(100)));
        Log.Line("Settings: " + set.Json().Replace("\n", "").Replace("  ", " "));
    }
    void Note(string text, bool bad) { note = text; noteBad = bad; ShowState(); }

    void MoveOverlay()
    {
        if (mode == null) { Note("Turn the overlay on first.", true); return; }
        bool on = !mode.Overlay.Movable; mode.Overlay.Movable = on;
        move.Text = on ? "Done" : "Move it";
        if (on) { Note("Drag the overlay with the mouse, then press Done.", false); return; }
        set.Opt.X = Math.Max(0, mode.Overlay.Left); set.Opt.Y = Math.Max(0, mode.Overlay.Top); set.Save();
        Note("Saved.", false);
    }

    // ---------------------------------------------------------------- window and tray
    public void ShowUp() { Show(); if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal; Activate(); }

    void OnClosing(object sender, FormClosingEventArgs e)
    {
        if (changedAt != DateTime.MaxValue) ApplySettings();
        if (e.CloseReason != CloseReason.UserClosing) { tray.Visible = false; if (mode != null) mode.Close(); return; }      // Quit, Windows shutting down
        e.Cancel = true; Hide();
        if (trayHint) return;
        trayHint = true;
        new Toast("Festival OD is still running", "It waits for songs. Quit it with a right click on its icon.", ShowUp).Show();
    }

    void Quit() { quitting = true; restart = false; if (mode != null) mode.Close(); }      // Tick ends the program once the analysis is done

    // test (--window --shot BASE): a picture of both pages; then quit, with --replay after its end
    void Pictures()
    {
        int i = 0; var t = new Timer { Interval = 1200 };
        t.Tick += (s, e) =>
        {
            if (i < 4)          // the songs, the search (a word of the second song's title), the settings, their end
            {
                using (var b = new Bitmap(Width, Height))
                {
                    DrawToBitmap(b, new Rectangle(0, 0, Width, Height));
                    b.Save(test.DemoShot + new[] { "_songs.png", "_search.png", "_settings.png", "_settings_end.png" }[i], ImageFormat.Png);
                }
                if (++i == 1 && allRows.Count > 1) search.Text = allRows[1].Title.Split(' ')[0].ToLowerInvariant();
                if (i == 2) { search.Text = ""; ShowPage(settingsPage); }
                if (i == 3) settingsPage.ScrollControlIntoView(recSize);
            }
            else if (test.Replay == "" || mode == null) { t.Stop(); Quit(); }
        };
        t.Start();
    }
}
