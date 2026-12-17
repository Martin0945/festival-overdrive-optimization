import os, random, struct, tempfile, unittest
from bisect import bisect_left

from festival_od.model import Chart, Note, Rules, EPS
from festival_od.optimizer import Optimizer
from festival_od.parsers import midi_to_chart, chart_file_to_chart


def simple_rules(**kw):
    base = dict(max_multiplier=1, note_points=1.0, phrase_fill=1.0, min_activation=1.0, full_bar_beats=4.0,
                overdrive_factor=2.0)
    base.update(kw)
    return Rules(**base)


class HandChecked(unittest.TestCase):
    def test_waiting_for_the_dense_part(self):
        beats = [0, 1, 2, 3, 10, 11, 12, 13]
        chart = Chart([Note(b) for b in beats], [(0, 2)])
        res = Optimizer(chart, simple_rules()).solve()
        self.assertAlmostEqual(res.base_score, 8)
        self.assertAlmostEqual(res.optimal_score, 8 + 4)    # wait for the dense part
        self.assertEqual(len(res.activations), 1)
        self.assertAlmostEqual(res.activations[0].start, 10, places=3)

    def test_phrase_extends_window(self):
        # second phrase completes inside the window, extending it by a full bar
        notes = [Note(b) for b in [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]]
        chart = Chart(notes, [(0, 1), (3, 4)])
        res = Optimizer(chart, simple_rules(max_bar=2.0)).solve()
        a = res.activations[0]
        self.assertGreater(a.end - a.start, 4.0)

    def test_safe_plan_uses_holds_and_pauses(self):
        from festival_od.optimizer import safe_spots
        # 120 BPM (0.5 s per beat): dense notes, a hold at beat 8 (4 beats), dense notes, a pause, dense notes
        beats = [0, 1, 2, 3, 4, 5, 6, 7] + [12, 12.5, 13, 13.5] + [20, 20.5, 21, 21.5, 22]
        notes = [Note(b) for b in beats] + [Note(8, 4.0)]
        chart = Chart(notes, [(0, 2)], [(0.0, 120.0)])
        spots = safe_spots(chart, pause_s=1.0, margin_s=0.2)
        self.assertIn(("pause", 20 - EPS), [(k, a) for a, b, k in spots])
        self.assertTrue(any(k == "hold" and a >= 8.4 - 1e-6 and b <= 11.6 + 1e-6 for a, b, k in spots))
        rules = simple_rules(sustain_points_per_beat=0.5)
        best = Optimizer(chart, rules).solve()
        safe = Optimizer(chart, rules, safe=spots).solve()
        self.assertLessEqual(safe.optimal_score, best.optimal_score + 1e-9)
        self.assertTrue(safe.activations)
        for x in safe.activations:
            self.assertIn(x.kind, ("hold", "pause"))
            self.assertTrue(any(a - 1e-6 <= x.start <= b + 1e-6 for a, b, k in spots))

    def test_instrument_overrides_from_config(self):
        cfg = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config.json")
        vocals, lead = Rules.load(cfg), Rules.load(cfg, "Lead")
        self.assertEqual((vocals.max_multiplier, lead.max_multiplier), (6, 4))
        self.assertLess(lead.sustain_points_per_beat, vocals.sustain_points_per_beat)
        self.assertEqual(Rules.load(cfg, "Tap Vocals").note_points, vocals.note_points)

    def test_robust_plan_keeps_a_note_at_the_window_end(self):
        # 120 BPM, 50 ms = 0.1 beat, window 4 beats. Spot A: notes 2, 3, 4 and a 3-note chord at 5.97, which only
        # just fits into a window started on note 2; spot B: 5 single notes with room to spare.
        notes = [Note(0), Note(2), Note(3), Note(4), Note(5.97, 0.0, (0, 1, 2))]
        notes += [Note(b) for b in (20, 20.5, 21, 21.5, 22)]
        chart = Chart(notes, [(0, 0.5)], [(0.0, 120.0)])
        rules = simple_rules(full_bar_beats=4.0)
        opt = Optimizer(chart, rules)
        best = opt.solve()
        robust = Optimizer(chart, rules, robust_s=0.05).solve()
        self.assertAlmostEqual(best.optimal_score - best.base_score, 6)
        self.assertLess(opt.worst_score(best, 0.05), best.base_score + 5)
        self.assertGreaterEqual(opt.worst_score(robust, 0.05), best.base_score + 5)
        self.assertLessEqual(robust.optimal_score, best.optimal_score)

    def test_safe_plan_does_not_waste_a_phrase_on_a_full_bar(self):
        from festival_od.optimizer import safe_spots
        # 5 one-note phrases in a steady stream (no hold, no pause), so no calm spot until the end
        beats = [i * 0.5 for i in range(80)]
        chart = Chart([Note(b) for b in beats], [(b, b + 0.1) for b in (2, 6, 10, 14, 18)], [(0.0, 120.0)])
        rules = simple_rules(phrase_fill=0.25, min_activation=0.25, full_bar_beats=8.0)
        safe = Optimizer(chart, rules, safe=safe_spots(chart)).solve()
        self.assertTrue(safe.activations)
        first = safe.activations[0]
        self.assertEqual(first.kind, "full")
        self.assertLess(first.start, 18)              # before the 5th phrase would be lost

    def test_safe_plan_loses_no_overdrive(self):
        from festival_od.optimizer import safe_spots
        # 4 phrases on a stream, a pause at beat 21.5, the 5th phrase 1 beat later: activating after the pause on a
        # full bar would lose part of the 5th phrase (it comes before 25 % of the bar is used)
        beats = [i * 0.5 for i in range(41)] + [21.5 + i * 0.5 for i in range(40)]
        chart = Chart([Note(b) for b in beats], [(b, b + 0.1) for b in (2, 6, 10, 14, 22.5)], [(0.0, 120.0)])
        rules = simple_rules(phrase_fill=0.25, min_activation=0.25, full_bar_beats=8.0)
        o = Optimizer(chart, rules, safe=safe_spots(chart))
        res = o.solve()
        self.assertTrue(res.activations)
        j = 0
        for x in res.activations:
            self.assertFalse(o._wastes(j, x.start))
            j = bisect_left(o.pt, x.end)


