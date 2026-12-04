// Live screen capture for the overlay (v0.6): a few strips of the screen -> .fcap (format: festival_od/video/source.py).
// DXGI Desktop Duplication (every new desktop frame with its present time); GDI BitBlt as a fallback.
// Compiled by overlay.ps1 with Add-Type (C# 5, .NET Framework 4.5: nothing to install).
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

public static class ScreenInfo
{
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int i);
    public static void DpiAware() { SetProcessDPIAware(); }        // real pixels
    public static int[] Size() { return new[] { GetSystemMetrics(0), GetSystemMetrics(1) }; }
}

public class CapRegion
{
    public int Id, Y0, Y1, X0, X1, Step = 1;
    public string Name = "";
    public double Fps;            // 0 = every frame
    public int When;              // 0 = always, 1 = while the highway is on screen, 2 = after the song (highway seen,
                                  // then gone for NoHighwayS)
    public int MaxRecords;        // 0 = no limit
    public int Count;
    public double Last = -1e9;
    public int Rows { get { return (Y1 - Y0 + Step - 1) / Step; } }
    public int Bytes { get { return Rows * (X1 - X0) * 3; } }
}

public interface IScreenSource : IDisposable
{
    string Method { get; }
    string Diag { get; }                 // timing details for the capture report
    // waits for the next screen frame; t = its time on the caller's clock (s); false = no new frame yet
    bool Next(int timeoutMs, out double t, out int skipped);
    // copies a region (BGR, rows y0, y0+step, ...) from the current frame
    void Read(CapRegion r, byte[] dst);
    void Done();
}

// ------------------------------------------------------------------------------------------------ DXGI
public class DxgiSource : IScreenSource
{
    [DllImport("d3d11.dll")]
    static extern int D3D11CreateDevice(IntPtr adapter, int driverType, IntPtr software, uint flags, IntPtr levels,
        uint nLevels, uint sdk, out IntPtr device, out int level, out IntPtr context);

    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int QIFn(IntPtr self, ref Guid iid, out IntPtr obj);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate uint ReleaseFn(IntPtr self);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int GetObjFn(IntPtr self, out IntPtr obj);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int EnumFn(IntPtr self, uint i, out IntPtr obj);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int DupFn(IntPtr self, IntPtr device, out IntPtr dup);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int AcquireFn(IntPtr self, uint ms, byte[] info, out IntPtr res);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int ReleaseFrameFn(IntPtr self);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int CreateTexFn(IntPtr self, uint[] desc, IntPtr init, out IntPtr tex);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void CopyResFn(IntPtr self, IntPtr dst, IntPtr src);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int MapFn(IntPtr self, IntPtr res, uint sub, int type, uint flags, out Mapped m);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate void UnmapFn(IntPtr self, IntPtr res, uint sub);

    [StructLayout(LayoutKind.Sequential)] public struct Mapped { public IntPtr Data; public uint RowPitch, DepthPitch; }

    static readonly Guid IID_IDXGIDevice = new Guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c");
    static readonly Guid IID_IDXGIOutput1 = new Guid("00cddea8-939b-4b83-a340-a685226666cc");
    static readonly Guid IID_ID3D11Texture2D = new Guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c");
    const int WAIT_TIMEOUT = unchecked((int)0x887A0027), ACCESS_LOST = unchecked((int)0x887A0026);

    static T Fn<T>(IntPtr obj, int slot) where T : class
    {
        IntPtr p = Marshal.ReadIntPtr(Marshal.ReadIntPtr(obj), slot * IntPtr.Size);
        return Marshal.GetDelegateForFunctionPointer(p, typeof(T)) as T;
    }
    static void Rel(ref IntPtr p) { if (p != IntPtr.Zero) { Fn<ReleaseFn>(p, 2)(p); p = IntPtr.Zero; } }
    static IntPtr QI(IntPtr p, Guid iid)
    {
        IntPtr o; int hr = Fn<QIFn>(p, 0)(p, ref iid, out o);
        if (hr < 0) throw new Exception("QueryInterface failed 0x" + hr.ToString("X8"));
        return o;
    }

