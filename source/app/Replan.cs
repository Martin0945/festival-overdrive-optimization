using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

// Re-planning during a song (v0.10): a port of festival_od/optimizer.py (the DP with its start State) and of
// overlay_activations in __main__.py, from the `chart` section of an overlay*.json. It must stay equal to the Python:
// FestivalOD.exe --replan-test PATH prints the plans of the same states as `python -m festival_od.replan_check PATH`.
public class Replan
{
    const double EPS = 1e-6;

    // one activation, as __main__.py writes it into "activations": seconds on the overlay clock (from the first note)
    public class Activation
    {
        public double Target, Lo, Hi, End, Spb;           // rounded like the JSON (4 digits, spb 5)
        public int Gain;
        public double PrevT = double.NaN, NextT = double.NaN, LastT = double.NaN;   // NaN = none (prev/next null)
        public int[] PrevLanes, NextLanes, LastLanes;
        public bool Hold;
        public double StartBeat, EndBeat, Bar, GainExact; public string Kind = "";   // the optimizer's own values
    }

    public class Result
    {
        public double Score, Base, Running;               // Score = Base + Running + the gains (presses on time)
        public List<Activation> Acts = new List<Activation>();
        // the same as the JSON's "activations" (Dictionary per activation, lanes as object[]): SongPlan.SetActs reads it
        public object[] Activations { get { var r = new object[Acts.Count]; for (int i = 0; i < r.Length; i++) r[i] = ActJson(Acts[i]); return r; } }
    }

    // ---------------------------------------------------------------- the chart section
    public double T0;                                     // seconds of the first note (the overlay clock's 0)
    public string Variant = "best";                       // best / safe / robust
    public double RobustS, Horizon = double.NaN;
    double[] beat, len; int[][] lanes; double[] tempoBeat, tempoBpm;
    int phraseCount;
    int maxMult, streakPer; bool chordSep;
    double factor, notePts, susPerBeat, tickBeats, minSus, fill, minAct, fullBar, maxBar;
    double[] spotA, spotB; string[] spotKind;            // safe spots, null = not the safe plan
    int[] compPhrase; double[] compBeat;                  // every non-empty phrase: index, beat of its last note
    int k;

    public int NoteCount { get { return beat.Length; } }
    public int PhraseCount { get { return phraseCount; } }

    static double D(object o) { return Convert.ToDouble(o, CultureInfo.InvariantCulture); }
    static object[] A(object o) { return o as object[] ?? new object[0]; }

    // an overlay*.json file -> its chart section (null when it has none: written before v0.10)
    public static Replan FromFile(string file)
    {
        var ser = new JavaScriptSerializer(); ser.MaxJsonLength = int.MaxValue;
        var d = (Dictionary<string, object>)ser.DeserializeObject(File.ReadAllText(file, Encoding.UTF8));
        object c;
        return d.TryGetValue("chart", out c) && c is Dictionary<string, object> ? FromJson((Dictionary<string, object>)c) : null;
    }

