<#
Overdrive overlay for Fortnite Festival (nothing to install, Windows PowerShell 5.1).

Usually started via the launchers in the project folder (they add -Compact):
    sh overlay.sh [SONG] [options]          (WSL)
    overlay.cmd [SONG] [options]            (Windows, or double-click = automatic mode)
Directly:  powershell -ExecutionPolicy Bypass -File overlay.ps1 [-Song NAME | -Json path\overlay.json] [options]

Without SONG: the automatic mode. The overlay stays open and watches the screen: a song it knows (songs/, by the
title and instrument in the game's HUD, else by its notes) gets the Overdrive advice; any other song is learned -
play it without Overdrive, complete every phrase and open the results (STATS) - and is analysed in the background
while you go on. A take with a lost phrase is merged with the next take of the song. F8 = learn the song again.
(No screen capture - another resolution, -NoCapture - : the newest song is used, as before.)
With SONG (a folder in songs/): that song's plan only, armed with F8.

Options:   -OdKey Space  -Lanes "D,F,J,K,L"  -X/-Y window position (-1 = default)
           -Compact     small window next to the highway at the hit line: big 3 - 2 - 1 - NOW in the note colour
           -Robust      the robust plan (default): still works when the Overdrive press is up to 50 ms early or late
           -Best        the plan with the highest score when every press is exact
           -Safe        the safe plan: activations only during a hold or on the first note after a pause
           -NoSound     no audio count-in (otherwise a warning tone, clicks before the activation and a high tone on the note)
           -AudioLeadMs play sounds this much earlier (Windows audio latency, default 60; raise it if the tone is late)
           -Volume      volume 0-1 (default 0.6)
           -CountEvery  beats between count-in clicks (default 2, about 0.76 s at 158 BPM; 1 = every beat)
           -CountClicks number of clicks before the tone (default 3)
           -WarnS       low warning tone this many seconds before the activation (default 4, 0 = off)
           -Learn       no plan: record the screen strips while you play a new song (F8 = start a take,
                        F10 = stop); the last take is then analysed like a video and lands in songs/
           -CaptureTest record for -Seconds (default 30) and print the capture rate (run it in the game)
           -NoCapture   do not read the screen (sync from key presses only)
           -Log         keep the key log (overlay_log_*.csv in the song folder) and the screen strips
                        (recordings\live_*.fcap) of songs played with advice; takes of learned songs are always kept
           -Replay FILE test without the game: a capture file plays the screen for the automatic mode (nothing is
                        kept or analysed); -ReplayFast = no window, as fast as the file reads; -ReplayFrom S;
                        -NoOcr = songs are recognised by their notes only; -SongsDir DIR = the song folders;
                        -ReplayKeep = the takes are kept (-TakesDir DIR) and analysed; -DemoShot BASE = a picture
                        of the window in every state (BASE_<time>s_<state>.png)

Keys (work while the game has focus):
    F8  = with SONG: get ready / restart (press it in the lobby or during the countdown before the song)
          automatic mode: learn this (or the next) song again; after a song: do not wait for the results screen
    F10 = close the overlay
Sync: from the screen - the notes crossing the scan row (1920x1080) set the clock; without screen capture the first
press of D/F/J/K/L after F8 is the first note and later presses fine-tune the clock. The game must run in Windowed
Fullscreen (not exclusive fullscreen). After the song the overlay shows a summary. With -Log it also saves
overlay_log_*.csv (key press times) next to the JSON file and the screen strips in recordings/live_*.fcap.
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
    [switch]$Robust,               # use the robust plan (overlay_robust.json: tolerates a press 50 ms off) - the default
    [switch]$Best,                 # use the plan with the highest score (overlay.json)
    [int]$AudioLeadMs = 60,
    [double]$Volume = 0.6,
    [int]$CountEvery = 2,
    [int]$CountClicks = 3,
    [double]$WarnS = 4,
    [double]$DemoAt = -1,          # test: start already synced at this song time, screenshot after 2.5 s, close
    [string]$DemoShot = "",
    [switch]$Log,                  # save overlay_log_*.csv (key press times) next to the JSON file
    [string]$ReplayLog = "",       # test: print the after-song report for a saved overlay_log_*.csv and exit
    [switch]$Learn,                # record a new song from the screen, then analyse it
    [switch]$CaptureTest,          # measure the screen capture for -Seconds
    [int]$Seconds = 30,
    [switch]$NoCapture,            # no screen capture: sync from key presses
    [string]$Replay = "",          # test: this .fcap plays the screen for the automatic mode
    [switch]$ReplayFast,           # ... without a window, as fast as the file reads
    [double]$ReplayFrom = 0,       # ... from this many seconds into the file
    [switch]$NoOcr,                # test: do not read the HUD text (songs are recognised from their notes only)
    [switch]$ReplayKeep,           # test: the takes of a -Replay are kept and analysed like real ones (with -TakesDir / -SongsDir)
    [string]$TakesDir = "",        # the folder for the takes (default: recordings\ of the project)
    [string]$SongsDir = ""         # the folder with the song folders (default: songs\ next to this script)
)

$cs = @'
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

