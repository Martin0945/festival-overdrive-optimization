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
    def test_waiting_beats_greedy(self):
        beats = [0, 1, 2, 3, 10, 11, 12, 13]
        chart = Chart([Note(b) for b in beats], [(0, 2)])
        res = Optimizer(chart, simple_rules()).solve()
        self.assertAlmostEqual(res.base_score, 8)
        self.assertAlmostEqual(res.greedy_score, 8 + 2)     # window [1,5) covers notes 2,3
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
            self.assertGreaterEqual(res.optimal_score, res.greedy_score - 1e-9)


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