    // Every new desktop frame: copy only the captured strips (CopySubresourceRegion) into one texture of a ring of
    // staging textures; the desktop frame is released just before the next AcquireNextFrame (Microsoft's advice). A
    // copied frame is read once the GPU has done the copy (Map with DO_NOT_WAIT), so the capture thread never waits
    // behind the game's rendering. (Map right after the copy: 47 fps in game; releasing the frame at once: 24 fps.)
    const int Ring = 8;
    IntPtr dev, ctx, output, dup;
    readonly IntPtr[] stg = new IntPtr[Ring];
    readonly double[] stgT = new double[Ring]; readonly int[] stgSkip = new int[Ring];
    int written, delivered, mapped = -1;       // frames copied / handed out; ring index of the mapped texture
    bool haveFrame, holding; Mapped map;
    readonly byte[] info = new byte[64];
    readonly long baseTs; long lastPresent;
    readonly CopyResFn copy; readonly CopyRegionFn copyRegion; readonly MapFn mapF; readonly UnmapFn unmapF;
    ReleaseFrameFn releaseFrame; AcquireFn acquire;
    int[][] boxes;                             // x0, y0, x1, y1 of the strips to copy (null = whole screen)
    public int Width, Height;
    // timing (ms, summed) for the capture report
    public double AcquireMs, CopyMs, MapWaitMs; public int NotReady, ForcedMaps;
    public string Method { get { return "DXGI desktop duplication"; } }
    public string Diag { get {
        int n = Math.Max(1, written);
        return string.Format(CultureInfo.InvariantCulture, "acquire {0:0.0} ms, copy {1:0.00} ms, map wait {2:0.00} ms per frame, " +
            "{3} not ready yet, {4} forced", AcquireMs / n, CopyMs / n, MapWaitMs / n, NotReady, ForcedMaps); } }

    [UnmanagedFunctionPointer(CallingConvention.StdCall)]
    delegate void CopyRegionFn(IntPtr self, IntPtr dst, uint dstSub, uint x, uint y, uint z, IntPtr src, uint srcSub, int[] box);
    const int STILL_DRAWING = unchecked((int)0x887A000A);

    // The game keeps the GPU busy and our small copies wait behind its frames (17-30 fps in game). Like OBS: raise this
    // process's GPU scheduling class (HIGH/REALTIME need administrator rights) and the device's GPU thread priority.
    [DllImport("gdi32.dll")] static extern int D3DKMTSetProcessSchedulingPriorityClass(IntPtr process, int cls);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int SetPrioFn(IntPtr self, int prio);
    public string GpuPriority = "normal";
    static string RaisePriority(IntPtr dxgiDev)
    {
        string cls = "normal";
        var names = new[] { "", "", "", "above normal", "high", "realtime" };
        try
        {
            var me = Process.GetCurrentProcess().Handle;
            foreach (int c in new[] { 5, 4, 3 })
                if (D3DKMTSetProcessSchedulingPriorityClass(me, c) == 0) { cls = names[c]; break; }
        }
        catch { }
        int hr = -1;
        try { hr = Fn<SetPrioFn>(dxgiDev, 10)(dxgiDev, 7); } catch { }                // IDXGIDevice::SetGPUThreadPriority
        return "class " + cls + ", thread " + (hr >= 0 ? "+7" : "normal (needs administrator)");
    }

    public DxgiSource(long baseTimestamp, int width, int height)
    {
        baseTs = baseTimestamp; Width = width; Height = height;
        int level;
        int hr = D3D11CreateDevice(IntPtr.Zero, 1, IntPtr.Zero, 0x20, IntPtr.Zero, 0, 7, out dev, out level, out ctx);
        if (hr < 0) throw new Exception("D3D11CreateDevice failed 0x" + hr.ToString("X8"));
        IntPtr dxgiDev = QI(dev, IID_IDXGIDevice), adapter, out0;
        try
        {
            GpuPriority = RaisePriority(dxgiDev);
            hr = Fn<GetObjFn>(dxgiDev, 7)(dxgiDev, out adapter);                     // IDXGIDevice::GetAdapter
            if (hr < 0) throw new Exception("GetAdapter failed 0x" + hr.ToString("X8"));
            hr = Fn<EnumFn>(adapter, 7)(adapter, 0, out out0);                        // IDXGIAdapter::EnumOutputs
            Rel(ref adapter);
            if (hr < 0) throw new Exception("no display output on the default adapter (0x" + hr.ToString("X8") + ")");
            output = QI(out0, IID_IDXGIOutput1);
            Rel(ref out0);
        }
        finally { Rel(ref dxgiDev); }
        uint[] desc = { (uint)width, (uint)height, 1, 1, 87, 1, 0, 3, 0, 0x20000, 0 };  // BGRA8, staging, CPU read
        for (int i = 0; i < Ring; i++)
        {
            hr = Fn<CreateTexFn>(dev, 5)(dev, desc, IntPtr.Zero, out stg[i]);       // ID3D11Device::CreateTexture2D
            if (hr < 0) throw new Exception("CreateTexture2D failed 0x" + hr.ToString("X8"));
        }
        copy = Fn<CopyResFn>(ctx, 47); copyRegion = Fn<CopyRegionFn>(ctx, 46);
        mapF = Fn<MapFn>(ctx, 14); unmapF = Fn<UnmapFn>(ctx, 15);
        Duplicate();
    }