// one song's plan (songs/<folder>/overlay*.json): the notes for the sync and the display, the activations
public class SongPlan
{
    public string Folder = "", Dir = "", JsonFile = "", Title = "", Artist = "", Instrument = "", Status = "ok", Problem = "";
    public DateTime Written;
    public double[] NoteT = new double[0]; public int[] NoteL = new int[0], NoteMask = new int[0];   // mask: bit per lane (chords)
    public double[] T, Lo, Hi, PrevT, NextT, End, Spb; public int[] PrevL, NextL; public bool[] Hold;
    public double[][] Phrases = new double[0][]; public int[] Lost = new int[0];
    public double ScoreOptimal;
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
        var acts = d.TryGetValue("activations", out o) ? o as object[] : null; if (acts == null) acts = new object[0];
        int m = acts.Length;
        p.T = new double[m]; p.Lo = new double[m]; p.Hi = new double[m]; p.PrevT = new double[m]; p.NextT = new double[m];
        p.End = new double[m]; p.Spb = new double[m]; p.PrevL = new int[m]; p.NextL = new int[m]; p.Hold = new bool[m];
        for (int i = 0; i < m; i++)
        {
            var a = (Dictionary<string, object>)acts[i];
            Func<string, object> get = k => { object v; return a.TryGetValue(k, out v) ? v : null; };
            p.T[i] = D(get("target")); p.Lo[i] = D(get("lo")); p.Hi[i] = D(get("hi")); p.End[i] = D(get("end")); p.Spb[i] = D(get("spb"));
            p.PrevT[i] = D(At(get("prev"), 0)); p.PrevL[i] = Lane(At(get("prev"), 1));
            p.NextT[i] = D(At(get("next"), 0)); p.NextL[i] = Lane(At(get("next"), 1));
            p.Hold[i] = get("hold") is bool && (bool)get("hold");
        }
        var ph = d.TryGetValue("phrases", out o) ? o as object[] : null;
        if (ph != null) { p.Phrases = new double[ph.Length][]; for (int i = 0; i < ph.Length; i++) p.Phrases[i] = new[] { D(At(ph[i], 0)), D(At(ph[i], 1)) }; }
        var lost = d.TryGetValue("lost", out o) ? o as object[] : null;
        if (lost != null) { p.Lost = new int[lost.Length]; for (int i = 0; i < lost.Length; i++) p.Lost[i] = Convert.ToInt32(lost[i]); }
        p.ScoreOptimal = d.TryGetValue("score_optimal", out o) ? D(o) : 0;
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
            catch (Exception e) { Console.WriteLine("Song " + Path.GetFileName(dir) + " not loaded: " + e.Message); }
        }
        all.Sort((a, b) => b.Written.CompareTo(a.Written));
        var seen = new HashSet<string>(); var outp = new List<SongPlan>();
        foreach (var p in all)
            if (p.Title == "" || p.NoteT.Length == 0 || seen.Add(SongMatch.Slug(p.Title) + "|" + p.Instrument)) { if (p.NoteT.Length > 0) outp.Add(p); }
        return outp;
    }
}

// Which song is on the screen? First the HUD text (title and instrument, the artist when titles clash); when that does
// not settle it (a title that scrolls, a misread), the notes on the scan row against every known chart.
public class SongMatch
{
    readonly List<SongPlan> songs; string last;
    public SongMatch(List<SongPlan> known) { songs = known; }

    public static string Slug(string s)
    {
        var sb = new StringBuilder();
        foreach (char c in (s ?? "").ToLowerInvariant()) if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) sb.Append(c);
        return sb.ToString();
    }

    public static string InstrumentOf(string text)      // as hud.instrument_of
    {
        string up = (text ?? "").ToUpperInvariant();
        return up.Contains("VOCAL") ? "Tap Vocals" : up.Contains("BASS") ? "Bass" : up.Contains("LEAD") ? "Lead" : up.Contains("DRUM") ? "Drums" : null;
    }

    // one reading of the HUD -> the known song it names, or null (no such song, or not sure): the instrument must be the
    // song's and the title read must be the song's title, or a piece of it (6+ characters: a long title scrolls and
    // shows only a part) that fits no other song. Two readings in a row must agree.
    public SongPlan Text(string artist, string title, string instrument)
    {
        string inst = InstrumentOf(instrument), t = Slug(title), a = Slug(artist);
        SongPlan hit = null;
        if (inst != null && t.Length >= 3)
        {
            var c = songs.FindAll(s => s.Instrument == inst && s.Title != "" && Piece(Slug(s.Title), t));
            if (c.Count > 1 && a.Length >= 4)
            {
                var c2 = c.FindAll(s => { string sa = Slug(s.Artist); return sa != "" && (sa.Contains(a) || a.Contains(sa)); });
                if (c2.Count > 0) c = c2;
            }
            if (c.Count == 1) hit = c[0];
        }
        string key = hit != null ? hit.Folder : null;
        bool again = key != null && key == last;
        last = key;
        return again ? hit : null;
    }

    // is `read` the title or a piece of it? A scrolling title is cut in the middle of a letter at both ends and the OCR
    // misreads those (Sunflower: "Inflower - Spider-Man: Into the", "... Into tl"), so of a long piece (16+ characters)
    // up to 3 characters at each end, 4 in all, may be wrong
    static bool Piece(string title, string read)
    {
        if (title == read) return true;
        if (read.Length < 6) return false;
        if (title.Contains(read)) return true;
        if (read.Length < 16) return false;
        for (int i = 0; i <= 3; i++)
            for (int j = 0; j <= 3 && i + j <= 4; j++)
                if (title.Contains(read.Substring(i, read.Length - i - j))) return true;
        return false;
    }

    // two readings of the same text? A run of 4 characters in common (a title scrolls and is misread at its ends)
    public static bool Alike(string a, string b)
    {
        int n = Math.Min(4, Math.Min(a.Length, b.Length)); if (n < 3) return false;
        for (int i = 0; i + n <= b.Length; i++) if (a.Contains(b.Substring(i, n))) return true;
        return false;
    }

    // the notes seen so far (time, lane) against every chart -> the song, or null. best / second = share of the notes that
    // fit the best and the next chart. A song is taken when 80 % fit and no other chart comes within 25 points; with
    // 20 notes several charts that fit are the same song in more than one folder (the newest wins).
    public SongPlan Notes(List<KeyValuePair<double, int>> seen, out double best, out double second)
    {
        best = second = 0; SongPlan hit = null; var good = new List<SongPlan>();
        foreach (var s in songs)
        {
            double f = Fit(s, seen);
            if (f > best) { second = best; best = f; hit = s; } else if (f > second) second = f;
            if (f >= 0.8) good.Add(s);
        }
        if (hit == null || best < 0.8) return null;
        if (second <= best - 0.25) return hit;
        if (seen.Count < 20) return null;
        good.Sort((x, y) => (x.Title == "") != (y.Title == "") ? (x.Title == "" ? 1 : -1) : y.Written.CompareTo(x.Written));
        return good[0];                              // a folder with the song's name first, then the newest
    }

    // share of the seen notes that hit a chart note of their lane (60 ms) at the best clock shift: the first note seen
    // may be the chart's first note, a later one (notes missed: up to 2 s) or a flash before the song (up to 30 s)
    public static double Fit(SongPlan s, List<KeyValuePair<double, int>> seen)
    {
        const double lo = -2.0, hi = 30.0, bin = 0.01; const int tol = 6;
        int nb = (int)((hi - lo) / bin) + 1, best = 0;
        var cnt = new short[nb]; var mark = new short[nb];
        double h0 = seen[0].Key;
        for (int i = 0; i < seen.Count; i++)
        {
            double h = seen[i].Key - h0; int lane = seen[i].Value;
            int j = Array.BinarySearch(s.NoteT, h - hi); if (j < 0) j = ~j;
            for (; j < s.NoteT.Length && s.NoteT[j] <= h - lo; j++)
            {
                if (((s.NoteMask[j] >> lane) & 1) == 0) continue;
                int b = (int)Math.Round((h - s.NoteT[j] - lo) / bin);
                for (int k = Math.Max(0, b - tol); k <= Math.Min(nb - 1, b + tol); k++)
                    if (mark[k] != i + 1) { mark[k] = (short)(i + 1); if (++cnt[k] > best) best = cnt[k]; }
            }
        }
        return (double)best / seen.Count;
    }
}

