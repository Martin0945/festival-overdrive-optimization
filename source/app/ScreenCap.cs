// Live screen capture for the overlay (v0.6): a few strips of the screen -> .fcap (format: festival_od/video/source.py).
// DXGI Desktop Duplication (every new desktop frame with its present time); GDI BitBlt as a fallback.
// C# 5, .NET Framework 4.8 (build.cmd).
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
    // packed samples (the multiplier ring, Ring.cs): not a strip of the screen; Box is read, the pixels Points (x, y, x, y ...)
    // are picked out of it into one row of X1 samples
    public int[] Points; public CapRegion Box; public MultRing.Geo Ring;
    public CapRegion Screen { get { return Box ?? this; } }      // the part of the screen it needs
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

// ------------------------------------------------------------------------------------------------ song start / end
// When does a song start and end on the screen (the overlay's automatic mode)? Pure logic, fed by the capture loop.
// Start: the highway (hit-line rings) appears. End: the highway has been gone for EndHighwayS AND the white HUD
// title (bottom left) for EndTextS, with no pause menu open. The title stays on screen through the breaks inside a
// song, where the highway is hidden (Basket Case: 28 s near the end), and goes away after the song.
public class SongWatch
{
    public const int Started = 1, Ended = 2, Dropped = 3;   // Dropped: the highway went away before any note came
    public double EndHighwayS = 3.0, EndTextS = 2.0;
    public bool InSong; public double StartT = double.NaN;
    double hwGone = double.NaN, textGone = double.NaN; bool note;
    // Restart (F9, the player starts the song over): the highway on the screen is usually still the old try, so the next song starts when it
    // has been away. One that came less than YoungS ago may be the new try already: it starts at once, and once more if it goes away.
    public double GapS = 0.6, YoungS = 8, AgainS = 20;
    double offT = 0, upT = double.NaN, againT = double.NaN; bool wait;

    public void Restart(double t)
    {
        bool on = double.IsNaN(offT), young = on && t - upT < YoungS;
        InSong = false; wait = on && !young; againT = young ? t + AgainS : double.NaN;
    }

    public void Note() { note = true; }

    public int Feed(double t, bool highway, bool hudText, bool pause)
    {
        bool back = false;                           // the highway is here again after a real gap (hit flashes hide it for 0.3 s)
        if (!highway) { if (double.IsNaN(offT)) offT = t; }
        else { if (!double.IsNaN(offT) && t - offT >= GapS || double.IsNaN(upT)) { back = true; upT = t; } offT = double.NaN; }
        if (InSong && back && t < againT) InSong = false;
        if (!InSong)
        {
            if (!highway || wait && !back) return 0;
            wait = false; if (!(t < againT) || back) againT = double.NaN;
            InSong = true; StartT = t; note = false; hwGone = double.NaN; textGone = t;
            return Started;
        }
        if (highway) hwGone = double.NaN; else if (double.IsNaN(hwGone)) hwGone = t;
        if (hudText) textGone = double.NaN; else if (double.IsNaN(textGone)) textGone = t;
        if (pause)
        {   // the menu hides the highway and the HUD while the song runs on: no time counts towards the end
            if (!double.IsNaN(hwGone)) hwGone = t;
            if (!double.IsNaN(textGone)) textGone = t;
            return 0;
        }
        if (double.IsNaN(hwGone) || t - hwGone < EndHighwayS || double.IsNaN(textGone) || t - textGone < EndTextS) return 0;
        InSong = false;
        return note ? Ended : Dropped;
    }
}

// what a strip of the screen shows (the tests of signals.frame_state and hud.text_mask)
public static class HudLook
{
    // white HUD text: share of pixels that are bright and colourless
    public static double TextShare(byte[] bgr)
    {
        int n = bgr.Length / 3, hit = 0;
        for (int k = 0; k < bgr.Length; k += 3)
        {
            int lo = Math.Min(bgr[k], Math.Min(bgr[k + 1], bgr[k + 2])), hi = Math.Max(bgr[k], Math.Max(bgr[k + 1], bgr[k + 2]));
            if (lo > 150 && hi - lo < 60) hit++;
        }
        return n > 0 ? (double)hit / n : 0;
    }