    // copy only these strips of every frame (the regions the recorder reads)
    public void SetRegions(IEnumerable<CapRegion> regions)
    {
        var b = new List<int[]>();
        foreach (var r in regions) b.Add(new[] { r.X0, r.Y0, r.X1, r.Y1 });
        boxes = b.ToArray();
    }

    void Duplicate()
    {
        holding = false;
        Rel(ref dup);
        int hr = Fn<DupFn>(output, 22)(output, dev, out dup);                         // IDXGIOutput1::DuplicateOutput
        if (hr < 0) throw new Exception("DuplicateOutput failed 0x" + hr.ToString("X8"));
        releaseFrame = Fn<ReleaseFrameFn>(dup, 14); acquire = Fn<AcquireFn>(dup, 8);
    }

    static double Ms(long t0) { return (Stopwatch.GetTimestamp() - t0) * 1000.0 / Stopwatch.Frequency; }

    // hand out the oldest copied frame if the GPU is done with it (or must be waited for: the ring is full)
    bool Deliver(out double t, out int skipped)
    {
        t = 0; skipped = 0;
        if (delivered >= written) return false;
        int m = delivered % Ring;
        bool force = written - delivered >= Ring - 1;
        long t0 = Stopwatch.GetTimestamp();
        int hr = mapF(ctx, stg[m], 0, 1, force ? 0u : 0x100000u, out map);            // D3D11_MAP_FLAG_DO_NOT_WAIT
        if (hr == STILL_DRAWING) { NotReady++; return false; }
        if (force) { ForcedMaps++; MapWaitMs += Ms(t0); }
        if (hr < 0) throw new Exception("Map failed 0x" + hr.ToString("X8"));
        mapped = m; haveFrame = true; delivered++;
        t = stgT[m]; skipped = stgSkip[m];
        return true;
    }

    public bool Next(int timeoutMs, out double t, out int skipped)
    {
        if (Deliver(out t, out skipped)) return true;
        if (holding) { releaseFrame(dup); holding = false; }
        IntPtr res;
        long t0 = Stopwatch.GetTimestamp();
        int hr = acquire(dup, (uint)(delivered < written ? 1 : timeoutMs), info, out res);   // AcquireNextFrame
        AcquireMs += Ms(t0);
        if (hr == WAIT_TIMEOUT) return Deliver(out t, out skipped);
        if (hr == ACCESS_LOST) { Thread.Sleep(50); try { Duplicate(); } catch { } return false; }
        if (hr < 0) throw new Exception("AcquireNextFrame failed 0x" + hr.ToString("X8"));
        holding = true;
        long present = BitConverter.ToInt64(info, 0);
        uint frames = BitConverter.ToUInt32(info, 16);
        if (present == 0 || frames == 0 || present == lastPresent) { Rel(ref res); return Deliver(out t, out skipped); }
        lastPresent = present;
        if (written - delivered >= Ring) { Rel(ref res); return Deliver(out t, out skipped); }     // (cannot happen)
        int w = written % Ring;
        IntPtr tex = QI(res, IID_ID3D11Texture2D);
        Rel(ref res);
        t0 = Stopwatch.GetTimestamp();
        if (boxes == null) copy(ctx, stg[w], tex);
        else foreach (var b in boxes)
            copyRegion(ctx, stg[w], 0, (uint)b[0], (uint)b[1], 0, tex, 0, new[] { b[0], b[1], 0, b[2], b[3], 1 });
        CopyMs += Ms(t0);
        Rel(ref tex);
        stgT[w] = (present - baseTs) / (double)Stopwatch.Frequency; stgSkip[w] = (int)frames - 1;
        written++;
        return Deliver(out t, out skipped);
    }