// images for the Windows OCR, read by a worker in its own PowerShell runspace (overlay.ps1); Then runs on that thread
public class OcrJob
{
    public double T;
    public readonly List<byte[]> Images = new List<byte[]>();           // BGRA
    public readonly List<int> W = new List<int>(), H = new List<int>();
    public string[] Texts = new string[0];
    public readonly ManualResetEvent Ready = new ManualResetEvent(false);
    public Action<OcrJob> Then;
    public void Add(byte[] bgra, int w, int h) { Images.Add(bgra); W.Add(w); H.Add(h); }
    public void Done(string[] texts)
    {
        Texts = texts ?? new string[0];
        try { if (Then != null) Then(this); } catch (Exception e) { Console.WriteLine("OCR result: " + e.Message); }
        finally { Ready.Set(); }
    }
}

// the analysis of a learned take (python3 -m festival_od in WSL), one at a time on a background thread
public static class Analyses
{
    public static string Root = "", OutDir = "";     // the project folder (WSL starts there) and the songs folder
    public static Action<string, string> Done;       // (file, the JSON of the RESULT line or null)
    public static volatile string Running = ""; public static double StartedT; public static int Pending;
    static readonly BlockingCollection<string> queue = new BlockingCollection<string>();
    static Thread worker;

    public static void Add(string file)
    {
        Interlocked.Increment(ref Pending);
        lock (queue) { if (worker == null) { worker = new Thread(Work); worker.IsBackground = true; worker.Start(); } }
        queue.Add(file);
    }

    static void Work()
    {
        foreach (var file in queue.GetConsumingEnumerable())
        {
            string result = null;
            try { result = Run(file); } catch (Exception e) { Console.WriteLine("Analysis failed: " + e.Message); }
            Running = "";
            try { if (Done != null) Done(file, result); } catch (Exception e) { Console.WriteLine("Analysis result: " + e.Message); }
            Interlocked.Decrement(ref Pending);
        }
    }

    static string Run(string file)
    {
        Running = Path.GetFileName(file); StartedT = OdOverlay.Clock.Elapsed.TotalSeconds;
        Console.WriteLine(); Console.WriteLine("Analysing " + file + " ...");
        var psi = new ProcessStartInfo("wsl.exe", "-e python3 -u -m festival_od \"" + WslPath(file) + "\" --out-dir \"" + WslPath(OutDir) + "\"");
        psi.WorkingDirectory = Root; psi.UseShellExecute = false; psi.CreateNoWindow = true;
        psi.RedirectStandardOutput = true; psi.RedirectStandardError = true;
        psi.StandardOutputEncoding = Encoding.UTF8; psi.StandardErrorEncoding = Encoding.UTF8;
        string result = null;
        using (var p = Process.Start(psi))
        {
            p.ErrorDataReceived += (s, e) => { if (e.Data != null) Console.WriteLine(e.Data); };
            p.BeginErrorReadLine();
            string line;
            while ((line = p.StandardOutput.ReadLine()) != null)
            {
                if (line.StartsWith("RESULT ")) result = line.Substring(7);
                else if (!Regex.IsMatch(line, @"^\s*\d+/\d+ frames$") && !line.StartsWith("  lane ")) Console.WriteLine(line);
            }
            p.WaitForExit();
        }
        return result;
    }

    // a Windows path for the command in WSL: relative to Root (where WSL starts) when below it, else /mnt/<drive>/...
    static string WslPath(string p)
    {
        string full = Path.GetFullPath(p), root = Path.GetFullPath(Root).TrimEnd('\\') + "\\";
        if (full.StartsWith(root, StringComparison.OrdinalIgnoreCase)) return full.Substring(root.Length).Replace('\\', '/');
        return "/mnt/" + char.ToLowerInvariant(full[0]) + full.Substring(2).Replace('\\', '/');
    }

    public static void WaitAll() { while (Pending > 0) Thread.Sleep(200); }
}