class Sustains(unittest.TestCase):
    def rules(self):
        return Rules(max_multiplier=1, note_points=30, sustain_points_per_beat=12,
                     min_sustain_beats=1.0, phrase_fill=1.0, min_activation=1.0,
                     full_bar_beats=8.0)

    def test_sustain_value_and_streak(self):
        # one hold of 4 beats = 30 head + 12*4 tail; counts as ONE note for the streak
        chart = Chart([Note(0, 4.0)], [])
        self.assertAlmostEqual(Optimizer(chart, self.rules()).base, 78.0)
        short = Chart([Note(0, 0.5)], [])                  # < 1 beat: head only
        self.assertAlmostEqual(Optimizer(short, self.rules()).base, 30.0)
        r = self.rules(); r.max_multiplier = 6; r.streak_per_level = 2
        c = Chart([Note(0, 4.0), Note(5), Note(6)], [])    # 3rd note is the first at 2x
        self.assertAlmostEqual(Optimizer(c, r).base, 78 + 30 + 60)

    def test_overdrive_doubles_tail(self):
        chart = Chart([Note(0), Note(2, 4.0)], [(0, 1)])   # phrase completes at beat 0
        res = Optimizer(chart, self.rules()).solve()
        self.assertAlmostEqual(res.base_score, 30 + 78)
        self.assertAlmostEqual(res.optimal_score, 30 + 78 * 2)


