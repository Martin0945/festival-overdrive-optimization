using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

// the program that analyses a recording: the packed analyze\festival_od.exe, a Windows Python with OpenCV and numpy, or WSL
public class Analyser
{
    public string Name, Exe, Before = "", Dir; public bool Wsl, Packed;     // Before = arguments before "-m festival_od"

    static Analyser found;
    // the first one that works (looked for once; the log says which one)
    public static Analyser Find()
    {
        if (found != null) return found;
        string packed = Path.Combine(AppPaths.ExeDir, @"analyze\festival_od.exe"), repo = AppPaths.Source;
        if (File.Exists(packed)) found = new Analyser { Name = packed, Exe = packed, Dir = AppPaths.Root, Packed = true };
        else if (repo != null)
        {
            foreach (var py in new[] { new[] { "python", "" }, new[] { "py", "-3 " } })
                if (Works(py[0], py[1] + "-c \"import cv2, numpy\""))
                {
                    found = new Analyser { Name = "Windows Python (" + py[0] + " " + py[1] + "-m festival_od)", Exe = py[0], Before = py[1], Dir = repo };
                    break;
                }
            if (found == null && Works("wsl.exe", "-e python3 -c \"import cv2, numpy\""))
                found = new Analyser { Name = "WSL (wsl python3 -m festival_od)", Exe = "wsl.exe", Before = "-e python3 ", Dir = repo, Wsl = true };
        }
        if (found == null) throw new Exception(@"no analyser found (analyze\festival_od.exe is missing next to the program)");
        Log.Line("Analyser: " + found.Name);
        return found;
    }

    static bool Works(string exe, string args)
    {
        try
        {
            using (var p = Process.Start(Hidden(exe, args, AppPaths.ExeDir)))
            {
                p.StandardInput.Close();
                p.BeginOutputReadLine(); p.BeginErrorReadLine();      // read and dropped: a full pipe would block it
                if (p.WaitForExit(60000)) return p.ExitCode == 0;
                try { p.Kill(); } catch { }
            }
        }
        catch (System.ComponentModel.Win32Exception) { }      // no such program
        return false;
    }

    static ProcessStartInfo Hidden(string exe, string args, string dir)      // no window, UTF-8 output
    {
        var psi = new ProcessStartInfo(exe, args) { WorkingDirectory = dir, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8 };
        psi.EnvironmentVariables["PYTHONUTF8"] = "1"; psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
        return psi;
    }

    // runs a module (the packed analyser has only "festival_od") and gives its output lines to `line`
    public int Run(string module, IEnumerable<string> args, Action<string> line)
    {
        var sb = new StringBuilder(Packed ? "" : Before + "-u -m " + module);
        foreach (var a in args) sb.Append(" \"" + (Wsl && Path.IsPathRooted(a) ? WslPath(a) : a).TrimEnd('\\') + "\"");
        using (var p = Process.Start(Hidden(Exe, sb.ToString().TrimStart(), Dir)))
        {
            p.StandardInput.Close();
            p.ErrorDataReceived += (s, e) => { if (e.Data != null) Log.Line(e.Data); };
            p.BeginErrorReadLine();
            string l;
            while ((l = p.StandardOutput.ReadLine()) != null) line(l);
            p.WaitForExit();
            return p.ExitCode;
        }
    }

    // a Windows path for the command in WSL: relative to Dir (where WSL starts) when below it, else /mnt/<drive>/...
    string WslPath(string p)
    {
        string full = Path.GetFullPath(p), root = Path.GetFullPath(Dir).TrimEnd('\\') + "\\";
        if (full.StartsWith(root, StringComparison.OrdinalIgnoreCase)) return full.Substring(root.Length).Replace('\\', '/');
        return "/mnt/" + char.ToLowerInvariant(full[0]) + full.Substring(2).Replace('\\', '/');
    }
}

// the analysis of recordings, one at a time on a background thread
public static class Analyses
{
    public static string OutDir = "";                // the songs folder
    public static Action<string, string> Done;       // (file, the JSON of the RESULT line or null): the overlay
    public static event Action<string, string> Finished;      // the same for others; after Done, on the analysis thread
    public static volatile string Running = ""; public static double StartedT; public static int Pending;
    public static volatile int Percent;              // how far the running analysis is (reading the frames is ~80 % of its time)
    class Job { public string File; public string[] More; }
    static readonly BlockingCollection<Job> queue = new BlockingCollection<Job>();
    static Thread worker;

    // more = further arguments of the analysis, for example "--merge", FILE (full paths)
    public static void Add(string file, params string[] more)
    {
        Interlocked.Increment(ref Pending);
        lock (queue) { if (worker == null) { worker = new Thread(Work); worker.IsBackground = true; worker.Start(); } }
        queue.Add(new Job { File = file, More = more });
    }

    static void Work()
    {
        foreach (var job in queue.GetConsumingEnumerable())
        {
            string result = null;
            try { result = Run(job.File, job.More); } catch (Exception e) { Log.Line("Analysis failed: " + e.Message); }
            Running = "";
            try { if (Done != null) Done(job.File, result); } catch (Exception e) { Log.Line("Analysis result: " + e.Message); }
            try { var f = Finished; if (f != null) f(job.File, result); } catch (Exception e) { Log.Line("Analysis result: " + e.Message); }
            Interlocked.Decrement(ref Pending);
        }
    }

    // one analysis on the caller's thread -> the JSON of the RESULT line or null
    public static string Run(string file, params string[] more)
    {
        Percent = 0; Running = Path.GetFileName(file); StartedT = OdOverlay.Clock.Elapsed.TotalSeconds;
        Log.Line(); Log.Line("Analysing " + file + " ...");
        var args = new List<string> { Path.GetFullPath(file) };
        args.AddRange(more); args.Add("--out-dir"); args.Add(Path.GetFullPath(OutDir));
        string result = null;
        Analyser.Find().Run("festival_od", args, line =>
        {
            var m = Regex.Match(line, @"^\s*(\d+)/(\d+) frames$");
            if (line.StartsWith("RESULT ")) result = line.Substring(7);
            else if (m.Success) Percent = Math.Max(Percent, 3 + 79 * int.Parse(m.Groups[1].Value) / Math.Max(1, int.Parse(m.Groups[2].Value)));
            else
            {   // shares of the time (Cheap Thrills, 121 s with Python): start 2 %, frames 80 %, beats 1 %, HUD text 9 %, notes and plans 6 %
                int at = Regex.IsMatch(line, @"^\d+ frames, ") ? 82 : line.StartsWith("Beat grid") ? 83 : line.StartsWith("Song: ") ? 92
                    : line.StartsWith("Base score") ? 99 : 0;
                Percent = Math.Max(Percent, at);
                if (!line.StartsWith("  lane ")) Log.Line(line);
            }
        });
        return result;
    }

    public static void WaitAll() { while (Pending > 0) Thread.Sleep(200); }
}
