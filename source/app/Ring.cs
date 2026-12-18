// The multiplier ring at the bottom centre of the HUD (v0.10): misses seen on the screen, not guessed from key presses.
// The same reader as festival_od/video/ring.py (what the game draws and why each limit: see there). C# 5.
// Live: the recorder reads the ring's box from every frame (CapRegion.Box), picks the samples (CapRegion.Points) and
// feeds them here; a take keeps the samples as the region "mult" (one row of packed pixels), a replay feeds them back.
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;

public class MultRing
{
    // geometry and limits (video_config.json, capture region "mult", its "ring" part; defaults as ring.py DEFAULT)
    public class Geo
    {
        public double Cx = 967.5, Cy = 949.5, ArcA = 50, ArcB = 40.5, ArcStart = -5;
        public int[] ArcRadii = { -2, 0, 2 }; public int ArcPoints = 72;
        public double SegA = 68, SegB = 52.5, SegLeft = 235, SegRight = 125; public int SegPoints = 44;
        public double GlowA = 42, GlowB = 34, GlowFrom = 140, GlowTo = 220; public int GlowPoints = 9;
        public int Lit = 40, Gap = 2, ResyncFrames = 30, MaxSegments = 0;
        public double ConfirmS = 0.4, SettleS = 0.6, OffS = 0.1, PauseS = 0.8, AfterS = 0.3;

        // screen pixels x0, y0, x1, y1, ... in ring.py ring_points order: the arc (per angle, the radii in turn), the segment
        // band from left to right, the inner glow. Rounded as Python does (floor(v + 0.5)) so both read the same pixels.
        public int[] Points()
        {
            var p = new List<int>();
            for (int k = 0; k < ArcPoints; k++)
                foreach (int d in ArcRadii)
                    Ellipse(p, ArcA + d, ArcB + d, ArcStart + k * 360.0 / ArcPoints, ArcStart + (k + 1) * 360.0 / ArcPoints, 1);
            Ellipse(p, SegA, SegB, SegLeft, SegRight, SegPoints);
            Ellipse(p, GlowA, GlowB, GlowFrom, GlowTo, GlowPoints);
            return p.ToArray();
        }
        void Ellipse(List<int> p, double ax, double ay, double th0, double th1, int n)
        {
            for (int k = 0; k < n; k++)
            {
                double th = (th0 + (k + 0.5) * (th1 - th0) / n) * (Math.PI / 180.0);
                p.Add((int)Math.Floor(Cx + ax * Math.Sin(th) + 0.5)); p.Add((int)Math.Floor(Cy - ay * Math.Cos(th) + 0.5));
            }
        }
        public int Count { get { return ArcPoints * ArcRadii.Length + SegPoints + GlowPoints; } }
    }

    public class Event
    {
        public string Kind;        // "miss", "level" (one up)
        public double T;           // frame time the ring changed (the recorder's clock: OdOverlay.Clock; a replay: its file time + shift)
        public int Level, Steps;   // miss: multiplier and tenths of the arc before; level: after
        public int Fc = -1;        // miss: the glow before it (1 = orange, the run had no miss yet: this is the first one)
        public override string ToString()
        {
            return Kind == "miss" ? string.Format(CultureInfo.InvariantCulture, "Ring: miss at {0}x (fill {1:0.0}){2}", Level, Steps / 10.0, Fc == 1 ? " - the first one" : "")
                : string.Format(CultureInfo.InvariantCulture, "Ring: {0} {1}x {2}/10", Kind, Level, Steps);
        }
    }

    public readonly Geo G;
    public readonly CapRegion Region;                       // the packed samples (header: y0 0, y1 1, x0 0, x1 = samples)
    public Action<Event> OnEvent;                           // on the capture thread
    public readonly ConcurrentQueue<Event> Misses = new ConcurrentQueue<Event>();   // every miss (the overlay takes them out)
    public volatile int Level = 1, Steps, Fc = -1;          // the latest settled reading; Fc: 1 orange, 0 purple, -1 not known
    public int Segments;                                    // 5 (up to 6x) or 3 (up to 4x); 0 = not known yet (read as 5)
    public int MissCount, LevelUps;

    int prog, last = -1, run, candProg, candFrames, zeros, thirds;
    Event cand; double freeze = -1e9, onSince = double.NaN, offSince = double.NaN;

    public MultRing(Geo g, CapRegion region) { G = g; Region = region; Segments = g.MaxSegments; }

    public int MaxSegments { get { return Segments > 0 ? Segments : 5; } }

    static double PyRound(double v) { return Math.Round(v, MidpointRounding.ToEven); }     // Python's round()