    // Rows y0..y1 and columns x0..x1 of a BGR strip (`w` pixels wide), enlarged `scale` times (bilinear), inside a
    // border -> BGRA for the Windows OCR. mask: white HUD text becomes black on white (as hud.py prepares its
    // crops); otherwise the strip's own colours on black (the instrument name is purple).
    public static byte[] OcrImage(byte[] bgr, int w, int x0, int y0, int x1, int y1, int scale, bool mask, int bx, int by,
                                  out int W, out int H)
    {
        int cw = x1 - x0, ch = y1 - y0;
        W = cw * scale + 2 * bx; H = ch * scale + 2 * by;
        var o = new byte[W * H * 4];
        byte fill = mask ? (byte)255 : (byte)0;
        for (int i = 0; i < o.Length; i += 4) { o[i] = o[i + 1] = o[i + 2] = fill; o[i + 3] = 255; }
        var v = new int[3];
        for (int Y = 0; Y < ch * scale; Y++)
        {
            double sy = (Y + 0.5) / scale - 0.5; int ya = (int)Math.Floor(sy); double fy = sy - ya;
            int yA = y0 + Math.Min(ch - 1, Math.Max(0, ya)), yB = y0 + Math.Min(ch - 1, Math.Max(0, ya + 1));
            for (int X = 0; X < cw * scale; X++)
            {
                double sx = (X + 0.5) / scale - 0.5; int xa = (int)Math.Floor(sx); double fx = sx - xa;
                int xA = x0 + Math.Min(cw - 1, Math.Max(0, xa)), xB = x0 + Math.Min(cw - 1, Math.Max(0, xa + 1));
                int p = ((Y + by) * W + X + bx) * 4, lo = 255, hi = 0;
                for (int c = 0; c < 3; c++)
                {
                    double top = (1 - fx) * bgr[(yA * w + xA) * 3 + c] + fx * bgr[(yA * w + xB) * 3 + c];
                    double bot = (1 - fx) * bgr[(yB * w + xA) * 3 + c] + fx * bgr[(yB * w + xB) * 3 + c];
                    v[c] = (int)((1 - fy) * top + fy * bot + 0.5);
                    lo = Math.Min(lo, v[c]); hi = Math.Max(hi, v[c]);
                }
                if (!mask) { o[p] = (byte)v[0]; o[p + 1] = (byte)v[1]; o[p + 2] = (byte)v[2]; }
                else if (lo > 150 && hi - lo < 60) o[p] = o[p + 1] = o[p + 2] = 0;
            }
        }
        return o;
    }

    // the player's pause menu: a uniform dark navy bar at the top right and the yellow-underlined tab at the top left
    public static bool Pause(byte[] bar, byte[] tab)
    {
        int n = bar.Length / 3; if (n == 0 || tab.Length == 0) return false;
        var sum = new double[3]; var sq = new double[3];
        for (int k = 0; k < bar.Length; k++) { sum[k % 3] += bar[k]; sq[k % 3] += (double)bar[k] * bar[k]; }
        double sd = 0;
        for (int c = 0; c < 3; c++) { sum[c] /= n; sd = Math.Max(sd, Math.Sqrt(Math.Max(0, sq[c] / n - sum[c] * sum[c]))); }
        if (!(sum[0] > 40 && sum[1] < 30 && sum[2] < 30 && sd < 10)) return false;
        int yellow = 0;
        for (int k = 0; k < tab.Length; k += 3) if (tab[k + 1] > 200 && tab[k + 2] > 200 && tab[k] < 120) yellow++;
        return yellow > 0.8 * (tab.Length / 3);
    }
}