    public void Read(CapRegion r, byte[] dst)
    {
        int w = r.X1 - r.X0, k = 0;
        byte[] row = new byte[w * 4];
        for (int y = r.Y0; y < r.Y1; y += r.Step)
        {
            Marshal.Copy(new IntPtr(map.Data.ToInt64() + (long)y * map.RowPitch + r.X0 * 4), row, 0, row.Length);
            for (int x = 0; x < w; x++) { dst[k++] = row[4 * x]; dst[k++] = row[4 * x + 1]; dst[k++] = row[4 * x + 2]; }
        }
    }

    public void Done()
    {
        if (!haveFrame) return;
        unmapF(ctx, stg[mapped], 0);
        haveFrame = false;
    }

    public void Dispose()
    {
        Done(); if (holding) { releaseFrame(dup); holding = false; }
        Rel(ref dup);
        for (int i = 0; i < Ring; i++) Rel(ref stg[i]);
        Rel(ref output); Rel(ref ctx); Rel(ref dev);
    }
}

// ------------------------------------------------------------------------------------------------ GDI fallback
public class GdiSource : IScreenSource
{
    [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr hwnd);
    [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr hwnd, IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc, IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool BitBlt(IntPtr dst, int x, int y, int w, int h, IntPtr src, int sx, int sy, uint rop);
    [DllImport("gdi32.dll")] static extern IntPtr CreateDIBSection(IntPtr dc, byte[] bmi, uint usage, out IntPtr bits, IntPtr sec, uint off);

    readonly IntPtr screen, mem, dib, bits; readonly int W, H;
    readonly Stopwatch clock; readonly double period; double next;
    readonly List<CapRegion> wanted;
    public string Method { get { return "GDI BitBlt"; } }
    public string Diag { get { return ""; } }

    public GdiSource(Stopwatch sw, int width, int height, IEnumerable<CapRegion> regions, double hz)
    {
        clock = sw; W = width; H = height; period = 1.0 / hz; wanted = new List<CapRegion>(regions);
        screen = GetDC(IntPtr.Zero); mem = CreateCompatibleDC(screen);
        byte[] bmi = new byte[40];
        BitConverter.GetBytes(40).CopyTo(bmi, 0); BitConverter.GetBytes(W).CopyTo(bmi, 4);
        BitConverter.GetBytes(-H).CopyTo(bmi, 8); BitConverter.GetBytes((short)1).CopyTo(bmi, 12);
        BitConverter.GetBytes((short)32).CopyTo(bmi, 14);
        IntPtr b; dib = CreateDIBSection(screen, bmi, 0, out b, IntPtr.Zero, 0); bits = b;
        SelectObject(mem, dib);
    }

    public bool Next(int timeoutMs, out double t, out int skipped)
    {
        skipped = 0;
        double now = clock.Elapsed.TotalSeconds;
        if (next == 0) next = now;
        if (now < next) { Thread.Sleep(Math.Max(0, Math.Min(timeoutMs, (int)((next - now) * 1000)))); now = clock.Elapsed.TotalSeconds; }
        if (now < next) { t = 0; return false; }
        if (now - next > period) { skipped = (int)((now - next) / period); next = now; }
        next += period;
        t = now;
        foreach (var r in wanted)                    // only the strips (a full-screen blit is too slow)
            BitBlt(mem, r.X0, r.Y0, r.X1 - r.X0, r.Y1 - r.Y0, screen, r.X0, r.Y0, 0x00CC0020);
        return true;
    }

    public void Read(CapRegion r, byte[] dst)
    {
        int w = r.X1 - r.X0, k = 0;
        byte[] row = new byte[w * 4];
        for (int y = r.Y0; y < r.Y1; y += r.Step)
        {
            Marshal.Copy(new IntPtr(bits.ToInt64() + ((long)y * W + r.X0) * 4), row, 0, row.Length);
            for (int x = 0; x < w; x++) { dst[k++] = row[4 * x]; dst[k++] = row[4 * x + 1]; dst[k++] = row[4 * x + 2]; }
        }
    }

    public void Done() { }
    public void Dispose() { DeleteObject(dib); DeleteDC(mem); ReleaseDC(IntPtr.Zero, screen); }
}

// ------------------------------------------------------------------------------------------------ recorder
public class Recorder
{
    public const double NoHighwayS = 3.0;
    readonly IScreenSource src; readonly CapRegion[] regions; readonly Stopwatch sw;
    readonly BlockingCollection<byte[]> queue = new BlockingCollection<byte[]>(4000);
    Thread capT, writeT; volatile bool running;
    readonly Stream file; readonly GZipStream gz;
    public readonly string Path;
    // highway detection (rings at the hit line), the same test as signals.frame_state
    public int[] RingX, RingHue; public int RingHalf = 40, MinRings = 4; public CapRegion RingRegion;
    // statistics
    public int Frames, Skipped, Dropped, Errors; public double CopyMs, MaxCopyMs, FirstT = double.NaN, LastT;
    public long BytesIn; public string LastError = "";
    public volatile int Rings = -1;
    public LiveOnsets Live; public int LiveRegion = -1;      // screen sync: notes found live in this region
    public bool Seen { get { return seen; } }
    public string Method { get { return src.Method; } }
    public string GpuPriority { get { var d = src as DxgiSource; return d != null ? d.GpuPriority : "-"; } }
    public long FileBytes { get { try { return file.Length; } catch { return 0; } } }
    double goneSince = 0;          // the highway is "gone" until the rings are seen
    bool seen;