    public static Replan FromJson(Dictionary<string, object> c)
    {
        var r = new Replan();
        r.T0 = D(c["t0"]);
        var tempos = A(c["tempos"]);
        r.tempoBeat = new double[tempos.Length]; r.tempoBpm = new double[tempos.Length];
        for (int i = 0; i < tempos.Length; i++) { var t = A(tempos[i]); r.tempoBeat[i] = D(t[0]); r.tempoBpm[i] = D(t[1]); }
        var notes = A(c["notes"]);
        r.beat = new double[notes.Length]; r.len = new double[notes.Length]; r.lanes = new int[notes.Length][];
        for (int i = 0; i < notes.Length; i++)
        {
            var n = A(notes[i]); r.beat[i] = D(n[0]); r.len[i] = D(n[1]);
            var l = A(n[2]); r.lanes[i] = new int[l.Length];
            for (int j = 0; j < l.Length; j++) r.lanes[i][j] = Convert.ToInt32(l[j], CultureInfo.InvariantCulture);
        }
        var phrases = A(c["phrases"]);
        r.phraseCount = phrases.Length;
        var cp = new List<int>(); var cb = new List<double>();
        for (int i = 0; i < phrases.Length; i++)          // as optimizer.phrase_completions
        {
            var p = A(phrases[i]);
            int lo = BisectLeft(r.beat, D(p[0]) - EPS), hi = BisectLeft(r.beat, D(p[1]) - EPS);
            if (hi > lo) { cp.Add(i); cb.Add(r.beat[hi - 1]); }
        }
        r.compPhrase = cp.ToArray(); r.compBeat = cb.ToArray();
        var ru = (Dictionary<string, object>)c["rules"];
        r.maxMult = Convert.ToInt32(ru["max_multiplier"]); r.streakPer = Convert.ToInt32(ru["streak_per_level"]);
        r.factor = D(ru["overdrive_factor"]); r.notePts = D(ru["note_points"]); r.susPerBeat = D(ru["sustain_points_per_beat"]);
        r.tickBeats = D(ru["sustain_tick_beats"]); r.minSus = D(ru["min_sustain_beats"]); r.fill = D(ru["phrase_fill"]);
        r.minAct = D(ru["min_activation"]); r.fullBar = D(ru["full_bar_beats"]); r.maxBar = D(ru["max_bar"]);
        r.chordSep = Convert.ToBoolean(ru["chord_notes_separate"]);
        object o;
        if (c.TryGetValue("horizon", out o) && o != null) r.Horizon = D(o);
        if (c.TryGetValue("variant", out o) && o != null) r.Variant = o.ToString();
        if (c.TryGetValue("robust_s", out o) && o != null) r.RobustS = D(o);
        if (c.TryGetValue("safe", out o) && o != null)
        {
            var s = A(o);
            r.spotA = new double[s.Length]; r.spotB = new double[s.Length]; r.spotKind = new string[s.Length];
            for (int i = 0; i < s.Length; i++) { var x = A(s[i]); r.spotA[i] = D(x[0]); r.spotB[i] = D(x[1]); r.spotKind[i] = x[2].ToString(); }
        }
        r.k = Math.Max(1, (int)Math.Ceiling(r.minAct / r.fill - 1e-9));
        return r;
    }

    // ---------------------------------------------------------------- time
    public double BpmAt(double b)
    {
        double bpm = tempoBpm[0];
        for (int i = 0; i < tempoBeat.Length; i++) if (tempoBeat[i] <= b) bpm = tempoBpm[i];
        return bpm;
    }

    public double SecondsAt(double b)                     // from the song's start (not the overlay clock)
    {
        double t = 0.0;
        for (int i = 0; i < tempoBeat.Length; i++)
        {
            if (b <= tempoBeat[i]) break;
            double nxt = i + 1 < tempoBeat.Length ? tempoBeat[i + 1] : double.PositiveInfinity;
            t += (Math.Min(b, nxt) - tempoBeat[i]) * 60.0 / tempoBpm[i];
        }
        return t;
    }

    public double BeatAt(double t)                         // inverse of SecondsAt (optimizer._beat_of)
    {
        for (int i = 0; i < tempoBeat.Length; i++)
            if (i + 1 == tempoBeat.Length || t <= SecondsAt(tempoBeat[i + 1]))
                return tempoBeat[i] + (t - SecondsAt(tempoBeat[i])) * tempoBpm[i] / 60.0;
        return 0.0;
    }

    public double ClockToBeat(double sec) { return BeatAt(T0 + sec); }    // overlay clock -> beat
    public double BeatToClock(double b) { return SecondsAt(b) - T0; }