// ------------------------------------------------------------------------------------------------ recorder
// One capture thread; the strips go to takes (one .fcap each, with its own writer thread). A recorder made with a
// path records one take from Start() to Stop(). Without a path (the automatic mode) it runs all the time, watches for
// songs (Watch) and records one take per song: from the highway's first frame until CloseTake(), the next song or Stop().
// The game's window = the one the highway is in. Another window over a strip (the player left the game) must not be read, recorded
// or put through the OCR.
public class GameWindow
{
    [StructLayout(LayoutKind.Sequential)] struct P { public int X, Y; }
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(P p);       // looks through click-through windows (our overlay, the frame)
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, uint what);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
    static readonly uint Me = (uint)Process.GetCurrentProcess().Id;
    const double BackS = 0.3;                        // after the return the captured picture may still be the old one
    IntPtr game; readonly Dictionary<int, double> covered = new Dictionary<int, double>();

    static IntPtr At(int x, int y) { return GetAncestor(WindowFromPoint(new P { X = x, Y = y }), 2); }

    public bool Known { get { return game != IntPtr.Zero; } }
    public void Find(int x, int y)                   // the highway is on the screen, this is a point of it
    {
        uint pid; IntPtr h = At(x, y);
        if (h != IntPtr.Zero && GetWindowThreadProcessId(h, out pid) != 0 && pid != Me) game = h;
    }

    public bool Shows(CapRegion r, double t)         // the strip shows the game and nothing else (three points of it)
    {
        int id = r.Id; r = r.Screen;
        int y = (r.Y0 + r.Y1) / 2; bool ok = Known;
        for (int i = 0; i < 3 && ok; i++) ok = At(r.X0 + 2 + i * (r.X1 - r.X0 - 4) / 2, y) == game;
        if (!ok) covered[id] = t;
        double last; return ok && !(covered.TryGetValue(id, out last) && t - last < BackS);
    }
}

public class Recorder
{
    public const double NoHighwayS = 3.0;
    readonly IScreenSource src; readonly CapRegion[] regions; readonly Stopwatch sw;
    Thread capT; volatile bool running;
    readonly byte[] head; readonly string firstPath;

    class Take
    {
        public string Path, Mode; public Stream File; public GZipStream Gz; public Thread Writer; public long BytesIn;
        public readonly BlockingCollection<byte[]> Queue = new BlockingCollection<byte[]>(4000);
    }
    readonly GameWindow game;                        // null = a replay: there is no window
    volatile Take take; string lastPath = "";
    readonly List<Thread> writers = new List<Thread>();
    public string Path { get { var t = take; return t != null ? t.Path : lastPath; } }
    public bool Recording { get { return take != null; } }
    // highway detection (rings at the hit line), the same test as signals.frame_state
    public int[] RingX, RingHue; public int RingHalf = 40, MinRings = 4; public CapRegion RingRegion;
    // statistics
    public int Frames, Skipped, Dropped, Errors; public double CopyMs, MaxCopyMs, FirstT = double.NaN, LastT;
    public long BytesIn; public string LastError = "";
    public volatile int Rings = -1;
    public LiveOnsets Live; public int LiveRegion = -1;      // screen sync: notes found live in this region
    public MultRing Mult;                                    // the multiplier ring (misses), read every frame
    byte[] boxBuf;
    public CapRegion Lanes; public Action<double, byte[]> OnLanes; public Func<bool> LanesOn; byte[] laneBuf;   // the whole lanes (Highway.cs)
    readonly bool saveLanes;       // takes keep the lanes' columns (Highway.Saved) while the highway is on
    public Func<bool> LanesNow;    // ... and this says yes (the automatic mode: while a song is learned); null = always
    public bool NoDrop;            // a replay faster than real time: wait for the writer instead of dropping strips
    public bool Seen { get { return seen; } }
    public string Method { get { return src.Method; } }
    public IScreenSource Source { get { return src; } }
    public string GpuPriority { get { var d = src as DxgiSource; return d != null ? d.GpuPriority : "-"; } }
    public long FileBytes { get { var t = take; try { return t != null ? t.File.Length : 0; } catch { return 0; } } }
    double goneSince = 0;          // the highway is "gone" until the rings are seen
    bool seen;