public class OdOverlay : Form
{
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int vk);
    [DllImport("winmm.dll")] static extern uint timeBeginPeriod(uint ms);
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    static readonly Color[] LaneCol = { Color.FromArgb(60, 220, 80), Color.FromArgb(235, 50, 60),
        Color.FromArgb(240, 210, 40), Color.FromArgb(50, 160, 245), Color.FromArgb(250, 140, 30) };
    static readonly string[] LaneName = { "green", "red", "yellow", "blue", "orange" };

    SongPlan plan;
    double[] nt = new double[0]; int[] nl = new int[0], noteMask;   // noteMask: bit per lane of every note (chords have several)
    double[] aT = new double[0], aLo, aHi, aPrevT, aNextT = new double[0], aEnd, aSpb; int[] aPrevL, aNextL; bool[] aHold;
    int[] laneVk; int odVk; string odName; string logDir = "", planFile = "";
    const int ArmVk = 0x77, QuitVk = 0x79;   // F8, F10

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
    public static Recorder Cap; public static LiveOnsets Live; public static double TravelS = double.NaN;
    static bool ScreenSync { get { return Live != null && !double.IsNaN(TravelS); } }
    bool locked, screenSeen;    // the sync matched 8+ notes; a note was seen on the screen since F8
    volatile List<KeyValuePair<double, int>> cues = new List<KeyValuePair<double, int>>();   // song time, 0 = click / 1 = accent
    int cueIdx; System.Media.SoundPlayer clickP, accentP, warnP;

    // plan = one song (F8 arms it); null = the automatic mode: every song on the screen is recognised or learned
    public static void Start(SongPlan plan, int[] lanes, int od, string odName, int x, int y)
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
                    bmp.Save(DemoShot);
                }
                f.Close();
            };
            shot.Start();
        }
        if (ReplaySrc != null)
        {   // test (-Replay FILE): a picture of the window 1.5 s into every state (-DemoShot BASE), close at the file's end
            int was = -2; double since = 0; bool done = false;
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
                if (ReplaySrc.Ended) { rp.Stop(); f.Close(); }
            };
            rp.Start();
        }
        Application.Run(f);
        f.running = false;
    }

    // the song to advise on (or, withCues false, to follow while it is learned again): a fresh clock
    void SetPlan(SongPlan p, bool withCues)
    {
        lock (lk)
        {
            plan = p; nt = p.NoteT; nl = p.NoteL; noteMask = p.NoteMask; aT = p.T; aLo = p.Lo; aHi = p.Hi; aPrevT = p.PrevT; aPrevL = p.PrevL;
            aNextT = p.NextT; aNextL = p.NextL; aEnd = p.End; aSpb = p.Spb; aHold = p.Hold; logDir = p.Dir; planFile = Path.GetFileName(p.JsonFile);
            t0 = double.NaN; corr = 0; raw.Clear(); hist.Clear(); odPress.Clear(); log.Clear(); saved = false; cueIdx = 0; locked = false; screenSeen = false;
            var list = new List<KeyValuePair<double, int>>();
            for (int k = 0; withCues && k < aNextT.Length; k++)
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
            cues = list;
        }
    }

    OdOverlay()
    {
        FormBorderStyle = FormBorderStyle.None; TopMost = true; ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual; Size = new Size(600, 178);
        BackColor = Color.FromArgb(18, 18, 26); Opacity = 0.88; DoubleBuffered = true;
        var ui = new System.Windows.Forms.Timer(); ui.Interval = 15; ui.Tick += (s, e) => Invalidate(); ui.Start();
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
        if (Cap != null) Cap.Key(ts, vk, true);
        if (vk == QuitVk) { BeginInvoke(new Action(Close)); return; }
        lock (lk)
        {
            if (vk == ArmVk)
            {
                if (state != Fixed) { AutoF8(ts); return; }
                if (armed && !double.IsNaN(t0)) Save();
                armed = true; t0 = double.NaN; corr = 0; raw.Clear(); hist.Clear(); odPress.Clear(); log.Clear(); saved = false; cueIdx = 0; locked = false; screenSeen = false;
                return;
            }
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
        if (bestN >= 8) locked = true;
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
            if (armed) ScreenNote(ts, lane);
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
    public static bool DryRun, SyncOcr, Verbose;      // tests (-Replay): no take is kept or analysed; wait for each OCR; print every reading
    public static double TimeShift;                   // tests: printed times are capture-file times
    public static bool OcrOn;                         // the OCR worker runs (overlay.ps1)
    public static FcapReplay ReplaySrc;               // tests (-Replay without -ReplayFast): the window closes at the end of the file
    public static readonly BlockingCollection<OcrJob> OcrJobs = new BlockingCollection<OcrJob>();
    const int Fixed = -1, Waiting = 0, Listening = 1, Advice = 2, Learning = 3, After = 4;
    volatile int state = Fixed;
    readonly List<KeyValuePair<double, int>> early = new List<KeyValuePair<double, int>>();      // screen notes before the song is known
    readonly List<KeyValuePair<double, int>> earlyKeys = new List<KeyValuePair<double, int>>();  // key presses before that
    SongMatch match; bool byText, forceLearn, fixedLearn, afterLearn;
    double songT, endT, ocrT, screenT; int takeNotes, statsHits; string note = "", lastResult = "", hudRead = "";
    readonly HashSet<string> hudTexts = new HashSet<string>(); double roadT; int otherText;      // EndCheck: the artist and title read, the highway last seen

    static void Say(double t, string msg)
    {
        string at = Verbose ? (t - TimeShift).ToString("0.00", CultureInfo.InvariantCulture).PadLeft(7) : DateTime.Now.ToString("HH:mm:ss");
        Console.WriteLine("[" + at + "] " + msg);
    }

    void WireAuto()
    {
        state = Waiting;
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
            armed = false; plan = null; byText = false; note = fixedLearn ? "learning it again (F8)" : "";
            early.Clear(); earlyKeys.Clear(); match = new SongMatch(Songs);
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
        try { p = match.Notes(seen, out best, out second); } catch (Exception e) { Console.WriteLine("Note match: " + e.Message); return; }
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
            else if (Verbose) Say(t, "Notes: not sure yet (" + fit + ")");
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
        lock (lk)
        {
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
            if (Verbose) Say(job.T, "HUD: '" + job.Texts[0] + "' / '" + job.Texts[1] + "' / '" + job.Texts[2] + "'" + (p != null ? " -> " + p.Folder : ""));
            if (p != null) Choose(p, true, job.T, "from the HUD text");
        }
    }

    void OnResultsRead(OcrJob job)    // the STATS panel of the results screen is up: a few records of it, then the take is done
    {
        bool close = false;
        lock (lk)
        {
            if (Verbose) Say(job.T, "Results: '" + (job.Texts.Length > 0 ? Clip(job.Texts[0], 70) : "") + "'");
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
                Cap.TakeMode = DryRun ? "drop" : "learn"; afterLearn = true; state = After;
                lastResult = "";
            }
            else if (SaveLog && !DryRun) { Cap.TakeMode = "play"; afterLearn = false; state = After; }
            else { Cap.TakeMode = "drop"; Cap.CloseTake(); state = Waiting; }
            plan = null;
        }
        if (rep != "" && !rep.StartsWith("No song")) Console.WriteLine(rep);
    }

    void OnTakeClosed(string path, string mode)      // the take's writer thread; the file is closed
    {
        lock (lk) if (state == After) state = Waiting;
        if (mode == "learn") Analyses.Add(path);
        else if (mode == "play") Console.WriteLine("Screen strips: " + path);
        else try { File.Delete(path); } catch { }
    }

    void OnAnalysed(string file, string json)        // analysis thread
    {
        string text = "Analysis of " + Path.GetFileName(file) + " failed (see the console)";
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
        Songs = SongPlan.LoadAll(SongsDir, Variant);
        lock (lk) lastResult = text;
        Console.WriteLine(); Console.WriteLine(text + "   (" + Songs.Count + " songs known)");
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

    void AutoClosing()           // F10
    {
        lock (lk)
        {
            if (Cap == null || Cap.Watch == null || !Cap.Watch.InSong) return;
            // a song is still running: a part of a song is no chart
            bool play = state == Advice;
            if (play) { Save(); string rep = BuildReport(); if (!rep.StartsWith("No song")) Console.WriteLine(rep); }
            else if (Cap.Recording) Console.WriteLine("The take in progress is dropped (F10 before the song ended).");
            Cap.TakeMode = play && SaveLog && !DryRun ? "play" : "drop";
        }
    }

    // test (-Replay FILE -ReplayFast): the automatic mode fed by a capture file as fast as it reads, without a window
    public static void RunReplay(int[] lanes, int od, FcapReplay src)
    {
        var f = new OdOverlay(); f.laneVk = lanes; f.odVk = od; f.odName = "OD";
        if (ScreenSync) Live.OnNote = f.OnScreenNote;
        f.WireAuto(); Cap.Start();
        while (!src.Ended) Thread.Sleep(20);
        Thread.Sleep(300);
        f.AutoClosing();
        Cap.Stop();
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
        string busy = Analyses.Running != "" ? c("analysing the last song ", "analysing ") + Mmss(nowC - Analyses.StartedT) : "";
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
            Txt(g, c("no Overdrive until the song is known", "no Overdrive yet"), Small, Color.Gray, 14, 56);
            return true;
        }
        if (state == After)
        {
            Txt(g, "Song finished", Mid, Color.White, 12, 8);
            Txt(g, afterLearn ? c("open the results (STATS) now", "open STATS now") : Fit(g, lastResult, Small, false), Small,
                afterLearn ? Color.Gold : Color.Silver, 14, 36);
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
        Txt(g, "F10 = close", Small, Color.Gray, 14, Compact ? 76 : 154);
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
                Txt(g, "first note: " + LaneName[nl[0]] + (state == Fixed ? "   (F8 = restart, F10 = close)" : "   (F8 = learn it again, F10 = close)"), Mid, Color.Silver, 14, 56); return; }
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
                         return; }
            if (Compact) DrawCompact(g, now, k); else DrawLane(g, now, k);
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
            if (state == Advice && !plan.Complete) Txt(g, Fit(g, "incomplete, F8 = relearn", Small, false), Small, Color.Gold, 14, 72);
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
            sb.AppendFormat(CultureInfo.InvariantCulture, "# corr_ms={0:0.0} sync_{1}={2} plan={3}\n", corr * 1000, screenSeen ? "screen" : "presses", raw.Count, planFile);
            File.WriteAllText(savedPath, sb.ToString());
        }
    }

    static void Txt(Graphics g, string s, Font f, Color c, float x, float y)
    {
        using (var b = new SolidBrush(c)) g.DrawString(s, f, b, x, y);
    }
}
// -Learn: no plan, record the screen strips while a new song is played (F8 = new take, F10 = stop)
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
                    if (down && vks[i] == 0x77)      // the new take is made on the UI thread (PowerShell code)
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

