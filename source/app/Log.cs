using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

// Every line the program says goes through here: to the console (when there is one), to the file of the log mode and to
// whoever listens (Written).
public static class Log
{
    public static event Action<string> Written;      // one line; comes on any thread: a window must use BeginInvoke, never Invoke
    static readonly object lk = new object();
    static TextWriter console; static StreamWriter file;

    public static void Line() { Line(""); }
    public static void Line(string text)
    {
        var lines = (text ?? "").Replace("\r\n", "\n").Split('\n');
        lock (lk)
        {
            foreach (var l in lines)
            {
                if (console != null) try { console.WriteLine(l); } catch (IOException) { console = null; }    // the reader is gone
                if (file != null && l != "") try { file.WriteLine(DateTime.Now.ToString("HH:mm:ss.fff  ") + l); } catch (IOException) { file = null; }    // disk full
            }
        }
        var w = Written;
        if (w != null) foreach (var l in lines) w(l);
    }

    // the log mode: every line into a new file in this folder too; null = off
    public static void ToFile(string folder)
    {
        lock (lk)
        {
            if ((folder != null) == (file != null)) return;
            if (folder == null) { file.Dispose(); file = null; return; }
            Directory.CreateDirectory(folder);
            file = new StreamWriter(Path.Combine(folder, "log_" + DateTime.Now.ToString("yyyyMMdd_HHmmss") + ".txt"), false, new UTF8Encoding(true)) { AutoFlush = true };
        }
    }

    // ---------------------------------------------------------------- console
    // The program is a window program: Windows gives it no console. Output that is redirected (a file, a pipe) is written
    // there as UTF-8; otherwise the terminal it was started from is used, and with no terminal (a double click) nothing.
    [DllImport("kernel32.dll")] static extern bool AttachConsole(int pid);
    [DllImport("kernel32.dll")] static extern IntPtr GetStdHandle(int which);
    [DllImport("kernel32.dll")] static extern int GetFileType(IntPtr h);
    [DllImport("kernel32.dll")] static extern bool GetConsoleMode(IntPtr h, out int mode);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateFileW(string name, uint access, uint share,
        IntPtr sec, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern bool WriteConsoleW(IntPtr h, string s, int n, out int written, IntPtr r);

    public static void OpenConsole()
    {
        const int StdOut = -11, Disk = 1, Char = 2, Pipe = 3; int mode;
        int type = GetFileType(GetStdHandle(StdOut));
        if (type == Disk || type == Pipe)
        {
            console = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true };
            return;
        }
        if (!AttachConsole(-1)) return;              // the parent's console
        IntPtr h = GetStdHandle(StdOut);
        if (GetFileType(h) == Char && !GetConsoleMode(h, out mode)) return;              // > NUL
        h = CreateFileW("CONOUT$", 0xC0000000, 3, IntPtr.Zero, 3, 0, IntPtr.Zero);
        if (GetConsoleMode(h, out mode)) console = new ConsoleOut(h);
    }

    // writes Unicode whatever code page the terminal has
    class ConsoleOut : TextWriter
    {
        readonly IntPtr h;
        public ConsoleOut(IntPtr handle) { h = handle; }
        public override Encoding Encoding { get { return Encoding.Unicode; } }
        public override void Write(char c) { Write(c.ToString()); }
        public override void Write(string s) { int n; WriteConsoleW(h, s, s.Length, out n, IntPtr.Zero); }
        public override void WriteLine(string s) { Write(s + "\r\n"); }
    }
}
