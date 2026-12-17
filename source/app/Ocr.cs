using System;
using System.Collections.Generic;
using System.Threading;
using Windows.Graphics.Imaging;
using Windows.Media.Ocr;
using Windows.Security.Cryptography;

// images for the Windows OCR, read by the worker thread below; Then runs on that thread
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
        try { if (Then != null) Then(this); } catch (Exception e) { Log.Line("OCR result: " + e.Message); }
        finally { Ready.Set(); }
    }
}

// The Windows OCR (Windows.Media.Ocr, as festival_od\video\ocr.ps1) on its own thread, so reading the HUD never holds up
// the window or the capture: it takes the jobs from OdOverlay.OcrJobs and answers with job.Done(texts).
// Only WinRT types, no System.Runtime.WindowsRuntime.dll (AsTask, AsBuffer): that library names the types by one "Windows"
// metadata file, which only the Windows SDK has, so csc cannot match it with the files in System32\WinMetadata.
public static class Ocr
{
    static Thread worker; static bool ok; static string error = "";
    static readonly ManualResetEvent ready = new ManualResetEvent(false);

    // starts the worker (once, it serves every later start too) -> true when the OCR works
    public static bool Start()
    {
        if (worker == null) { worker = new Thread(Work); worker.IsBackground = true; worker.Start(); }
        ready.WaitOne(10000);
        if (!ok) Log.Line("Windows OCR is not available (" + error + "): songs are recognised from their notes only.");
        return ok;
    }

    static void Work()
    {
        object engine = null;
        try { engine = Engine(); if (engine == null) error = "no OCR language is installed in Windows"; }
        catch (Exception e) { error = e.Message; }
        ok = engine != null; ready.Set();
        foreach (var job in OdOverlay.OcrJobs.GetConsumingEnumerable())
        {
            var texts = new string[job.Images.Count];
            for (int i = 0; i < texts.Length; i++)
            {
                texts[i] = "";
                if (ok) try { texts[i] = Read(engine, job.Images[i], job.W[i], job.H[i]); } catch (Exception e) { error = e.Message; }
            }
            job.Done(texts);
        }
    }

    // the WinRT types stay inside these two methods: on a Windows without them only the calls above fail
    static object Engine() { return OcrEngine.TryCreateFromUserProfileLanguages(); }

    static string Read(object engine, byte[] bgra, int w, int h)
    {
        using (var bmp = SoftwareBitmap.CreateCopyFromBuffer(CryptographicBuffer.CreateFromByteArray(bgra), BitmapPixelFormat.Bgra8, w, h))
        using (var done = new ManualResetEvent(false))
        {
            var op = ((OcrEngine)engine).RecognizeAsync(bmp);
            op.Completed = (o, s) => done.Set();
            done.WaitOne();
            var lines = new List<string>();
            foreach (var l in op.GetResults().Lines) lines.Add(l.Text);
            return string.Join(" ", lines);
        }
    }
}