    // extra: more header fields, e.g. "\"lane_vk\": [68, 70], \"od_vk\": 32, " (with the trailing comma)
    public Recorder(IScreenSource source, CapRegion[] regs, string path, Stopwatch clock, int width, int height, string extra)
    {
        src = source; regions = regs; sw = clock; Path = path;
        var dx = source as DxgiSource;
        if (dx != null) dx.SetRegions(regs);
        file = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.Read, 1 << 20);
        gz = new GZipStream(file, CompressionLevel.Fastest);
        var sb = new StringBuilder("{\"format\": \"fodcap\", \"version\": 1, \"width\": " + width + ", \"height\": " + height
            + ", \"method\": \"" + source.Method + "\", " + (extra ?? "") + "\"regions\": [");
        for (int i = 0; i < regs.Length; i++)
        {
            var r = regs[i];
            sb.Append((i > 0 ? ", " : "") + "{\"id\": " + r.Id + ", \"name\": \"" + r.Name + "\", \"y0\": " + r.Y0 + ", \"y1\": " + r.Y1
                + ", \"x0\": " + r.X0 + ", \"x1\": " + r.X1 + ", \"step\": " + r.Step + "}");
        }
        sb.Append("]}\n");
        byte[] head = Encoding.UTF8.GetBytes(sb.ToString());
        gz.Write(head, 0, head.Length);
    }

    public void Start()
    {
        if (Live != null && RingRegion != null) Live.Gate = () => Rings >= MinRings;
        running = true;
        writeT = new Thread(WriteLoop); writeT.IsBackground = true; writeT.Start();
        capT = new Thread(CaptureLoop); capT.IsBackground = true; capT.Priority = ThreadPriority.AboveNormal; capT.Start();
    }

    public void Key(double t, int vk, bool down)
    {
        var rec = new byte[12];
        rec[0] = 255; BitConverter.GetBytes(t).CopyTo(rec, 1);
        BitConverter.GetBytes((ushort)vk).CopyTo(rec, 9); rec[11] = (byte)(down ? 1 : 0);
        Add(rec);
    }

    // key-poll threads may still call Key() while Stop() runs: after CompleteAdding a record is dropped, not thrown
    // (an exception on a background thread would end the whole PowerShell process)
    void Add(byte[] rec)
    {
        try { if (!queue.TryAdd(rec)) Dropped++; }
        catch (InvalidOperationException) { }
    }