    // ---------------------------------------------------------------- planning
    // The plan of the rest of the song from its state now (seconds on the overlay clock): bar = Overdrive bar held now
    // (0..1), streak = notes in the current streak (0 after a miss; every note of a chord counts), lostPhrases = indices
    // of phrases (as in the JSON's "phrases") that will not complete, activeUntilSec = where the running activation ends
    // without more phrases (NaN = none running; bar is ignored then). Notes before now are not scored.
    public Result Solve(double nowSec, double bar, int streak, ICollection<int> lostPhrases, double activeUntilSec)
    {
        var s = new Solver(this, true, ClockToBeat(nowSec), bar, streak, lostPhrases,
            double.IsNaN(activeUntilSec) ? double.NaN : ClockToBeat(activeUntilSec));
        return s.Plan();
    }

    // the plan of the whole song played perfectly (the "activations" of the file)
    public Result Solve() { return new Solver(this, false, 0, 0, 0, null, double.NaN).Plan(); }

    struct Choice { public double T, Bar, End, Gain; public int Nj; }

    class Solver
    {
        readonly Replan R;
        readonly bool has; readonly double sBeat;
        double[] pt, times, prefix;
        double baseScore, extra, running; int j0; bool start;
        readonly bool robust;

        public Solver(Replan r, bool hasState, double beat0, double bar, int streak, ICollection<int> lost, double activeUntil)
        {
            R = r; has = hasState; sBeat = beat0; robust = r.RobustS != 0.0;
            var p = new List<double>();
            for (int i = 0; i < r.compBeat.Length; i++)
                if (!has || ((lost == null || !lost.Contains(r.compPhrase[i])) && r.compBeat[i] >= beat0)) p.Add(r.compBeat[i]);
            pt = p.ToArray();
            BuildEvents(has ? streak : 0);
            if (has)
            {
                if (!double.IsNaN(activeUntil))
                {
                    double end = Extend(0, activeUntil, out lostDummy);
                    j0 = BisectLeft(pt, end);
                    running = (R.factor - 1.0) * Math.Max(0.0, Range(beat0, end));
                }
                else extra = Math.Min(R.maxBar, Math.Max(0.0, bar));
            }
        }
        double lostDummy;

        void BuildEvents(int streak)
        {
            var t = new List<double>(); var v = new List<double>();
            for (int i = 0; i < R.beat.Length; i++)
            {
                double b = R.beat[i], ln = R.len[i];
                if (has && b < sBeat) continue;                       // already played (or missed)
                int size = R.chordSep ? Math.Max(1, R.lanes[i].Length) : 1;
                int mult = Math.Min(R.maxMult, 1 + streak / R.streakPer);
                streak += size;
                t.Add(b); v.Add(R.notePts * mult * size);
                if (ln >= R.minSus && R.susPerBeat > 0)
                {
                    double tick = R.tickBeats; int kk = 1;
                    while (kk * tick <= ln + 1e-9) { t.Add(b + kk * tick); v.Add(R.susPerBeat * tick * mult * size); kk++; }
                    double rem = ln - (kk - 1) * tick;
                    if (rem > 1e-9) { t.Add(b + ln); v.Add(R.susPerBeat * rem * mult * size); }
                }
            }
            var idx = new int[t.Count];
            for (int i = 0; i < idx.Length; i++) idx[i] = i;
            Array.Sort(idx, (x, y) => { int c = t[x].CompareTo(t[y]); return c != 0 ? c : v[x].CompareTo(v[y]); });
            times = new double[idx.Length]; prefix = new double[idx.Length + 1];
            for (int i = 0; i < idx.Length; i++) { times[i] = t[idx[i]]; prefix[i + 1] = prefix[i] + v[idx[i]]; }
            baseScore = prefix[idx.Length];
        }

        public double Range(double a, double b) { return prefix[BisectLeft(times, b)] - prefix[BisectLeft(times, a)]; }

        double Extra(int j) { return start && j == j0 ? extra : 0.0; }

        double Bar(int j, double t)
        {
            int c = BisectRight(pt, t);
            return Math.Min(R.maxBar, Extra(j) + (c - j) * R.fill);
        }

        public double EndLost(double t, double bar, out double lost) { return Extend(BisectRight(pt, t), t + bar * R.fullBar, out lost); }