class BruteForce(unittest.TestCase):
    def brute(self, opt, step=0.125):
        n = len(opt.pt)
        memo = {}

        def f(j):
            if j in memo:
                return memo[j]
            best = 0.0
            t_min = opt._t_min(j)
            if t_min is not None:
                end_t = opt.onsets[-1] + 1
                cands, g = {t_min}, 0.0
                while g < end_t:
                    for t in (g - EPS, g + 1e-7):
                        if t >= t_min:
                            cands.add(t)
                    g += step
                for t in cands:
                    _, end, gain = opt._window(j, t)
                    best = max(best, gain + f(bisect_left(opt.pt, end)))
            memo[j] = best
            return best
        return opt.base + f(0)

    def test_random_charts(self):
        rnd = random.Random(7)
        for trial in range(25):
            beats = sorted(rnd.sample(range(0, 120), rnd.randint(20, 60)))
            notes = [Note(b / 2, rnd.choice([0, 0, 0, 1.0])) for b in beats]
            phrases, pos = [], 0
            while pos < 55:
                s = pos + rnd.randint(1, 8)
                phrases.append((s, s + rnd.randint(1, 4)))
                pos = s + 6
            chart = Chart(notes, phrases)
            rules = Rules(max_multiplier=4, streak_per_level=5, phrase_fill=0.25,
                          min_activation=0.5, full_bar_beats=8.0,
                          sustain_points_per_beat=1.0)
            opt = Optimizer(chart, rules)
            res = opt.solve()
            self.assertAlmostEqual(res.optimal_score, self.brute(opt), places=6,
                                   msg=f"trial {trial}")


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def make_midi(path, res=480):
    def track(events, name):
        data = b"\x00\xff\x03" + bytes([len(name)]) + name.encode()
        last = 0
        for tick, msg in sorted(events, key=lambda e: e[0]):
            data += vlq(tick - last) + msg
            last = tick
        data += b"\x00\xff\x2f\x00"
        return b"MTrk" + struct.pack(">I", len(data)) + data
    tempo = [(0, b"\xff\x51\x03" + (500000).to_bytes(3, "big")),
             (0, b"\xff\x58\x04\x03\x02\x18\x08")]            # 3/4
    on = lambda p: b"\x90" + bytes([p, 100])
    off = lambda p: b"\x80" + bytes([p, 0])
    ev = [(0, on(96)), (480, off(96)),            # green note, beat 0
          (480, on(97)), (480, on(98)), (960, off(97)), (960, off(98)),   # chord beat 1, sustain 1 beat
          (0, on(116)), (1000, off(116)),         # OD phrase over beats 0..~2
          (1920, on(60)), (2000, off(60))]        # easy note, must be ignored on expert
    with open(path, "wb") as f:
        f.write(b"MThd" + struct.pack(">IHHH", 6, 1, 2, res))
        f.write(track(tempo, "tempo") + track(ev, "PART GUITAR"))


class Parsers(unittest.TestCase):
    def test_midi(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.mid")
            make_midi(p)
            c = midi_to_chart(p)
            self.assertEqual([(n.beat, round(n.length, 3)) for n in c.notes], [(0.0, 1.0), (1.0, 1.0)])
            self.assertEqual(len(c.phrases), 1)
            self.assertEqual(c.phrase_completions(), [1.0])
            self.assertEqual(c.time_sigs[0][1:], (3, 4))
            self.assertEqual(c.measure_at(4.0), (2, 2.0))
            self.assertAlmostEqual(c.seconds_at(2), 1.0)
            self.assertEqual(len(midi_to_chart(p, difficulty="easy").notes), 1)

    def test_chart_file(self):
        txt = """[Song]
{
  Resolution = 192
}
[SyncTrack]
{
  0 = TS 4
  0 = B 120000
}
[ExpertSingle]
{
  0 = N 0 0
  192 = N 1 96
  192 = N 2 0
  0 = S 2 250
}
"""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.chart")
            with open(p, "w") as fh:
                fh.write(txt)
            c = chart_file_to_chart(p)
            self.assertEqual([n.beat for n in c.notes], [0.0, 1.0])
            self.assertEqual(c.notes[1].length, 0.5)
            self.assertEqual(c.phrase_completions(), [1.0])


if __name__ == "__main__":
    unittest.main()