    // automatic mode: one take per song
    public SongWatch Watch;                          // set before Start(): songs start and end takes
    public Func<string> NewPath;                     // file of the next take
    public Action<double> SongStart;                 // (t) on the capture thread, the take is open
    public Action<double, bool> SongEnd;             // (t, dropped: no note was seen); the take stays open for the results
    public Action<double> Tick;                      // ~5 times a second, after the strips below were read
    // the Overdrive bar under the hit line, 0..1 (25 % a phrase), read 10 times a second; -1 = not read yet (as signals.od_fill)
    public volatile float OdBar = -1; double barT = double.NegativeInfinity;
    static float BarFill(byte[] d, CapRegion r)
    {
        int w = r.X1 - r.X0, rows = d.Length / (3 * Math.Max(1, w)), n = 0;
        for (int y = 0; y < rows; y++)
            for (int x = 0, k = y * w * 3; x < w; x++, k += 3)
                if (d[k + 2] > 180 && d[k + 1] > 80 && d[k + 1] < 210 && d[k] < 100) n++;
        return rows == 0 ? -1 : Math.Min(1f, (float)n / rows / w);
    }
    public Action<string, string> TakeClosed;        // (path, mode) on the take's writer thread, the file is closed
    public volatile string TakeMode;                 // written into the take when it closes ("learn" / "play" / "drop")
    public volatile byte[] HudText, HudInstrument, Results;   // the latest strips (BGR), for the overlay's OCR
    public CapRegion HudTextRegion, HudInstrumentRegion, ResultsRegion, PauseBarRegion, PauseTabRegion;
    public volatile bool HasHudText, Paused;
    public volatile bool SongOver;                   // set by the overlay: the white in the title strip is not the song's title
    public double TextShareMin = 0.005;
    double lookT = -1e9, slowT = -1e9; volatile bool closeReq, restartReq;

    // extra: more header fields, e.g. "\"lane_vk\": [68, 70], \"od_vk\": 32, " (with the trailing comma);
    // path null = the automatic mode (takes are opened by Watch)
    public Recorder(IScreenSource source, CapRegion[] regs, string path, Stopwatch clock, int width, int height, string extra, bool lanes = false)
    {
        src = source; regions = regs; sw = clock; firstPath = path; game = source is FcapReplay ? null : new GameWindow();
        saveLanes = lanes; if (lanes) Lanes = Highway.Region;
        var sb = new StringBuilder("{\"format\": \"fodcap\", \"version\": 1, \"width\": " + width + ", \"height\": " + height
            + ", \"method\": \"" + source.Method + "\", " + (extra ?? "") + "\"regions\": [");
        for (int i = 0; i < regs.Length; i++)
        {
            var r = regs[i];
            sb.Append((i > 0 ? ", " : "") + "{\"id\": " + r.Id + ", \"name\": \"" + r.Name + "\", \"y0\": " + r.Y0 + ", \"y1\": " + r.Y1
                + ", \"x0\": " + r.X0 + ", \"x1\": " + r.X1 + ", \"step\": " + r.Step + "}");
            if (r.Name == "hud_text") HudTextRegion = r; else if (r.Name == "hud_instrument") HudInstrumentRegion = r;
            else if (r.Name == "results") ResultsRegion = r; else if (r.Name == "pause_bar") PauseBarRegion = r;
            else if (r.Name == "pause_tab") PauseTabRegion = r;
        }
        if (lanes) { var s = Highway.Saved; sb.Append(", {\"id\": " + s.Id + ", \"name\": \"" + s.Name + "\", \"y0\": 0, \"y1\": 1, \"x0\": 0, \"x1\": " + s.X1 + ", \"step\": 1}"); }
        sb.Append("]}\n");
        head = Encoding.UTF8.GetBytes(sb.ToString());
        if (!string.IsNullOrEmpty(path)) BeginTake(path);     // the file exists as soon as the recorder does
    }

    public void Start()
    {
        if (Live != null && RingRegion != null) Live.Gate = () => Rings >= MinRings;
        var dx = src as DxgiSource;
        if (dx != null) { var all = new List<CapRegion>(Array.ConvertAll(regions, r => r.Screen)); if (Lanes != null) all.Add(Lanes); dx.SetRegions(all); }
        running = true;
        capT = new Thread(CaptureLoop); capT.IsBackground = true; capT.Priority = ThreadPriority.AboveNormal; capT.Start();
    }