        double Extend(int i, double end, out double lost)
        {
            double L = R.fullBar, cap = R.maxBar, fill = R.fill;
            lost = 0.0;
            while (i < pt.Length && pt[i] < end)
            {
                double s = pt[i];
                lost += Math.Max(0.0, end - s + fill * L - cap * L);
                end = s + Math.Min(end - s + fill * L, cap * L);
                i++;
            }
            return end;
        }

        public double End(double t, double bar) { double l; return EndLost(t, bar, out l); }

        bool Wastes(int j, double t)
        {
            if (Extra(j) + (BisectRight(pt, t) - j) * R.fill > R.maxBar + 1e-9) return true;
            double lost; EndLost(t, Bar(j, t), out lost);
            return lost > 1e-6;
        }

        void Window(int j, double t, out double bar, out double end, out double gain)
        {
            bar = Bar(j, t);
            end = End(t, bar);
            gain = (R.factor - 1.0) * Range(t, end);
        }

        int Need(int j, double level, int phrases)
        {
            double e = Extra(j);
            return e == 0.0 ? phrases : Math.Max(0, (int)Math.Ceiling((level - e) / R.fill - 1e-9));
        }

        double TMin(int j)                                  // NaN = never
        {
            int need = Need(j, R.minAct, R.k);
            if (need == 0) return sBeat - EPS;
            int idx = j + need - 1;
            return idx < pt.Length ? pt[idx] + 2 * EPS : double.NaN;
        }

        double Delta(double t) { return R.RobustS * R.BpmAt(t) / 60.0; }

        List<double> Candidates(int j, double tMin)
        {
            var cands = new HashSet<double> { R9(tMin) };
            double limit = !double.IsNaN(R.Horizon) ? tMin + R.Horizon : double.PositiveInfinity;
            double b_, eMin, g_; Window(j, tMin, out b_, out eMin, out g_);
            var on = R.beat;
            for (int i = BisectLeft(on, tMin); i < on.Length; i++)
            {
                double o = on[i];
                if (o > limit) break;
                if (o - EPS >= tMin) cands.Add(R9(o - EPS));
                if (o > tMin && eMin <= o)                  // end-aligned: smallest t with end(t) > o
                {
                    double lo = tMin, hi = o;
                    for (int it = 0; it < 40; it++)
                    {
                        double mid = (lo + hi) / 2;
                        if (End(mid, Bar(j, mid)) > o) hi = mid; else lo = mid;
                    }
                    cands.Add(R9(hi));
                    if (robust) cands.Add(R9(hi + Delta(hi) + 1e-6));
                }
            }
            if (robust)
            {
                cands.Add(R9(tMin + Delta(tMin)));
                cands.RemoveWhere(c => !(c - Delta(c) >= tMin - 1e-9));
            }
            if (R.spotA == null) return Sorted(cands);
            var res = new HashSet<double>();
            for (int s = 0; s < R.spotA.Length; s++)
            {
                double a = R.spotA[s], b = R.spotB[s];
                if (b < tMin || a > limit) continue;
                a = Math.Max(a, tMin);
                res.Add(R9(a)); res.Add(R9(b));
                foreach (var c in cands) if (a <= c && c <= b) res.Add(c);
            }
            res.RemoveWhere(c => Wastes(j, c));
            double f0, f1;
            if (FullSpan(j, tMin, out f0, out f1))
            {
                bool any = false;
                foreach (var c in res) if (f0 <= c && c < f1) { any = true; break; }
                if (!any)
                {
                    var span = new List<double>(); var keep = new List<double>();
                    foreach (var c in cands) if (f0 <= c && c < f1) { span.Add(c); if (!Wastes(j, c)) keep.Add(c); }
                    foreach (var c in keep.Count > 0 ? keep : span) res.Add(c);
                }
            }
            if (robust) res.RemoveWhere(c => !(c - Delta(c) >= tMin - 1e-9));
            return Sorted(res);
        }