    // one frame's samples (BGR, Points order) -> fill 0..1, lit share of the segments 0..1, glow
    public void Read(byte[] px, out double fill, out double seg, out int fc)
    {
        int na = G.ArcPoints, nr = G.ArcRadii.Length, k = 0;
        var arc = new bool[na];
        for (int i = 0; i < na; i++)
        {
            int sum = 0;
            for (int j = 0; j < nr; j++, k += 3) sum += Score(px, k);
            arc[i] = sum > G.Lit * nr;                     // mean > lit
        }
        var sg = new bool[G.SegPoints];
        for (int i = 0; i < G.SegPoints; i++, k += 3) sg[i] = Score(px, k) > G.Lit;
        double b = 0, r = 0;
        for (int i = 0; i < G.GlowPoints; i++, k += 3) { b += px[k]; r += px[k + 2]; }
        b /= G.GlowPoints; r /= G.GlowPoints;
        fc = r > b + 40 && r > 120 ? 1 : b > r + 30 && b > 120 ? 0 : -1;
        fill = RunOf(arc) / (double)na; seg = RunOf(sg) / (double)G.SegPoints;
    }
    // lit = cyan (normal), gold (Overdrive: the arc and the segments turn gold) or white (the flash when an Overdrive ends);
    // the same as ring.py read()
    public const int White = 110;
    static int Score(byte[] px, int k)
    {
        int b = px[k], g = px[k + 1], r = px[k + 2];
        return Math.Max(Math.Max(Math.Min(b, g) - r, Math.Min(g, r) - b), Math.Min(b, Math.Min(g, r)) - White);
    }
    int RunOf(bool[] lit)
    {
        int n = 0, miss = 0;
        for (int i = 0; i < lit.Length; i++)
        {
            if (lit[i]) { n = i + 1; miss = 0; }
            else if (++miss > G.Gap) break;
        }
        return n;
    }

    int Progress(double fill, double seg, out int level)
    {
        int n = MaxSegments;
        if (Segments == 0 && seg > 0.05 && seg < 0.95)
        {
            double d3 = Math.Abs(seg * 3 - PyRound(seg * 3)) / 3, d5 = Math.Abs(seg * 5 - PyRound(seg * 5)) / 5;
            if (d3 < 0.04 && d5 > 0.06) { n = 3; if (++thirds >= 10) Segments = 3; }
        }
        int lit = Math.Min(n, (int)PyRound(seg * n));
        int steps = lit == n ? 0 : Math.Max(0, Math.Min(9, (int)PyRound(fill * 10 - 0.25)));
        level = lit + 1;
        return lit * 10 + steps;
    }

    void Set(int p) { prog = p; Level = p / 10 + 1; Steps = p % 10; }

    void Emit(Event e)
    {
        if (e.Kind == "miss") { MissCount++; Misses.Enqueue(e); } else LevelUps++;
        var h = OnEvent; if (h != null) h(e);
    }

    // t = the frame's time; highway = the hit-line rings are visible; paused = the pause menu is open
    public void Feed(double t, byte[] px, bool highway, bool paused)
    {
        if (!highway)
        {
            if (double.IsNaN(offSince)) offSince = t;
            if (paused && cand != null && zeros >= 2) { var c = cand; cand = null; Emit(c); }   // missed, then Esc
            if (t - offSince >= G.OffS) onSince = double.NaN;
            if (cand != null && t - offSince >= G.PauseS) { Set(candProg); cand = null; freeze = -1e9; }   // the HUD faded out with the highway
            return;
        }
        offSince = double.NaN;
        if (double.IsNaN(onSince)) onSince = t;
        double fill, seg; int fc, level;
        Read(px, out fill, out seg, out fc);
        int p = Progress(fill, seg, out level);
        run = p == last ? run + 1 : 1; last = p;
        if (cand != null && zeros >= 2 && t - cand.T >= G.ConfirmS) { var c = cand; cand = null; Emit(c); }
        if (t < freeze) return;                             // after a miss the big "1x" zooms in over the ring
        if (cand != null && zeros < 2)
        {
            candFrames++;
            if (p <= 1) zeros++;
            if (zeros >= 2) { Set(0); freeze = cand.T + G.AfterS; }   // two empty frames of the first three
            else if (candFrames >= 3) cand = null;          // a level-up's animation, a flash
            return;
        }
        if (cand == null && t - onSince >= G.SettleS && p <= 1 && (p == 0 ? prog >= 1 : prog >= 3))
        {
            cand = new Event { Kind = "miss", T = t, Level = Level, Steps = Steps, Fc = Fc };
            candProg = prog; candFrames = 1; zeros = 1;
            return;
        }
        if (run >= 2 && p > prog)
        {
            for (int lv = Level + 1; lv <= level; lv++) Emit(new Event { Kind = "level", T = t, Level = lv, Steps = p % 10 });
            Set(p);
        }
        else if (run >= G.ResyncFrames && p < prog && cand == null) Set(p);     // read lower for long: a miss not seen as one
        if (fc >= 0 && run >= 2) Fc = fc;
    }
}