    void CaptureLoop()
    {
        while (running)
        {
            double t; int skipped;
            try
            {
                if (!src.Next(50, out t, out skipped)) continue;
            }
            catch (Exception e) { Errors++; LastError = e.Message; Thread.Sleep(100); continue; }
            var c0 = Stopwatch.GetTimestamp();
            try
            {
                if (RingRegion != null && RingX != null) UpdateHighway(t);
                bool on = double.IsNaN(goneSince), after = seen && !on && t - goneSince >= NoHighwayS;
                foreach (var r in regions)
                {
                    if ((r.When == 1 && !on) || (r.When == 2 && !after)) continue;
                    if (r.MaxRecords > 0 && r.Count >= r.MaxRecords) continue;
                    if (r.Fps > 0 && t - r.Last < 1.0 / r.Fps - 1e-6) continue;
                    var rec = new byte[9 + r.Bytes];
                    rec[0] = (byte)r.Id; BitConverter.GetBytes(t).CopyTo(rec, 1);
                    var data = new byte[r.Bytes];
                    src.Read(r, data);
                    Buffer.BlockCopy(data, 0, rec, 9, data.Length);
                    r.Last = t; r.Count++;
                    if (Live != null && r.Id == LiveRegion) Live.Feed(t, data, r.X1 - r.X0, r.Rows);
                    Add(rec);
                }
            }
            catch (Exception e) { Errors++; LastError = e.Message; }
            finally { src.Done(); }
            double ms = (Stopwatch.GetTimestamp() - c0) * 1000.0 / Stopwatch.Frequency;
            CopyMs += ms; if (ms > MaxCopyMs) MaxCopyMs = ms;
            Frames++; Skipped += skipped;
            if (double.IsNaN(FirstT)) FirstT = t;
            LastT = t;
        }
    }

    static int FD(int a, int b) { int q = a / b; if (a % b != 0 && (a < 0) != (b < 0)) q--; return q; }   // Python //
    void UpdateHighway(double t)
    {
        var r = RingRegion;
        var d = new byte[r.Bytes];
        src.Read(r, d);
        int w = r.X1 - r.X0, rows = r.Rows, n = 0;
        for (int i = 0; i < RingX.Length; i++)
        {
            int hit = 0, tot = 0;
            for (int y = 0; y < rows; y++)
                for (int x = Math.Max(r.X0, RingX[i] - RingHalf); x < Math.Min(r.X1, RingX[i] + RingHalf); x++)
                {
                    int k = (y * w + x - r.X0) * 3, b = d[k], g = d[k + 1], rr = d[k + 2];
                    int mx = Math.Max(rr, Math.Max(g, b)), mn = Math.Min(rr, Math.Min(g, b));
                    tot++;
                    int sat = mx > 0 ? 255 * (mx - mn) / mx : 0;
                    if (sat <= 100 || mx <= 120) continue;
                    int dd = Math.Max(mx - mn, 1), h;
                    if (mx == rr) h = ((FD((g - b) * 60, dd) % 360) + 360) % 360;   // Python floors and its % is never negative
                    else if (mx == g) h = FD((b - rr) * 60, dd) + 120;
                    else h = FD((rr - g) * 60, dd) + 240;
                    h = FD(h, 2);
                    int dh = Math.Abs(h - RingHue[i]); dh = Math.Min(dh, 180 - dh);
                    if (dh < 12) hit++;
                }
            if (tot > 0 && hit > 0.08 * tot) n++;
        }
        Rings = n;
        if (n >= MinRings) { goneSince = double.NaN; seen = true; }
        else if (double.IsNaN(goneSince)) goneSince = t;
    }

    void WriteLoop()
    {
        foreach (var rec in queue.GetConsumingEnumerable())
        {
            gz.Write(rec, 0, rec.Length);
            BytesIn += rec.Length;
        }
    }

    public void Stop()
    {
        if (!running) return;
        running = false;
        bool joined = capT == null || capT.Join(3000);
        queue.CompleteAdding();
        if (writeT != null) writeT.Join();
        gz.Dispose(); file.Dispose();
        // free the desktop duplication and its GPU textures (every -Learn take makes a new source; leaked ones made
        // DuplicateOutput fail after a few takes). Not while the capture thread may still use it.
        if (joined) src.Dispose();
    }