        bool FullSpan(int j, double tMin, out double from, out double to)
        {
            from = to = 0;
            int need = Need(j, R.maxBar, (int)Math.Round(R.maxBar / R.fill));
            if (need == 0)
            {
                if (j >= pt.Length) return false;
                from = tMin; to = pt[j]; return true;
            }
            int i = j + need - 1;
            if (i + 1 >= pt.Length) return false;
            from = Math.Max(tMin, pt[i]); to = pt[i + 1]; return true;
        }

        string KindAt(double t)
        {
            if (R.spotA == null) return "";
            for (int s = 0; s < R.spotA.Length; s++) if (R.spotA[s] - 1e-6 <= t && t <= R.spotB[s] + 1e-6) return R.spotKind[s];
            return "full";
        }

        // worst case of presses off by up to RobustS (optimizer._shifted): min over the shifts of gain + f[next state]
        double WorstShifted(int j, double t, double[] f)
        {
            double d = R.RobustS * R.BpmAt(t) / 60.0;
            var on = R.beat;
            int i = BisectLeft(on, t);
            bool onNote = i < on.Length && Math.Abs(on[i] - EPS - t) < 1e-7;
            double b_, end0, g_; Window(j, t, out b_, out end0, out g_);
            var shifts = new List<double> { -d, 0.0, d };
            for (int e = BisectLeft(times, end0 - d), e1 = BisectRight(times, end0 + d); e < e1; e++) shifts.Add(times[e] - end0);
            if (!onNote)
                for (int e = BisectRight(times, t - d), e1 = BisectRight(times, t + d); e < e1; e++) shifts.Add(times[e] - t + 1e-9);
            double worst = double.PositiveInfinity;
            foreach (var s in shifts)
            {
                if (!(Math.Abs(s) <= d + 1e-12)) continue;
                double ts = t + s, bar = Bar(j, ts), v;
                if (bar < R.minAct - 1e-9) v = 0.0 + f[j];      // pressed before the bar was charged: nothing happens
                else
                {
                    double end = End(ts, bar);
                    v = (R.factor - 1.0) * Math.Max(0.0, Range(onNote ? t : ts, end)) + f[BisectLeft(pt, end)];
                }
                if (v < worst) worst = v;
            }
            return worst;
        }

        double SolveState(int j, double[] f, out Choice? arg)
        {
            arg = null;
            double tMin = TMin(j);
            if (double.IsNaN(tMin)) return 0.0;
            double best0 = 0.0, best1 = 0.0;
            foreach (double t in Candidates(j, tMin))
            {
                double bar, end, gain; Window(j, t, out bar, out end, out gain);
                int nj = BisectLeft(pt, end);
                double val = gain + f[nj], v0, v1;
                if (robust) { v0 = WorstShifted(j, t, f); v1 = val; }     // worst case; on a tie the higher nominal gain
                else { v0 = val; v1 = 0.0; }
                if (v0 > best0 + 1e-9 || (Math.Abs(v0 - best0) <= 1e-9 && v1 > best1 + 1e-9))
                {
                    best0 = v0; best1 = v1;
                    arg = new Choice { T = t, Bar = bar, End = end, Gain = gain, Nj = nj };
                }
            }
            return best0;
        }

        public Result Plan()
        {
            int n = pt.Length;
            var f = new double[n + 1];
            var choice = new Choice?[n + 1];
            for (int j = n - 1; j >= j0; j--) { Choice? c; f[j] = SolveState(j, f, out c); choice[j] = c; }
            Choice? cur;
            if (extra > 0.0)                                  // the start state holds a bar of its own
            {
                start = true;
                try { SolveState(j0, f, out cur); } finally { start = false; }
            }
            else cur = choice[j0];
            var res = new Result { Base = baseScore, Running = running };
            double sum = 0.0;
            while (cur.HasValue)
            {
                var c = cur.Value;
                if (c.Gain > 0)
                {
                    res.Acts.Add(R.Cue(this, c.T, c.End, c.Bar, c.Gain, KindAt(c.T)));
                    sum += c.Gain;
                }
                cur = choice[c.Nj];
            }
            res.Score = baseScore + running + sum;
            return res;
        }
    }