// -CaptureTest: a window like the overlay (redrawn every 15 ms). (Hiding a window from the capture with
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

'@

$Project = Split-Path $PSScriptRoot            # the folder with songs\ and recordings\

# one compilation with app\ScreenCap.cs (screen capture): the using lines of both go first
$src = (Get-Content -Raw -Encoding UTF8 (Join-Path $PSScriptRoot "app\ScreenCap.cs")) + "`n" + $cs
$usings = [regex]::Matches($src, '(?m)^using [\w.]+;') | ForEach-Object { $_.Value } | Sort-Object -Unique
Add-Type -TypeDefinition (($usings -join "`n") + "`n" + ($src -replace '(?m)^using [\w.]+;[ \t]*\r?$', '')) `
    -ReferencedAssemblies System.Windows.Forms, System.Drawing, System.Core, System.Web.Extensions

# ---------------------------------------------------------------- screen capture (v0.6)
$cfgPath = Join-Path $PSScriptRoot "festival_od\video\video_config.json"
$vcfg = Get-Content -Raw -Encoding UTF8 $cfgPath | ConvertFrom-Json
$clock = [OdOverlay]::Clock          # the same clock as the overlay window (screen sync)
$laneVk = [int[]]@($Lanes.Split(",") | ForEach-Object { [int][System.Windows.Forms.Keys]$_.Trim() })
$odVk = [int][System.Windows.Forms.Keys]$OdKey

function New-Region($r) {
    $c = New-Object CapRegion
    $c.Id = $r.id; $c.Name = $r.name; $c.Y0 = $r.y0; $c.Y1 = $r.y1; $c.X0 = $r.x0; $c.X1 = $r.x1; $c.Step = $r.step
    $c.Fps = $(if ($r.fps) { $r.fps } else { 0 }); $c.MaxRecords = $(if ($r.max_records) { $r.max_records } else { 0 })
    $c.When = $(switch ($r.when) { "highway" { 1 } "after_song" { 2 } default { 0 } })
    $c
}

function New-Regions([string[]]$names) {
    @(foreach ($r in $vcfg.capture_regions) { if (-not $names -or $names -contains $r.name) { New-Region $r } })
}

# -> a Recorder (not started), or $null with the reason printed. $path = the .fcap it writes; "" = the automatic
# mode, one file per song. $mode goes into the file header: "learn" (only these captures set the note travel),
# "play", "test" or "auto" (each take says at its end what it was). $source = a replayed capture instead of the screen.
function New-Recorder([string]$path, [string[]]$names, [string]$mode, [bool]$allowGdi = $true, $source = $null) {
    $regs = [CapRegion[]](New-Regions $names)
    if ($source) { $s = $source }
    else {
        $size = [ScreenInfo]::Size()
        if ($size[0] -ne 1920 -or $size[1] -ne 1080) {
            Write-Host ("Screen capture off: the screen is {0}x{1}, the strips are set for 1920x1080." -f $size[0], $size[1]); return $null
        }
        $base = [Diagnostics.Stopwatch]::GetTimestamp() - $clock.ElapsedTicks
        try { $s = New-Object DxgiSource($base, 1920, 1080) }
        catch {
            $why = $_.Exception.InnerException.Message
            if (-not $allowGdi) { Write-Host ("DXGI capture failed ({0})." -f $why); return $null }
            Write-Host ("DXGI capture failed ({0}); using GDI (slow, may miss notes)." -f $why)
            $s = New-Object GdiSource($clock, 1920, 1080, $regs, 60.0)
        }
    }
    $extra = '"mode": "{2}", "lane_vk": [{0}], "od_vk": {1}, ' -f ($laneVk -join ", "), $odVk, $mode
    $rec = New-Object Recorder($s, $regs, $path, $clock, 1920, 1080, $extra)
    $rec.RingRegion = $regs | Where-Object { $_.Name -eq "rings" } | Select-Object -First 1
    $rec.RingX = [int[]]$vcfg.ring_x; $rec.RingHue = [int[]]$vcfg.ring_hue
    $rec.RingHalf = $vcfg.ring_half_width; $rec.MinRings = $vcfg.min_rings
    $rec
}

# the notes crossing the scan row, found live (the screen sync and the song recognition)
function Add-LiveOnsets($rec) {
    $scan = $vcfg.capture_regions | Where-Object { $_.name -eq "scan" } | Select-Object -First 1
    $laneX = [int[][]]@($vcfg.lanes | ForEach-Object { , [int[]]@(([int]$_[0] - $scan.x0), ([int]$_[1] - $scan.x0)) })
    $live = New-Object LiveOnsets($laneX, [double]$vcfg.hi_threshold, [double]$vcfg.lo_threshold, [double]$vcfg.fall_fraction, [double]$vcfg.signal_mix)
    $rec.Live = $live; $rec.LiveRegion = $scan.id
    [OdOverlay]::Cap = $rec; [OdOverlay]::Live = $live
}

# scan row -> hit line (s): measured from a -Learn take's key presses (songs\settings.json), else the config's guess
function Get-Travel {
    $travel = $vcfg.travel_s
    $settings = Join-Path $Project "songs\settings.json"
    if (Test-Path $settings) { $st = Get-Content -Raw $settings | ConvertFrom-Json; if ($st.travel_s) { $travel = $st.travel_s } }
    $travel
}

function New-CapturePath([string]$prefix) {
    $dir = Join-Path $Project "recordings"
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory $dir | Out-Null }
    Join-Path $dir ("{0}_{1}.fcap" -f $prefix, (Get-Date -Format "yyyyMMdd_HHmmss"))
}

# a capture file -> the same analysis as a video (WSL); the new song folder is printed
function Invoke-Analysis([string]$file) {
    Write-Host ""
    Write-Host "Analysing $file ..."
    $wslFile = (wsl -e wslpath -u ($file -replace '\\', '/')) | Select-Object -First 1
    Push-Location $PSScriptRoot
    try { wsl -e python3 -u -m festival_od $wslFile | Where-Object { $_ -notmatch '^RESULT ' } } finally { Pop-Location }
}

# The Windows OCR (Windows.Media.Ocr, as festival_od\video\ocr.ps1) in its own runspace and thread, so reading the HUD
# never holds up the window or the capture: it takes OcrJob objects from the queue and answers with job.Done(texts).
# -> $true when the OCR works
function Start-OcrWorker {
    $state = [hashtable]::Synchronized(@{ ready = $false; ok = $false; error = "" })
    $script = @'
param($jobs, $state)
$engine = $null
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
    $null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics, ContentType = WindowsRuntime]
    $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
            $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
    $toResult = $asTask.MakeGenericMethod([Windows.Media.Ocr.OcrResult])
    $fmt = [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if (-not $engine) { $state.error = "no OCR language is installed in Windows" }
} catch { $state.error = $_.Exception.Message }
$state.ok = [bool]$engine; $state.ready = $true
foreach ($job in $jobs.GetConsumingEnumerable()) {
    $texts = New-Object string[] $job.Images.Count
    for ($i = 0; $i -lt $job.Images.Count; $i++) {
        $texts[$i] = ""
        if (-not $engine) { continue }
        try {
            $buf = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer([byte[]]$job.Images[$i])
            $bmp = [Windows.Graphics.Imaging.SoftwareBitmap]::CreateCopyFromBuffer($buf, $fmt, $job.W[$i], $job.H[$i])
            $t = $toResult.Invoke($null, @($engine.RecognizeAsync($bmp)))
            $t.Wait(-1) | Out-Null
            $texts[$i] = (($t.Result.Lines | ForEach-Object { $_.Text }) -join " ")
            $bmp.Dispose()
        } catch { $state.error = $_.Exception.Message }
    }
    $job.Done($texts)
}
'@
    $ps = [PowerShell]::Create()
    $null = $ps.AddScript($script).AddArgument([OdOverlay]::OcrJobs).AddArgument($state)
    $null = $ps.BeginInvoke()
    for ($i = 0; $i -lt 100 -and -not $state.ready; $i++) { Start-Sleep -Milliseconds 100 }
    if (-not $state.ok) { Write-Host ("Windows OCR is not available ({0}): songs are recognised from their notes only." -f $state.error) }
    [bool]$state.ok
}

function Set-OverlayOptions {
    [OdOverlay]::DemoAt = $DemoAt; [OdOverlay]::DemoShot = $DemoShot; [OdOverlay]::SaveLog = [bool]$Log
    [OdOverlay]::Compact = [bool]$Compact; [OdOverlay]::Sound = -not $NoSound
    [OdOverlay]::LeadS = $AudioLeadMs / 1000.0; [OdOverlay]::Volume = $Volume
    [OdOverlay]::CountEvery = $CountEvery; [OdOverlay]::CountClicks = $CountClicks; [OdOverlay]::WarnS = $WarnS
}

[ScreenInfo]::DpiAware()
if ($CaptureTest) {
    $path = New-CapturePath "captest"
    $rec = New-Recorder $path @() "test"
    if (-not $rec) { exit 1 }
    Write-Host ("Capturing for {0} s - switch to the game and play (Windowed Fullscreen) ..." -f $Seconds)
    Write-Host "  (the first half without a window, then with an overlay-like window)"
    Write-Host ("  GPU priority: {0}" -f $rec.GpuPriority)
    $rec.Start()
    $phases = @()
    foreach ($ph in @(@("no window", $false), @("overlay window", $true))) {
        $close = if ($ph[1]) { [CapTestForm]::Open() } else { $null }
        $f0 = $rec.Frames; $s0 = $rec.Skipped; $w0 = $clock.Elapsed.TotalSeconds
        Start-Sleep -Milliseconds ([int]($Seconds * 1000 / 2))
        $phases += , @($ph[0], ($rec.Frames - $f0), ($rec.Skipped - $s0), ($clock.Elapsed.TotalSeconds - $w0))
        if ($close) { $close.Invoke() }
    }
    $rec.Stop()
    Write-Host $rec.Stats()
    foreach ($p in $phases) { Write-Host ("  {0,-28} {1,5:N1} fps, {2} skipped" -f $p[0], ($p[1] / $p[3]), $p[2]) }
    Write-Host ("Highway seen: {0}   file: {1} ({2:N1} MB)" -f $(if ($rec.Seen) { "yes" } else { "NO (is the game on screen at 1920x1080?)" }), $path, ((Get-Item $path).Length / 1MB))
    $wslFile = (wsl -e wslpath -u ($path -replace '\\', '/')) | Select-Object -First 1
    Push-Location $PSScriptRoot
    try { wsl -e python3 -m festival_od.video.source $wslFile } finally { Pop-Location }
    exit 0
}
if ($Learn) {
    [LearnForm]::Keys = [int[]]($laneVk + $odVk)
    [LearnForm]::NewTake = [Func[Recorder]]{
        $r = New-Recorder (New-CapturePath "live") @() "learn"
        if ($r) { $r.Start() }
        $r
    }.GetNewClosure()
    Write-Host "Learn: start the song in the game, press F8 in the lobby or during the countdown, play, then F10."
    [System.Windows.Forms.Application]::EnableVisualStyles()
    [System.Windows.Forms.Application]::Run((New-Object LearnForm($clock, $X, $Y)))
    $files = @([LearnForm]::Files | Where-Object { Test-Path $_ })
    if (-not $files) { Write-Host "Nothing was recorded (F8 starts a take)."; exit 0 }
    if ($files.Count -gt 1) { Write-Host ("{0} takes recorded; analysing the last one (the others stay in recordings\)." -f $files.Count) }
    Invoke-Analysis $files[-1]
    exit 0
}

$chosen = @($Best, $Safe, $Robust) | Where-Object { $_ }
if (@($chosen).Count -gt 1) { Write-Host "Use only one of -Best, -Safe and -Robust."; exit 1 }
# robust is the default; a file named with -Json is used as it is
$variant = if ($Safe) { "safe" } elseif ($Best -or ($Json -and -not $Robust)) { "" } else { "robust" }
if ($ReplayLog -and -not $chosen -and -not $Json) {      # the plan the log was played with
    $m = Select-String -Path $ReplayLog -Pattern 'plan=overlay(?:_(\w+))?\.json' | Select-Object -First 1
    $variant = if ($m) { $m.Matches[0].Groups[1].Value } else { "" }
    if (-not $m) { Write-Host "The log does not say which plan was played - assuming the best one (-Robust / -Safe = those)." }
}
$songsDir = if ($SongsDir) { (Resolve-Path $SongsDir).Path } else { Join-Path $Project "songs" }

# ---------------------------------------------------------------- automatic mode (v0.7): no song named
# The overlay runs all the time: a song it knows gets advice, any other song is learned (recorded, then analysed in
# the background). It needs the screen capture; without it the newest song is used as before.
if (-not $Song -and -not $Json -and -not $ReplayLog -and $DemoAt -lt 0 -and -not $NoCapture) {
    $travel = Get-Travel
    $replaySrc = $null
    if ($Replay) {         # test: a capture file plays the screen
        $replaySrc = New-Object FcapReplay((Resolve-Path $Replay).Path)
        $replaySrc.RealTime = -not $ReplayFast; $replaySrc.FromS = $ReplayFrom
        $fileRegs = [CapRegion[]]@(($replaySrc.HeaderJson | ConvertFrom-Json).regions | ForEach-Object { New-Region $_ })
        $replaySrc.Init($fileRegs, $clock)
        [OdOverlay]::DryRun = -not $ReplayKeep; [OdOverlay]::Verbose = $true; [OdOverlay]::SyncOcr = [bool]$ReplayFast
        [OdOverlay]::TimeShift = $replaySrc.Shift
        if (-not $ReplayFast) { [OdOverlay]::ReplaySrc = $replaySrc }
    }
    $rec = if ($travel) { New-Recorder "" @() "auto" $false $replaySrc } else { $null }
    if (-not $rec) { Write-Host "The automatic mode needs the screen capture - starting the newest song instead." }
    else {
        Add-LiveOnsets $rec
        [OdOverlay]::TravelS = [double]$travel
        Set-OverlayOptions
        $dataDir = if ($TakesDir) { (Resolve-Path $TakesDir).Path } else { Join-Path $Project "recordings" }
        if (-not (Test-Path $dataDir)) { New-Item -ItemType Directory $dataDir | Out-Null }
        [OdOverlay]::SongsDir = $songsDir; [OdOverlay]::DataDir = $dataDir; [OdOverlay]::Variant = $variant
        [Analyses]::Root = $PSScriptRoot; [Analyses]::OutDir = $songsDir
        [OdOverlay]::Songs = [SongPlan]::LoadAll($songsDir, $variant)
        [OdOverlay]::OcrOn = if ($NoOcr) { $false } else { Start-OcrWorker }
        $bad = @([OdOverlay]::Songs | Where-Object { -not $_.Complete })
        Write-Host ("Automatic mode: {0} songs known{1}. Play - a known song gets advice, a new one is learned." -f [OdOverlay]::Songs.Count,
            $(if ($bad) { " ({0} with an incomplete plan, advice from it anyway: {1})" -f $bad.Count, (($bad | ForEach-Object { $_.Folder }) -join ", ") } else { "" }))
        $other = @([OdOverlay]::Songs | Where-Object { $_.Variant -ne $variant } | ForEach-Object { $_.Folder })
        if ($other) { Write-Host ("  No {0} plan, the best one is used: {1}" -f $variant, ($other -join ", ")) }
        Write-Host ("  New song: play it without Overdrive, complete every phrase, then open the results (STATS).")
        Write-Host ("  F8 = learn the song again, F10 = close. Plan: {0}. Screen: {1}, GPU priority {2}, note travel {3:N0} ms." -f
            $(if ($variant) { $variant } else { "best" }), $rec.Method, $rec.GpuPriority, ($travel * 1000))
        if (-not $Log) { Write-Host "  (-Log also keeps the key log and the screen strips of songs played with advice)" }
        try {
            if ($Replay -and $ReplayFast) { [OdOverlay]::RunReplay($laneVk, $odVk, $replaySrc) }
            else { [OdOverlay]::Start($null, $laneVk, $odVk, $OdKey, $X, $Y) }
        } finally {
            $rec.Stop()
            [OdOverlay]::OcrJobs.CompleteAdding()
            if ([Analyses]::Pending -gt 0) { Write-Host "Waiting for the analysis of the last song ..." }
            [Analyses]::WaitAll()
        }
        exit 0
    }
}

if (-not $Json) {
    if ($Song) {
        $Json = Join-Path (Join-Path $songsDir $Song) "overlay.json"
    } else {
        $newest = Get-ChildItem -Path $songsDir -Filter overlay.json -Recurse -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($newest) { $Json = $newest.FullName }
    }
}
if (-not $Json -or -not (Test-Path $Json)) {
    $have = @(Get-ChildItem -Path $songsDir -Directory -ErrorAction SilentlyContinue |
        Where-Object { Test-Path (Join-Path $_.FullName "overlay.json") } | ForEach-Object { $_.Name })
    Write-Host ("Song not found: '{0}'. Available: {1}" -f $(if ($Song) { $Song } else { $Json }), ($(if ($have) { $have -join ", " } else { "none - run python3 -m festival_od VIDEO first" })))
    exit 1
}
if ($variant) {         # the other plan next to the given or found overlay.json
    $other = Join-Path (Split-Path -Parent (Resolve-Path $Json)) "overlay_$variant.json"
    if (Test-Path $other) { $Json = $other }
    elseif (-not $chosen) { Write-Host "No $variant plan for this song yet - using the best one."; $variant = "" }
    else { Write-Host "No $variant plan for this song yet (overlay_$variant.json) - run python3 -m festival_od VIDEO again."; exit 1 }
}
$plan = [SongPlan]::Load((Resolve-Path $Json).Path)
if ($plan.Title) { Write-Host ("Song: {0}   [{1}]" -f $plan.Label, $plan.Folder) }
else { Write-Host ("Song: {0}" -f $plan.Folder) }
if (-not $plan.Complete) { Write-Host ("NOTE: this plan is incomplete ({0}) - its advice still works; learn the song again for a better one." -f $(if ($plan.Problem) { $plan.Problem } else { "see plan.txt" })) }
Set-OverlayOptions
Write-Host ("Notes: {0}, activations: {1}, OD key: {2}, lanes: {3}. F8 = get ready, F10 = close." -f $plan.NoteT.Length, $plan.T.Length, $OdKey, $Lanes)
# scores of all plans of this song (perfect run), the one in use marked
$songDir = $plan.Dir
$inv = [Globalization.CultureInfo]::InvariantCulture
Write-Host "Plans (score with a perfect run):"
foreach ($p in @(@("robust", "robust", "default"), @("", "best", "-Best"), @("safe", "safe", "-Safe"))) {
    $f = Join-Path $songDir $(if ($p[0]) { "overlay_$($p[0]).json" } else { "overlay.json" })
    if (-not (Test-Path $f)) { continue }
    $sc = (Get-Content -Raw -Encoding UTF8 $f | ConvertFrom-Json).score_optimal
    $mark = if ((Resolve-Path $f).Path -eq $plan.JsonFile) { "   <- this run" } else { "" }
    Write-Host ("  {0,-7} {1,-8} {2,8}{3}" -f $p[1], $p[2], ([double]$sc).ToString("N0", $inv), $mark)
}

if ($ReplayLog) {
    $rows = @(Get-Content $ReplayLog | Where-Object { $_ -match '^[0-9.-]+,' } | ForEach-Object { , ($_ -split ',') })
    $rep = [OdOverlay]::ReplayReport($plan, [string[]]@($rows | ForEach-Object { $_[0] }), [string[]]@($rows | ForEach-Object { $_[1] }))
} else {
    # screen sync: the scan row (+ the rings: notes count only while the highway is on screen). With -Log every strip
    # is kept in recordings\live_*.fcap; otherwise the strips go to a temporary file that is deleted.
    $rec = $null
    $travel = Get-Travel
    if (-not $NoCapture -and $DemoAt -lt 0 -and $travel) {
        $capFile = if ($Log) { New-CapturePath "live" } else { Join-Path $env:TEMP ("fod_sync_{0}.fcap" -f $PID) }
        $rec = New-Recorder $capFile $(if ($Log) { @() } else { @("scan", "rings") }) "play" $false   # GDI: too slow to time notes
    }
    if ($rec) {
        Add-LiveOnsets $rec
        [OdOverlay]::TravelS = [double]$travel
        $rec.Start()
        Write-Host ("Sync from the screen ({0}, GPU priority {1}), note travel to the hit line {2:N0} ms." -f $rec.Method, $rec.GpuPriority, ($travel * 1000))
    } elseif (-not $NoCapture -and $DemoAt -lt 0) { Write-Host "Sync from key presses." }
    try {
        [OdOverlay]::Start($plan, $laneVk, $odVk, $OdKey, $X, $Y)
    } finally {
        if ($rec) {
            $rec.Stop()
            if ($Log) { Write-Host ("Screen strips: {0}  ({1})" -f $capFile, $rec.Stats()) } else { Remove-Item $capFile -ErrorAction SilentlyContinue }
        }
    }
    $rep = [OdOverlay]::Report
}
if ($rep) {
    Write-Host ""
    Write-Host $rep
}