    public string Stats()
    {
        double dur = LastT - FirstT;
        return string.Format(CultureInfo.InvariantCulture,
            "{0}: {1} frames in {2:0.0} s = {3:0.0} fps, {4} skipped, processing {5:0.00} ms avg / {6:0.0} max, {7} dropped, {8} errors{9}",
            src.Method, Frames, dur, dur > 0 ? (Frames - 1) / dur : 0, Skipped, Frames > 0 ? CopyMs / Frames : 0, MaxCopyMs,
            Dropped, Errors, Errors > 0 ? " (" + LastError + ")" : "") + (src.Diag != "" ? "\n  " + src.Diag : "");
    }
}

// ------------------------------------------------------------------------------------------------ live note onsets
// Notes crossing the scan row, found live for the overlay's screen sync. A simplified signals.detect_events: lane colour
// change from a slowly adapting background, onset = threshold crossing + half a typical note head (the chart's notes
// are timed at the middle of the head). Beat lines (3+ lanes at once) are dropped.
public class LiveOnsets
{
    readonly int[][] lanes;          // narrow strips, x relative to the scan region
    readonly double hi, lo, fall, mix;
    readonly double[][] bg; readonly double[] prevS, peak, rise; readonly bool[] inPulse;
    double prevT = double.NaN; int frames;
    readonly List<double> heads = new List<double>();
    public Action<double, int> OnNote;               // (scan-row time of the note, lane)
    public int Count;
    public Func<bool> Gate;                          // notes are reported only while this is true (highway visible)

    public LiveOnsets(int[][] laneX, double hiThreshold, double loThreshold, double fallFraction, double signalMix)
    {
        lanes = laneX; hi = hiThreshold; lo = loThreshold; fall = fallFraction; mix = signalMix;
        int n = lanes.Length;
        bg = new double[n][]; prevS = new double[n]; peak = new double[n]; rise = new double[n]; inPulse = new bool[n];
        for (int i = 0; i < n; i++) bg[i] = new double[3];
    }

    public double HeadHalf { get {
        if (heads.Count < 5) return 0.025;
        var h = new List<double>(heads); h.Sort(); return h[h.Count / 2] / 2; } }

    // data: BGR rows of the scan region (rows x width x 3)
    public void Feed(double t, byte[] data, int width, int rows)
    {
        int n = lanes.Length;
        var s = new double[n];
        for (int l = 0; l < n; l++)
        {
            double b = 0, g = 0, r = 0; int cnt = 0;
            for (int y = 0; y < rows; y++)
                for (int x = lanes[l][0]; x < lanes[l][1]; x++)
                {
                    int k = (y * width + x) * 3; b += data[k]; g += data[k + 1]; r += data[k + 2]; cnt++;
                }
            double[] c = { r / cnt, g / cnt, b / cnt };
            if (frames == 0) { bg[l][0] = c[0]; bg[l][1] = c[1]; bg[l][2] = c[2]; }
            double sum = 0, mx = 0;
            for (int ch = 0; ch < 3; ch++) { double d = Math.Abs(c[ch] - bg[l][ch]); sum += d; mx = Math.Max(mx, d); }
            s[l] = (1 - mix) * sum / 3 + mix * mx;
            if (s[l] < lo) for (int ch = 0; ch < 3; ch++) bg[l][ch] += 0.02 * (c[ch] - bg[l][ch]);
        }
        var started = new List<int>();
        for (int l = 0; l < n; l++)
        {
            if (!inPulse[l])
            {
                if (s[l] >= hi && !double.IsNaN(prevT))
                {
                    double r0 = prevS[l] < hi && s[l] > prevS[l] ? prevT + (hi - prevS[l]) / (s[l] - prevS[l]) * (t - prevT) : t;
                    inPulse[l] = true; peak[l] = s[l]; rise[l] = r0; started.Add(l);
                }
            }
            else
            {
                peak[l] = Math.Max(peak[l], s[l]);
                if (s[l] < Math.Max(lo, fall * peak[l]))
                {
                    inPulse[l] = false;
                    double d = t - rise[l];
                    if (d >= 0.03 && d <= 0.15) { heads.Add(d); if (heads.Count > 200) heads.RemoveAt(0); }
                }
            }
            prevS[l] = s[l];
        }
        prevT = t; frames++;
        if (started.Count >= 3 || started.Count == 0 || OnNote == null || (Gate != null && !Gate())) return;
        foreach (int l in started) { Count++; OnNote(rise[l] + HeadHalf, l); }
    }
}