    // ---------------------------------------------------------------- the overlay's form (__main__.overlay_activations)
    Activation Cue(Solver opt, double start, double end, double bar, double gainX, string kind)
    {
        int n = beat.Length;
        int i = -1;
        for (int q = 0; q < n; q++) if (beat[q] <= start + 1e-6) i = q;           // last note at/before the start
        int nxt = i < 0 || beat[i] < start - 1e-6 ? i + 1 : i;                   // first note inside the window
        int prv = nxt - 1;
        double loB = prv >= 0 ? beat[prv] + 1e-3 : start;
        double hiB = nxt < n ? beat[nxt] - 1e-3 : start;
        bool hold = kind == "hold";
        int held = -1;
        if (hold)            // stay inside the held note named on screen (the latest hold that contains the start)
        {
            for (int q = n - 1; q >= 0; q--) if (len[q] > 0 && beat[q] < start && start <= beat[q] + len[q]) { held = q; break; }
            for (int s = 0; s < spotA.Length; s++)
                if (spotKind[s] == "hold" && spotA[s] - 1e-6 <= start && start <= spotB[s] + 1e-6) { loB = spotA[s]; hiB = spotB[s]; break; }
            loB = Math.Max(loB, beat[held]); hiB = Math.Min(hiB, beat[held] + len[held]);
        }
        double lo = double.NaN, hi = double.NaN;
        const int steps = 200;
        for (int q = 0; q <= steps; q++)
        {
            double t = loB + (hiB - loB) * q / steps;
            double gain = (factor - 1.0) * opt.Range(t, opt.End(t, bar));
            if (gain >= gainX - 1.0)
            {
                if (double.IsNaN(lo) || t < lo) lo = t;
                if (double.IsNaN(hi) || t > hi) hi = t;
            }
        }
        if (double.IsNaN(lo)) lo = hi = start;
        int last = 0;
        for (int q = 0; q < n; q++) if (beat[q] < end) last = q;
        double target = (lo + hi) / 2;
        double cue = hold ? target : nxt < n ? beat[nxt] : start;
        var a = new Activation
        {
            Target = Sec(target), Lo = Sec(lo), Hi = Sec(hi), Gain = (int)Math.Round(gainX), End = Sec(end),
            LastT = Sec(beat[last]), LastLanes = lanes[last], Hold = hold,
            Spb = Math.Round(SecondsAt(cue) - SecondsAt(cue - 1.0), 5),
            StartBeat = start, EndBeat = end, Bar = bar, GainExact = gainX, Kind = kind
        };
        if (prv >= 0) { a.PrevT = Sec(beat[prv]); a.PrevLanes = lanes[prv]; }
        if (hold) { a.NextT = Sec(target); a.NextLanes = lanes[held]; }
        else if (nxt < n) { a.NextT = Sec(beat[nxt]); a.NextLanes = lanes[nxt]; }
        return a;
    }

    double Sec(double b) { return Math.Round(SecondsAt(b) - T0, 4); }

    // ---------------------------------------------------------------- helpers
    static double R9(double x) { return Math.Round(x, 9); }

    static List<double> Sorted(HashSet<double> s) { var l = new List<double>(s); l.Sort(); return l; }

    static int BisectLeft(double[] a, double x)
    {
        int lo = 0, hi = a.Length;
        while (lo < hi) { int mid = (lo + hi) / 2; if (a[mid] < x) lo = mid + 1; else hi = mid; }
        return lo;
    }

    static int BisectRight(double[] a, double x)
    {
        int lo = 0, hi = a.Length;
        while (lo < hi) { int mid = (lo + hi) / 2; if (x < a[mid]) hi = mid; else lo = mid + 1; }
        return lo;
    }