    void BeginTake(string path)
    {
        var t = new Take { Path = path };
        t.File = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.Read, 1 << 20);
        t.Gz = new GZipStream(t.File, CompressionLevel.Fastest);
        t.Gz.Write(head, 0, head.Length);
        foreach (var r in regions) { r.Count = 0; r.Last = -1e9; }
        seen = double.IsNaN(goneSince);
        TakeMode = null; closeReq = false;
        t.Writer = new Thread(() => WriteLoop(t)); t.Writer.IsBackground = true; t.Writer.Start();
        lock (writers) { writers.RemoveAll(w => !w.IsAlive); writers.Add(t.Writer); }
        lastPath = path; take = t;
    }

    // ends the take: its mode goes in as a note record (source.py: id 254), the writer thread closes the file
    Take EndTake()
    {
        var t = take; if (t == null) return null;
        take = null;
        t.Mode = TakeMode ?? "";
        if (t.Mode != "")
        {
            byte[] js = Encoding.UTF8.GetBytes("{\"mode\": \"" + t.Mode + "\"}");
            var rec = new byte[11 + js.Length];
            rec[0] = 254; BitConverter.GetBytes(LastT).CopyTo(rec, 1); BitConverter.GetBytes((ushort)js.Length).CopyTo(rec, 9);
            js.CopyTo(rec, 11);
            try { t.Queue.Add(rec); } catch (InvalidOperationException) { }
        }
        t.Queue.CompleteAdding();
        return t;
    }

    // the song was started over from the pause menu: the take holds the try from `t` on (source.py drops the records before it)
    public void StartFrom(double t)
    {
        var tk = take; if (tk == null) return;
        byte[] js = Encoding.UTF8.GetBytes("{\"start_from\": " + t.ToString("R", System.Globalization.CultureInfo.InvariantCulture) + "}");
        var rec = new byte[11 + js.Length];
        rec[0] = 254; BitConverter.GetBytes(t).CopyTo(rec, 1); BitConverter.GetBytes((ushort)js.Length).CopyTo(rec, 9);
        js.CopyTo(rec, 11);
        try { tk.Queue.Add(rec); } catch (InvalidOperationException) { }
    }

    // the overlay has what it needs of the song (results seen, or it waited long enough): close the take
    public void CloseTake() { closeReq = true; }
    public void Restart() { restartReq = true; }     // the song is started over: its take is dropped, Watch waits for the new try

    public void Key(double t, int vk, bool down)
    {
        var rec = new byte[12];
        rec[0] = 255; BitConverter.GetBytes(t).CopyTo(rec, 1);
        BitConverter.GetBytes((ushort)vk).CopyTo(rec, 9); rec[11] = (byte)(down ? 1 : 0);
        Add(rec);
    }

    // key-poll threads may still call Key() while a take closes: after CompleteAdding a record is dropped, not thrown
    // (an exception on a background thread would end the whole PowerShell process)
    void Add(byte[] rec)
    {
        var t = take; if (t == null) return;
        try { if (NoDrop) t.Queue.Add(rec); else if (!t.Queue.TryAdd(rec)) Dropped++; }
        catch (InvalidOperationException) { }
    }

    byte[] ReadStrip(CapRegion r)
    {
        if (r == null) return new byte[0];
        var d = new byte[r.Bytes]; if (Ours(r)) src.Read(r, d); return d;      // black when another window is there
    }

    bool Ours(CapRegion r) { return game == null || game.Shows(r, LastT); }

    // a strip, or packed samples: from the screen picked out of their box; a replay holds them packed already
    void ReadRegion(CapRegion r, byte[] dst)
    {
        if (r.Box == null || src is FcapReplay) { src.Read(r, dst); return; }
        var b = r.Box; int w = b.X1 - b.X0;
        if (boxBuf == null || boxBuf.Length < b.Bytes) boxBuf = new byte[b.Bytes];
        src.Read(b, boxBuf);
        for (int i = 0, k = 0; i + 1 < r.Points.Length; i += 2, k += 3)
            Buffer.BlockCopy(boxBuf, (((r.Points[i + 1] - b.Y0) / b.Step) * w + r.Points[i] - b.X0) * 3, dst, k, 3);
    }

    // automatic mode: look at the HUD and the pause menu a few times a second, let Watch start and end the takes
    void WatchSongs(double t)
    {
        if (t - lookT >= 0.2)
        {
            lookT = t;
            var txt = ReadStrip(HudTextRegion);
            HudText = txt; if (Ours(HudTextRegion)) HasHudText = HudLook.TextShare(txt) >= TextShareMin;     // covered: as before (a song goes on without us)
            Paused = HudLook.Pause(ReadStrip(PauseBarRegion), ReadStrip(PauseTabRegion));
            if (t - slowT >= 1.0) { slowT = t; HudInstrument = ReadStrip(HudInstrumentRegion); Results = ReadStrip(ResultsRegion); }
            if (Tick != null) Tick(t);
        }
        if (restartReq) { restartReq = false; TakeMode = "drop"; EndTake(); Watch.Restart(t); return; }
        if (closeReq) { closeReq = false; EndTake(); }
        int ev = Watch.Feed(t, Rings >= MinRings, HasHudText && !SongOver, Paused);
        if (ev == SongWatch.Started)
        {
            EndTake();
            BeginTake(NewPath()); SongOver = false;
            if (SongStart != null) SongStart(t);
        }
        else if (ev != 0 && SongEnd != null) SongEnd(t, ev == SongWatch.Dropped);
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
                LastT = t;
                if (RingRegion != null && RingX != null) UpdateHighway(t);
                if (Watch != null) WatchSongs(t);
                bool on = double.IsNaN(goneSince), after = seen && !on && t - goneSince >= NoHighwayS;
                bool rec = take != null;
                foreach (var r in regions)
                {
                    bool mult = Mult != null && r == Mult.Region, live = Live != null && r.Id == LiveRegion;
                    bool bar = r.Name == "od_bar" && t - barT >= 0.1;
                    if (!rec && !live && !mult && !bar) continue;
                    bool keep = rec && !((r.When == 1 && !on) || (r.When == 2 && !after))
                        && !(r.MaxRecords > 0 && r.Count >= r.MaxRecords) && !(r.Fps > 0 && t - r.Last < 1.0 / r.Fps - 1e-6);
                    // text is recorded only from the game's window, after the song nothing at all is recorded from another one
                    if (keep && (after || r.Name.StartsWith("hud") || r == ResultsRegion || r == PauseTabRegion) && !Ours(r)) keep = false;
                    if (!keep && !live && !mult && !bar) continue;
                    var data = new byte[r.Bytes];
                    ReadRegion(r, data);
                    if (bar) { barT = t; OdBar = BarFill(data, r); }
                    if (live) Live.Feed(t, data, r.X1 - r.X0, r.Rows);
                    if (mult) Mult.Feed(t, data, Rings >= MinRings, Paused);
                    if (!keep) continue;
                    var b = new byte[9 + r.Bytes];
                    b[0] = (byte)r.Id; BitConverter.GetBytes(t).CopyTo(b, 1);
                    Buffer.BlockCopy(data, 0, b, 9, data.Length);
                    r.Last = t; r.Count++;
                    Add(b);
                }
                bool track = OnLanes != null && LanesOn(), save = saveLanes && rec && on && (LanesNow == null || LanesNow());
                if (Lanes != null && (track || save))
                {
                    if (laneBuf == null) laneBuf = new byte[Lanes.Bytes];
                    src.Read(Lanes, laneBuf);
                    if (track) OnLanes(t, laneBuf);
                    if (save)
                    {
                        var b = new byte[9 + Highway.Saved.Bytes];
                        b[0] = (byte)Highway.Saved.Id; BitConverter.GetBytes(t).CopyTo(b, 1);
                        Highway.Pack(laneBuf, b, 9); Add(b);
                    }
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
        if (game != null && n >= MinRings && (!game.Known || !double.IsNaN(goneSince))) game.Find(RingX[RingX.Length / 2], (r.Y0 + r.Y1) / 2);
        if (n >= MinRings) { goneSince = double.NaN; seen = true; }
        else if (double.IsNaN(goneSince)) goneSince = t;
    }

    void WriteLoop(Take t)
    {
        try
        {
            foreach (var rec in t.Queue.GetConsumingEnumerable())
            {
                t.Gz.Write(rec, 0, rec.Length);
                t.BytesIn += rec.Length; BytesIn += rec.Length;
            }
        }
        catch (Exception e) { Errors++; LastError = e.Message; }
        try { t.Gz.Dispose(); t.File.Dispose(); } catch { }
        var done = TakeClosed;
        if (done != null) try { done(t.Path, t.Mode); } catch (Exception e) { Errors++; LastError = e.Message; }
    }

    public void Stop()
    {
        if (!running) return;
        running = false;
        bool joined = capT == null || capT.Join(3000);
        EndTake();
        Thread[] ws; lock (writers) ws = writers.ToArray();
        foreach (var w in ws) w.Join();              // every take is on disk (and its TakeClosed has run)
        // free the desktop duplication and its GPU textures (every --learn take makes a new source; leaked ones made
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

// ------------------------------------------------------------------------------------------------ replay (tests)
// A saved .fcap played back as the screen (overlay --replay: the automatic mode without the game). Every scan record is
// a frame; the other strips show their latest record, or black when that is older than StaleS (a strip that was
// not recorded all the time). RealTime: frames come at their own pace on the caller's clock, else as fast as read.
public class FcapReplay : IScreenSource
{
    readonly byte[] raw; readonly int bodyStart;
    public readonly string HeaderJson;
    readonly Dictionary<int, List<double>> times = new Dictionary<int, List<double>>();
    readonly Dictionary<int, List<int>> offs = new Dictionary<int, List<int>>();
    readonly Dictionary<int, int> size = new Dictionary<int, int>(), cur = new Dictionary<int, int>();
    readonly Dictionary<int, double> stale = new Dictionary<int, double>();
    public readonly List<double[]> Keys = new List<double[]>();     // t, vk, down
    int clockId, frame = -1; double now, shift; Stopwatch clock;
    public bool RealTime; public double StaleS = 1.5, FromS = 0;
    public bool Ended { get { return times.ContainsKey(clockId) && frame >= times[clockId].Count - 1; } }
    public double Duration { get { var t = times[clockId]; return t.Count > 0 ? t[t.Count - 1] - t[0] : 0; } }
    public string Method { get { return "replay"; } }
    public string Diag { get { return ""; } }

    public FcapReplay(string path)
    {
        var ms = new MemoryStream();
        try
        {
            using (var f = File.OpenRead(path)) using (var gz = new GZipStream(f, CompressionMode.Decompress)) gz.CopyTo(ms);
        }
        catch (InvalidDataException) { }             // a capture that was cut off: what came before the cut
        catch (EndOfStreamException) { }
        raw = ms.ToArray();
        int nl = Array.IndexOf(raw, (byte)'\n');
        if (nl < 0) throw new IOException(path + ": no header");
        HeaderJson = Encoding.UTF8.GetString(raw, 0, nl); bodyStart = nl + 1;
    }

    // regs = the regions of the file's header (ids and sizes); clock = the stopwatch RealTime frames are timed on
    public void Init(CapRegion[] regs, Stopwatch sw)
    {
        clock = sw;
        foreach (var r in regs)
        {
            times[r.Id] = new List<double>(); offs[r.Id] = new List<int>(); size[r.Id] = r.Bytes; cur[r.Id] = -1;
            if (r.Name == "scan") clockId = r.Id;
        }
        int pos = bodyStart, n = raw.Length;
        while (pos + 9 <= n)
        {
            int id = raw[pos]; double t = BitConverter.ToDouble(raw, pos + 1); pos += 9;
            if (id == 255) { if (pos + 3 > n) break; Keys.Add(new[] { t, BitConverter.ToUInt16(raw, pos), raw[pos + 2] }); pos += 3; continue; }
            if (id == 254) { if (pos + 2 > n) break; pos += 2 + BitConverter.ToUInt16(raw, pos); continue; }
            if (!size.ContainsKey(id) || pos + size[id] > n) break;
            times[id].Add(t); offs[id].Add(pos); pos += size[id];
        }
        foreach (var kv in times)
        {   // a strip recorded every 2 s (results) is not stale after 1.5 s: 1.5 x its usual period
            var d = new List<double>();
            for (int i = 1; i < kv.Value.Count; i++) d.Add(kv.Value[i] - kv.Value[i - 1]);
            d.Sort();
            stale[kv.Key] = Math.Max(StaleS, d.Count > 0 ? 1.5 * d[d.Count / 2] : 0);
        }
        var ct = times[clockId];
        if (ct.Count == 0) throw new IOException("no scan-row records");
        while (frame + 1 < ct.Count && ct[frame + 1] < FromS) frame++;           // FromS: capture-file time
        shift = RealTime ? clock.Elapsed.TotalSeconds - ct[Math.Min(ct.Count - 1, frame + 1)] : 0;
    }

    // file time -> the time Next() reports (RealTime: on the caller's clock)
    public double Shift { get { return shift; } }

    public bool Next(int timeoutMs, out double t, out int skipped)
    {
        t = 0; skipped = 0;
        var ct = times[clockId];
        if (frame + 1 >= ct.Count) { Thread.Sleep(timeoutMs); return false; }
        double due = ct[frame + 1] + shift;
        if (RealTime)
        {
            double wait = due - clock.Elapsed.TotalSeconds;
            if (wait > timeoutMs / 1000.0) { Thread.Sleep(timeoutMs); return false; }
            if (wait > 0.002) Thread.Sleep((int)(wait * 1000) - 1);
            while (clock.Elapsed.TotalSeconds < due) Thread.SpinWait(50);
        }
        frame++; now = ct[frame]; t = due;
        return true;
    }

    public Action<CapRegion, byte[]> Over;           // tests: our own windows are on the captured screen too
    public void Read(CapRegion r, byte[] dst) { Strip(r, dst); if (Over != null) Over(r, dst); }

    void Strip(CapRegion r, byte[] dst)
    {
        List<double> ts = null;
        int n = Highway.Px * 3, parts = r == Highway.Region && times.TryGetValue(r.Id, out ts) ? size[r.Id] == r.Rows * 5 * n ? 1
            : size[r.Id] == Highway.Saved.Bytes ? 2 : 0 : 0;
        if (parts > 0)
        {   // the file holds only the columns: the tracker's (tofcap.py --lanes before 2026-12-18), or Highway.Saved (their means, the centres)
            Array.Clear(dst, 0, dst.Length); int q = cur[r.Id], w = r.X1 - r.X0;
            while (q + 1 < ts.Count && ts[q + 1] <= now + 1e-9) q++;
            cur[r.Id] = q; if (q < 0 || now - ts[q] > 0.1) return;     // the takes keep them only while the highway is on
            for (int i = 0; i < r.Rows; i++)
            {
                int y = r.Y0 + i * r.Step;
                for (int l = 0; l < 5; l++)
                {
                    int at = offs[r.Id][q] + (i * 5 + l) * (parts == 1 ? n : 6), c = (i * w + (int)Highway.Column(l, y) - 1 - r.X0) * 3;
                    if (parts == 1) { Buffer.BlockCopy(raw, at, dst, c, n); continue; }
                    for (int p = 0; p < Highway.Px; p++) Buffer.BlockCopy(raw, at, dst, c + 3 * p, 3);       // the mean in all Px pixels
                    c = (i * w + Highway.Centre(l, y) - r.X0) * 3;
                    for (int p = 0; p < Highway.Px; p++) Buffer.BlockCopy(raw, at + 3, dst, c + 3 * p, 3);
                }
            }
            return;
        }
        if (!times.TryGetValue(r.Id, out ts) || size[r.Id] != dst.Length) { Array.Clear(dst, 0, dst.Length); return; }
        int k = cur[r.Id];
        while (k + 1 < ts.Count && ts[k + 1] <= now + 1e-9) k++;
        cur[r.Id] = k;
        if (k < 0 || now - ts[k] > stale[r.Id]) { Array.Clear(dst, 0, dst.Length); return; }
        Buffer.BlockCopy(raw, offs[r.Id][k], dst, 0, dst.Length);
    }

    public void Done() { }
    public void Dispose() { }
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