    // ---------------------------------------------------------------- test (--replan-test), as festival_od.replan_check
    public class Lcg
    {
        long x;
        public Lcg(long seed) { x = seed & 0x7FFFFFFF; }
        public double U() { x = (x * 1103515245 + 12345) & 0x7FFFFFFF; return x / 2147483648.0; }
    }

    static object[] Boxed(int[] lanes) { var r = new object[lanes.Length]; for (int i = 0; i < r.Length; i++) r[i] = lanes[i]; return r; }

    public static Dictionary<string, object> ActJson(Activation a)
    {
        var d = new Dictionary<string, object>();
        d["target"] = a.Target; d["lo"] = a.Lo; d["hi"] = a.Hi; d["gain"] = a.Gain;
        d["prev"] = double.IsNaN(a.PrevT) ? null : new object[] { a.PrevT, Boxed(a.PrevLanes) };
        d["next"] = double.IsNaN(a.NextT) ? null : new object[] { a.NextT, Boxed(a.NextLanes) };
        d["last"] = new object[] { a.LastT, Boxed(a.LastLanes) }; d["end"] = a.End; d["spb"] = a.Spb;
        if (a.Hold) d["hold"] = true;
        return d;
    }

    // one JSON line per plan: the flawless one (i = -1) and `states` random states
    public static int Test(string path, int states, Action<string> print)
    {
        var files = new List<string>();
        if (Directory.Exists(path))
        {
            foreach (var f in new[] { "overlay.json", "overlay_safe.json", "overlay_robust.json" })
                if (File.Exists(Path.Combine(path, f))) files.Add(Path.Combine(path, f));
        }
        else files.Add(path);
        var ser = new JavaScriptSerializer(); ser.MaxJsonLength = int.MaxValue;
        foreach (var file in files)
        {
            string name = Path.GetFileName(file);
            var r = FromFile(file);
            if (r == null) { print(ser.Serialize(new Dictionary<string, object> { { "file", name }, { "error", "no chart section" } })); continue; }
            var watch = System.Diagnostics.Stopwatch.StartNew(); double slowest = 0;
            Action<int, object, Result> line = (i, st, res) =>
            {
                var acts = new List<object>();
                foreach (var a in res.Acts) acts.Add(ActJson(a));
                var d = new Dictionary<string, object>();
                d["file"] = name; d["i"] = i; d["state"] = st; d["score"] = res.Score; d["base"] = res.Base; d["running"] = res.Running; d["acts"] = acts;
                print(ser.Serialize(d));
            };
            line(-1, null, r.Solve());
            var g = new Lcg(1);
            double lastS = r.BeatToClock(r.beat[r.beat.Length - 1]);
            for (int i = 0; i < states; i++)
            {
                double now = g.U() * lastS;
                double u = g.U();
                int streak = u < 0.3 ? 0 : (int)Math.Floor(u * 200);
                u = g.U();
                double bar = u < 0.4 ? 0.0 : u < 0.8 ? Math.Floor((u - 0.4) * 12.5) * 0.25 : Math.Floor(u * 100) / 100;
                var lost = new List<int>();
                for (int p = 0; p < r.phraseCount; p++) if (g.U() < 0.15) lost.Add(p);
                u = g.U(); double w = g.U();
                double active = u < 0.25 ? now + w * 10.0 : double.NaN;
                var t0 = watch.Elapsed.TotalMilliseconds;
                var res = r.Solve(now, bar, streak, new HashSet<int>(lost), active);
                slowest = Math.Max(slowest, watch.Elapsed.TotalMilliseconds - t0);
                line(i, new object[] { now, bar, streak, lost.ToArray(), double.IsNaN(active) ? (object)null : active }, res);
            }
            Log.Line(string.Format(CultureInfo.InvariantCulture, "# {0}: {1} plans in {2:F0} ms, the slowest {3:F1} ms",
                name, states + 1, watch.Elapsed.TotalMilliseconds, slowest));
        }
        return 0;
    }
}
