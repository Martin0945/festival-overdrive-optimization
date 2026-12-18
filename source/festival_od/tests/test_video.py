import os, tempfile, unittest
import numpy as np

from festival_od.model import Chart
from festival_od.parsers import midi_to_chart
from festival_od.video.signals import VideoConfig, sample_frame, detect_events, build_chart
from festival_od.video.midiwriter import write_midi

W, H, FPS = 400, 300, 60
SCAN_Y, V, HEAD = 200, 500.0, 30            # px, px/s, head height px
LANES = [(50, 70), (190, 210), (330, 350)]  # narrow strips at lane centres
COLORS = {0: (0, 200, 0), 1: (0, 0, 220), 2: (0, 200, 220)}   # BGR
WHITE = (255, 255, 255)
BG = (25, 25, 30)

# ground truth: (lane, time_s, hold_s, glowing)
TRUTH = [(0, 1.00, 0, False), (1, 1.50, 0, True), (2, 1.75, 0, True), (1, 2.00, 0, True),
         (0, 3.00, 0.9, False), (2, 3.50, 0, False), (0, 4.00, 0, False),
         (1, 4.00, 0, False),      # chord with lane 0
         (2, 5.00, 0, True), (2, 5.50, 0, True)]


def render(t, truth=None, lines=()):
    truth = TRUTH if truth is None else truth
    img = np.empty((H, W, 3), np.uint8)
    img[:] = BG
    for tb in lines:                      # thin bright line across the whole highway
        yl = int(round(SCAN_Y + V * (t - tb)))
        if 0 < yl + 3 and yl - 2 < H:
            img[max(0, yl - 2):yl + 3, 20:380] = (130, 130, 130)
    for lane, ti, hold, glow in truth:
        xc = (LANES[lane][0] + LANES[lane][1]) // 2
        yc = SCAN_Y + V * (t - ti)
        col = WHITE if glow else COLORS[lane]
        if hold:
            y0, y1 = int(round(yc - V * hold)), int(round(yc))
            img[max(0, y0):max(0, y1), xc - 10:xc + 10] = tuple(int(c * 0.7) for c in col)
        y0, y1 = int(round(yc - HEAD / 2)), int(round(yc + HEAD / 2))
        if y1 > 0 and y0 < H:
            img[max(0, y0):min(H, y1), xc - 40:xc + 40] = col
    return img


TRUTH_HOLDS = [(0, 1.0, 0.8, False), (1, 1.2, 0.6, False), (2, 2.2, 1.0, False), (0, 2.5, 0.0, False),
               (1, 3.0, 1.2, False), (2, 3.5, 0.7, False), (0, 4.0, 0.9, False), (1, 4.6, 0.0, False),
               (2, 5.0, 0.8, False)]            # 6 holds, 3 taps: holds outnumber taps


def make_signal(duration=7.0, truth=None, lines=()):
    cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES)
    times = np.arange(0, duration, 1.0 / FPS)
    return cfg, times, np.array([sample_frame(render(t, truth, lines), cfg) for t in times])


class VideoExtraction(unittest.TestCase):
    def check_notes(self, chart, truth):
        bpm = 120.0
        t0 = truth[0][1]
        notes = {}
        for lane, ti, hold, glow in truth:
            notes.setdefault(round(ti, 3), []).append((lane, hold, glow))
        self.assertEqual(len(chart.notes), len(notes))
        for n, (ti, lst) in zip(chart.notes, sorted(notes.items())):
            self.assertAlmostEqual(n.beat, (ti - t0) * bpm / 60, delta=0.03)
            self.assertEqual(set(n.lanes), {l for l, _, _ in lst})
            hold = max(h for _, h, _ in lst)
            self.assertAlmostEqual(n.length, hold * bpm / 60, delta=0.1)

    def check(self, chart):
        self.check_notes(chart, TRUTH)
        t0 = TRUTH[0][1]
        # glowing: notes at 1.5,1.75,2.0 -> one phrase; 5.0,5.5 -> another
        self.assertEqual(len(chart.phrases), 2)
        self.assertAlmostEqual(chart.phrases[0][0], (1.5 - t0) * 2, delta=0.03)
        self.assertEqual(len(chart.phrase_completions()), 2)
        self.assertAlmostEqual(chart.phrase_completions()[0], (2.0 - t0) * 2, delta=0.03)

    def test_in_memory(self):
        cfg, times, colors = make_signal()
        events, _ = detect_events(times, colors, cfg)
        self.check(build_chart(events, [(0.0, 120.0)], (4, 4), cfg))

    def test_beat_lines_are_not_notes_and_give_tempo(self):
        from festival_od.video.signals import detect_beat_lines, describe_beat_lines
        lines = [k * 0.5 for k in range(1, 14)]               # a line every beat at 120 BPM
        cfg, times, colors = make_signal(lines=lines)
        events, _ = detect_events(times, colors, cfg)
        self.check(build_chart(events, [(0.0, 120.0)], (4, 4), cfg))   # same notes as without lines
        found = detect_beat_lines(times, colors, cfg)
        gap, bpm, regular = describe_beat_lines(found)
        self.assertAlmostEqual(bpm, 120.0, delta=1.5)
        self.assertGreater(regular, 0.9)

    def test_holds_outnumber_taps(self):
        cfg, times, colors = make_signal(truth=TRUTH_HOLDS)
        events, _ = detect_events(times, colors, cfg)
        self.check_notes(build_chart(events, [(0.0, 120.0)], (4, 4), cfg), TRUTH_HOLDS)

    def test_afterglow_is_not_part_of_the_hold(self):
        from festival_od.video.signals import detect_pulses
        t = np.arange(0, 3, 1 / 60)
        s = np.zeros_like(t)
        s[(t >= 1.0) & (t < 1.5)] = 100.0                       # plateau
        post = t >= 1.5
        s[post] = 40.0 * np.exp(-(t[post] - 1.5) / 0.2)          # slow afterglow above `lo` for ~0.14 s
        (rise, fall, _, _, _), = detect_pulses(t, s, 50.0, 20.0, 0.03, 0.5)
        self.assertAlmostEqual(rise, 1.0, delta=0.02)
        self.assertAlmostEqual(fall, 1.5, delta=0.03)

    def test_pulse_does_not_span_cut_out_frames(self):
        from festival_od.video.signals import detect_pulses
        t = np.arange(0, 4, 1 / 60)
        keep = (t < 1.5) | (t >= 2.5)                            # 1.5-2.5 s cut out (break / pause)
        t = t[keep]
        s = np.where((t >= 1.2) & (t < 2.8), 100.0, 0.0)         # high on both sides of the gap
        ps = detect_pulses(t, s, 50.0, 20.0, 0.03, 0.4)
        self.assertEqual(len(ps), 2)
        self.assertLess(ps[0][1], 1.51)
        self.assertGreaterEqual(ps[1][0], 2.5)

    def test_song_states_breaks_pauses_and_lobby(self):
        from festival_od.video.signals import song_states
        cfg = VideoConfig(ring_x=[1, 2, 3, 4, 5], ring_hue=[0] * 5)
        t = np.arange(0, 60, 1 / 60)
        rings = np.zeros(len(t), int)
        pause = np.zeros(len(t), int)
        rings[(t >= 10) & (t < 30)] = 5                          # play
        rings[(t >= 36) & (t < 50)] = 5                          # play after a break
        rings[(t >= 20) & (t < 20.1)] = 3                        # a hit flash hides two rings for a moment
        rings[(t >= 15) & (t < 15.4)] = 3                        # ... or on dense notes for 0.33 s (three stay)
        rings[(t >= 4) & (t < 4.5)] = 5                          # lobby flash, too short
        rings[(t >= 25) & (t < 26)] = 0
        pause[(t >= 25) & (t < 26)] = 1                          # player pause
        st = song_states(t, np.stack([rings, pause], axis=1), cfg)
        self.assertAlmostEqual(st["song"][0], 10, delta=0.05)
        self.assertAlmostEqual(st["song"][1], 50, delta=0.05)
        self.assertEqual(len(st["breaks"]), 1)
        self.assertAlmostEqual(st["breaks"][0][0], 30, delta=0.05)
        self.assertEqual(len(st["pauses"]), 1)
        self.assertAlmostEqual(st["pauses"][0][0], 25, delta=0.05)
        play = st["play"]
        self.assertTrue(play[np.searchsorted(t, 20.05)])         # flash did not cut the song
        self.assertTrue(play[np.searchsorted(t, 15.2)])
        self.assertFalse(play[np.searchsorted(t, 25.5)])         # pause frames are not analysed
        self.assertFalse(play[np.searchsorted(t, 33)])           # break
        self.assertFalse(play[np.searchsorted(t, 4.2)])          # lobby

    def test_phrase_bar_detects_a_lost_phrase(self):
        from festival_od.video.extract import phrase_bar
        t = np.arange(0, 30, 1 / 60)
        bar = np.where(t < 10.5, 0.0, 0.25)                      # phrase 1 ends at 10 s and fills the bar
        bar = np.where(t >= 25.5, 1.0, bar)                      # later: full bar
        self.assertTrue(phrase_bar(t, bar, 10.0)[2])
        self.assertFalse(phrase_bar(t, bar, 18.0)[2])            # phrase 2 at 18 s: bar stays at 25 % = lost
        self.assertIsNone(phrase_bar(t, bar, 28.0)[2])           # full bar: cannot check

    def test_hud_instrument_and_folder_name(self):
        from festival_od.video.hud import instrument_of, slug
        self.assertEqual(instrument_of("TAP VOCALS SCORE 13,485"), "Tap Vocals")
        self.assertEqual(instrument_of("bass score"), "Bass")
        self.assertEqual(instrument_of("LEAD SCORE"), "Lead")
        self.assertEqual(instrument_of("DRUMS SCORE"), "Drums")
        self.assertIsNone(instrument_of("13,485"))
        self.assertEqual(slug("Die With A Smile") + "_" + slug("Tap Vocals"), "die_with_a_smile_tap_vocals")
        self.assertEqual(slug("Lady Gaga, Bruno Mars"), "lady_gaga_bruno_mars")
        from festival_od.video.hud import first_int
        self.assertEqual(first_int("180 (53%)"), 180)             # results screen cells
        self.assertEqual(first_int("1,234"), 1234)
        self.assertIsNone(first_int(""))
        self.assertIsNone(first_int("l80 (53%)"))                  # a misread digit is rejected, not read as 80
        self.assertEqual(first_int("286 (55%) |"), 286)            # panel edge read as '|'
        self.assertEqual(first_int("230 (440/0)"), 230)            # '44%' misread
        self.assertIsNone(first_int("2 86"))

    def test_results_total_is_checked_against_the_other_cells(self):
        from collections import Counter
        from festival_od.video.hud import results_from_votes
        # Congratulations: "591" read once as "691" and voted in; Missed "0 (0%)" not read, streak 591
        v = dict(total=Counter({691: 2, 591: 1}), perfect=Counter({328: 3}), good=Counter({263: 3}), streak=Counter({591: 3}))
        self.assertEqual(results_from_votes(v), dict(total=591, perfect=328, good=263, missed=0))
        # real misses: the total read alone is kept, missed = total - perfect - good
        v = dict(total=Counter({461: 3}), perfect=Counter({250: 3}), good=Counter({210: 3}))
        self.assertEqual(results_from_votes(v)["missed"], 1)
        # a total below the longest streak is a misread
        v = dict(total=Counter({139: 2, 339: 1}), streak=Counter({339: 2}))
        self.assertEqual(results_from_votes(v), dict(total=339))
        # Misery Business: the streak misread ("616") must not drop a total that adds up
        v = dict(total=Counter({516: 3}), perfect=Counter({286: 3}), good=Counter({230: 3}), streak=Counter({616: 1, 516: 1}))
        self.assertEqual(results_from_votes(v), dict(total=516, perfect=286, good=230, missed=0))
        # no total read, but every other cell: the sum
        v = dict(perfect=Counter({100: 1}), good=Counter({20: 1}), missed=Counter({3: 1}))
        self.assertEqual(results_from_votes(v)["total"], 123)
        self.assertIsNone(results_from_votes(dict(perfect=Counter({100: 1}))))

    def test_hud_stitches_a_scrolling_title(self):
        from festival_od.video.hud import stitch
        rnd = np.random.default_rng(5)
        line = (rnd.random((12, 300)) < 0.3).astype(np.float32)      # the whole title, wider than its box
        box = 120
        shifts = list(range(90, 181, 6)) + [180] * 3 + [0] * 3 + list(range(0, 90, 6))   # starts mid-scroll
        masks = []
        for s in shifts:
            m = np.zeros((12, 160), np.float32)
            m[:, 20:20 + box] = line[:, s:s + box]
            masks.append(m)
        masks[4][3, 150] = 1.0                                       # a stray white background pixel
        pano = stitch(masks)
        self.assertEqual(pano.shape[1], 300 - 4)                     # 2 clipped columns dropped at each edge
        np.testing.assert_array_equal(pano > 0.5, line[:, 2:298] > 0.5)
        up = lambda m: np.repeat(np.repeat(m, 3, axis=0), 3, axis=1)   # offsets found at 1x, composed at 3x
        np.testing.assert_array_equal(stitch(masks, [up(m) for m in masks], 3) > 0.5, up(line[:, 2:298]) > 0.5)
        static = stitch([masks[0]] * 5)
        np.testing.assert_array_equal(static > 0.5, line[:, 90:90 + box] > 0.5)

    def test_hud_still_title_over_a_noisy_stage(self):     # Fat Lip: white bits of the stage, no scrolling
        from festival_od.video.hud import stitch
        rnd = np.random.default_rng(6)
        text = (rnd.random((12, 40)) < 0.4).astype(np.float32)
        text[0, 0] = text[0, -1] = 1.0
        masks = []
        for i in range(40):
            m = np.zeros((12, 200), np.float32)
            m[:, 10:50] = text
            if i % 3 == 0:
                m[:, 90 + i:150 + i] = rnd.random((12, 60)) < 0.5
            masks.append(m)
        pano = stitch(masks)
        self.assertEqual(pano.shape[1], 40)
        np.testing.assert_array_equal(pano > 0.5, text > 0.5)

    def test_tempo_drift_warns_only_when_the_tempo_changes(self):
        from festival_od.video.signals import fit_beat_grid, tempo_drift
        rnd = np.random.default_rng(7)

        def lines(bpm2):                       # 60 s at 120 BPM, then 60 s at bpm2; 70 % seen, jitter, 20 spurious
            t = np.concatenate([np.arange(0, 60, 0.5), 60 + np.arange(0, 60, 60 / bpm2)])
            t = t[rnd.random(len(t)) < 0.7]
            return np.sort(np.concatenate([t + rnd.normal(0, 0.012, len(t)), rnd.uniform(0, 120, 20)]))
        x = lines(120.0)
        self.assertEqual(tempo_drift(x, fit_beat_grid(x)), [])
        x = lines(125.0)                       # +4 % in the second half
        d = tempo_drift(x, fit_beat_grid(x))
        self.assertTrue(d)
        self.assertTrue(all(a > 40 for a, b, bpm, off in d))
        self.assertTrue(any(abs(bpm - 125) < 1 for a, b, bpm, off in d))

    def test_single_black_frames_are_bridged(self):
        from festival_od.video.capture import drop_black_frames
        black = [False, True, False, False, True, True, True, False, True]
        vals = list(range(9))
        self.assertEqual(drop_black_frames(black, vals), 1)
        self.assertEqual(vals, [0, 0, 2, 3, 4, 5, 6, 7, 8])   # a long dark run and a black last frame stay

    def test_tempo_map_follows_a_tempo_change(self):
        from festival_od.video.signals import fit_beat_grid, fit_tempo_map, make_beat_fn
        rnd = np.random.default_rng(3)
        # 120 BPM for 60 s, a 10 s break without lines, then 126 BPM; 70 % of lines seen, jitter, 15 spurious
        t = np.concatenate([np.arange(0, 60, 0.5), 60 + np.arange(0, 60, 60 / 126)])
        seen = (rnd.random(len(t)) < 0.7) & ((t < 62) | (t > 72))
        x = np.sort(np.concatenate([t[seen] + rnd.normal(0, 0.012, seen.sum()), rnd.uniform(0, 60, 15)]))
        tm = fit_tempo_map(x, fit_beat_grid(x))
        self.assertLessEqual(len(tm), 3)
        self.assertAlmostEqual(tm[0][1], 120, delta=0.6)
        self.assertAlmostEqual(tm[-1][1], 126, delta=0.6)
        beat = make_beat_fn(tm, 0.0)
        self.assertAlmostEqual(beat(115.0) - beat(85.0), 30 * 126 / 60, delta=0.15)   # 32-beat spans stay right

    def test_tinted_lifts_are_split_off(self):
        from festival_od.video.signals import VideoConfig, _split_lifts
        cfg = VideoConfig()
        blue, pale, white = (200, 120, 10), (200, 175, 150), (230, 230, 225)    # raw colours (B, G, R)

        def run(seq):                          # one lane; seq = colours per frame, None = dark gap
            n = len(seq) + 4
            t = np.arange(n) / 60.0
            colors = np.full((n, 1, 3), 30.0)
            s = np.zeros((n, 1))
            for i, c in enumerate(seq, 2):
                if c is not None:
                    colors[i, 0] = c
                    s[i, 0] = 150.0
            on = [i for i, c in enumerate(seq, 2) if c is not None]
            parts, cur = [], [on[0]]           # contiguous runs of lit frames = pulses merged into one item
            for i in on[1:]:
                if i == cur[-1] + 1:
                    cur.append(i)
                else:
                    parts.append(cur)
                    cur = [i]
            parts.append(cur)
            parts = [(t[p[0]], t[p[-1]] + 1 / 60, p[0], p[-1] + 1) for p in parts]
            raw = [(parts[0][0], parts[-1][1], 0, parts[0][2], parts[-1][3], 70.0, 150.0, parts)]
            return _split_lifts(raw, t, s, colors, cfg)
        self.assertEqual(len(run([blue] * 4 + [pale] * 4)), 2)                 # tinted triangle glued to the note
        self.assertEqual(len(run([blue] * 4 + [None] * 2 + [pale] * 3)), 2)    # ... or behind a dark gap
        self.assertEqual(len(run([white] * 4 + [None] * 2 + [white] * 3)), 1)  # glowing note split by a glint
        self.assertEqual(len(run([blue] * 4 + [pale] * 20)), 1)                # long pale tail = hold beam
        self.assertEqual(len(run([pale] + [blue] * 5)), 1)                     # pale rim, then the body

    def test_lifts_glued_to_a_note_are_found_by_their_shape(self):
        from festival_od.video.signals import detect_events
        cfg = VideoConfig(lanes=[(50, 60)], min_peak_fraction=0.0)
        note, tri, spark = [1] * 10, [0, 0, .2, 1, 1, 1, 1, .3, 0, 0], [0, 0, .1, .4, 1, 1, .4, .1, 0, 0]

        def notes(colour, shapes):             # shapes = the lit share of the ten lane columns, frame by frame
            t = np.arange(240) / 60.0
            prof = np.full((len(t), 1, 10, 3), 20.0)
            for i, x in enumerate(shapes):
                prof[60 + i, 0] += np.outer(x, np.array(colour) - 20.0)
            narrow = prof[:, :, 4:6].mean(axis=2)
            return detect_events(t, narrow, cfg, narrow, None, prof)[0]
        white, yellow = (230, 230, 225), (230, 170, 20)
        for colour in (white, yellow):                                  # a glowing lift too
            ev = notes(colour, [note] * 4 + [tri] * 4)
            self.assertEqual([e.lift for e in ev], [False, True])
            self.assertEqual(ev[0].white > 0.6, ev[1].white > 0.6)      # the lift glows like its note
            self.assertEqual(len(notes(colour, [note] * 4)), 1)
            self.assertEqual(len(notes(colour, [note] * 4 + [spark] * 4)), 1)    # the spark below a hit note
            self.assertEqual(len(notes(colour, [note] * 4 + [tri] * 30)), 1)     # a hold beam
            self.assertEqual(len(notes(colour, [tri] * 4)), 1)                   # a lift by itself is one note

    def test_fit_beat_grid_with_missing_and_spurious_lines(self):
        from festival_od.video.signals import fit_beat_grid
        rnd = np.random.default_rng(3)
        period = 60.0 / 156.0
        true = [2.1 + k * period for k in range(100)]
        seen = [x + rnd.normal(0, 0.003) for x in true if rnd.random() < 0.4]      # only 40% visible
        spurious = list(rnd.uniform(2, 40, 25))                                      # junk detections
        g = fit_beat_grid(sorted(seen + spurious))
        self.assertAlmostEqual(g["bpm"], 156.0, delta=0.6)

    def test_close_note_after_hold_is_not_swallowed(self):
        from festival_od.video.signals import detect_pulses
        t = np.arange(0, 3, 1 / 60)
        s = np.zeros_like(t)
        s[(t >= 1.0) & (t < 1.5)] = 100.0
        post = t >= 1.5
        s[post] = 40.0 * np.exp(-(t[post] - 1.5) / 0.2)       # afterglow still > lo=20 at 1.62 s
        s[(t >= 1.62) & (t < 1.68)] = 100.0                    # next note right behind it
        ps = detect_pulses(t, s, 50.0, 20.0, 0.03, 0.4)
        self.assertEqual(len(ps), 2)
        self.assertAlmostEqual(ps[1][0], 1.62, delta=0.02)

    def test_capture_stall_does_not_split_a_hold(self):
        from festival_od.video.signals import detect_pulses
        t = np.arange(0, 3, 1 / 50)                            # live capture in game: ~50 fps ...
        t = t[(t < 1.2) | (t > 1.27)]                          # ... that stalled for 70 ms during a hold
        s = np.where((t >= 1.0) & (t < 1.6), 100.0, 0.0)
        (rise, fall, _, _, _), = detect_pulses(t, s, 50.0, 20.0, 0.03, 0.4)
        self.assertAlmostEqual(rise, 1.0, delta=0.03)
        self.assertAlmostEqual(fall, 1.6, delta=0.03)

    def test_one_phrase_with_long_holds_and_pale_note(self):
        from festival_od.video.signals import Event
        bpm = 156.0
        ev = [Event(1.0, 4.0, 1, 0.9, 3.0),             # glowing hold 3 s long
              Event(5.0, 5.1, 2, 0.9, 0.0),             # next glowing note 1 s after the hold ENDS
              Event(5.8, 5.9, 3, 0.45, 0.0),            # pale (between two glowing notes) -> glowing
              Event(6.6, 6.7, 1, 0.9, 0.0),
              Event(8.0, 8.1, 0, 0.0, 0.0),             # normal note ends the phrase
              Event(10.0, 10.1, 2, 0.9, 0.0),           # a second, separate phrase
              Event(10.5, 10.6, 3, 0.9, 0.0)]
        chart = build_chart(ev, [(0.0, bpm)], (4, 4), VideoConfig())
        self.assertEqual(len(chart.phrases), 2)
        self.assertEqual([p["notes"] for p in chart.phrase_info], [4, 2])

    def test_score_calibration_recovers_values(self):
        from festival_od.video.calibrate import fit_score_model
        rnd = np.random.default_rng(5)
        times = np.cumsum(rnd.uniform(0.3, 0.9, 200))
        lens = np.where(rnd.random(200) < 0.5, rnd.uniform(0.4, 1.5, 200), 0.0)
        notes = list(zip(times.tolist(), lens.tolist()))
        a_true, b_true, bpm, lag = 31.0, 9.0, 156.0, 0.2
        samples = []
        for T in (20, 45, 70, 95, 120, 140):
            A = B = 0.0
            for i, (t, l) in enumerate(notes):
                if t + lag > T:
                    break
                m = min(6, 1 + i // 10)
                A += m
                B += m * min(l, max(0.0, T - lag - t)) * bpm / 60
            samples.append((float(T), a_true * A + b_true * B))
        r = fit_score_model(notes, samples, bpm, lag)
        self.assertAlmostEqual(r["note_value"], a_true, delta=0.3)
        self.assertAlmostEqual(r["beat_value"], b_true, delta=0.3)

    def _arrays(self, notes, weak, n=900, fps=60):
        """3 lanes of raw colours: notes = [(lane, frame, colour)], weak = same but dim blips."""
        colors = np.empty((n, 3, 3))
        colors[:] = (25, 25, 30)
        for lane, k, col in notes + weak:
            colors[k:k + 3, lane] = col[::-1]
        return np.arange(n) / fps, colors

    def test_weak_pulses_are_rejected_and_do_not_split_a_phrase(self):
        glow = (255, 255, 255)
        notes = [(0, f, (0, 200, 0)) for f in (100, 140, 180, 220, 560, 600, 640, 680)]      # colour notes
        notes += [(2, f, (0, 200, 220)) for f in (120, 160, 200, 240, 580, 620, 660)]
        notes += [(1, 100 + 30 * i, glow if 6 <= i <= 12 else (0, 0, 220)) for i in range(18)]
        weak = [(1, 100 + 30 * 9 + 15, (62, 62, 62))]        # a dim blip right between two glowing notes
        times, colors = self._arrays(notes, weak)
        cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES, hi_threshold=30.0, lo_threshold=12.0, min_peak_fraction=0.5)
        events, stats = detect_events(times, colors, cfg)
        self.assertEqual(sum(s["weak_rejected"] for s in stats), 1)
        chart = build_chart(events, [(0.0, 120.0)], (4, 4), cfg)
        self.assertEqual(len(chart.phrases), 1)                  # the blip did not split the glowing run
        self.assertEqual(chart.phrase_info[0]["notes"], 7)

    def test_single_glowing_note_is_not_a_phrase(self):
        notes = [(0, 100 + 40 * i, (0, 200, 0)) for i in range(10)]
        notes += [(1, 130 + 2, (255, 255, 255))]
        times, colors = self._arrays(notes, [])
        cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES)
        events, _ = detect_events(times, colors, cfg)
        self.assertEqual(len(build_chart(events, [(0.0, 120.0)], (4, 4), cfg).phrases), 0)

    def test_strong_note_on_the_beat_is_no_line(self):
        green = (0, 200, 0)
        notes = [(lane, 100 + 60 * i + 20 * lane, green) for i in range(6) for lane in range(3)]
        notes += [(0, 598, green), (1, 600, green), (2, 602, green)]         # on the beat, both neighbours lit
        times, colors = self._arrays(notes, [])
        cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES)
        events, _ = detect_events(times, colors, cfg, grid=dict(period=24 / 60, phase=0.0))
        self.assertEqual(len(events), len(notes))

    def test_beat_lines_in_a_lane_with_few_notes(self):
        green = (0, 200, 0)
        notes = [(lane, 106 + 60 * i + 20 * lane, green) for i in range(12) for lane in (0, 1)] + [(2, 130, green)]
        times, colors = self._arrays(notes, [])
        for k in range(0, 900, 24):
            colors[k:k + 4] = np.clip(colors[k:k + 4] + 60, 0, 255)       # lines long enough to pass as short notes
        cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES)
        events, _ = detect_events(times, colors, cfg, grid=dict(period=24 / 60, phase=0.0))
        self.assertEqual(sum(e.lane == 2 for e in events), 1)

    def test_phrase_ends_at_first_colour_note_and_lines_are_ignored(self):
        glow = (255, 255, 255)
        notes = [(1, 300 + 30 * i, glow) for i in range(5)] + [(0, 460, (0, 200, 0))]
        notes += [(2, f, (0, 200, 220)) for f in (100, 140, 180, 220, 540, 580, 620)]
        times, colors = self._arrays(notes, [])
        for k in range(0, 900, 24):
            colors[k:k + 2] = np.clip(colors[k:k + 2] + 70, 0, 255)       # whitish line in every lane
        cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES)
        grid = dict(period=24 / 60, phase=0.0)
        events, _ = detect_events(times, colors, cfg, grid=grid)
        chart = build_chart(events, [(0.0, 120.0)], (4, 4), cfg)
        self.assertEqual(len(chart.phrases), 1)
        self.assertEqual(chart.phrase_info[0]["notes"], 5)

    def test_midi_roundtrip(self):
        cfg, times, colors = make_signal()
        events, _ = detect_events(times, colors, cfg)
        chart = build_chart(events, [(0.0, 120.0)], (3, 4), cfg)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.mid")
            write_midi(chart, p)
            back = midi_to_chart(p)
        self.assertEqual(len(back.notes), len(chart.notes))
        for a, b in zip(chart.notes, back.notes):
            self.assertAlmostEqual(a.beat, b.beat, delta=0.003)
        self.assertEqual(back.time_sigs[0][1:], (3, 4))
        self.assertAlmostEqual(back.tempos[0][1], 120.0, delta=0.01)
        self.assertEqual(len(back.phrase_completions()), 2)

    def test_real_video_file(self):
        import cv2
        from festival_od.video.capture import read_colors, save_frame
        with tempfile.TemporaryDirectory() as d:
            vp = os.path.join(d, "t.avi")
            vw = cv2.VideoWriter(vp, cv2.VideoWriter_fourcc(*"MJPG"), FPS, (W, H))
            if not vw.isOpened():
                self.skipTest("OpenCV cannot write video here")
            for t in np.arange(0, 7.0, 1.0 / FPS):
                vw.write(render(t))
            vw.release()
            cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES)
            times, colors, wide, _, _ = read_colors(vp, cfg, progress=False)
            events, _ = detect_events(times, colors, cfg, wide)
            self.check(build_chart(events, [(0.0, 120.0)], (4, 4), cfg))
            png = os.path.join(d, "g.png")
            self.assertEqual(save_frame(vp, png, 1.5, cfg), (W, H))
            self.assertTrue(os.path.getsize(png) > 0)


class LiveCapture(unittest.TestCase):
    """.fcap files (overlay screen capture): written strips come back as the same pixels of a full-size frame."""
    REGIONS = [{"id": 0, "name": "scan", "y0": 199, "y1": 202, "x0": 40, "x1": 360, "step": 1},
               {"id": 3, "name": "slow", "y0": 10, "y1": 30, "x0": 0, "x1": 100, "step": 5}]

    def write(self, d, frames, keys=()):
        from festival_od.video.source import FcapWriter, crop_region
        path = os.path.join(d, "t.fcap")
        with FcapWriter(path, self.REGIONS, W, H) as w:
            for i, (t, img) in enumerate(frames):
                w.write(0, t, crop_region(img, self.REGIONS[0]))
                if i % 4 == 0:
                    w.write(3, t, crop_region(img, self.REGIONS[1]))
            for k in keys:
                w.key(*k)
        return path

    def test_roundtrip_canvas_and_slow_regions(self):
        from festival_od.video.source import FcapSource
        rng = np.random.default_rng(1)
        frames = [(i / FPS, rng.integers(0, 255, (H, W, 3), dtype=np.uint8)) for i in range(10)]
        with tempfile.TemporaryDirectory() as d:
            src = FcapSource(self.write(d, frames, [(0.05, 68, True)]))
            self.assertEqual(src.frame_count, 10)
            self.assertAlmostEqual(src.fps, FPS, places=3)
            self.assertEqual(src.keys, [(0.05, 68, True)])
            got = [(t, f.copy()) for t, f in src.frames()]
            self.assertEqual(len(got), 10)
            for i, (t, f) in enumerate(got):
                self.assertAlmostEqual(t, frames[i][0])
                self.assertTrue(np.array_equal(f[199:202, 40:360], frames[i][1][199:202, 40:360]))
                src_slow = frames[i - i % 4][1]              # the slow strip keeps its last record ...
                self.assertTrue(np.array_equal(f[10, 0:100], src_slow[10, 0:100]))
                self.assertTrue(np.array_equal(f[14, 0:100], src_slow[10, 0:100]))   # ... and repeats each row
                self.assertTrue(np.array_equal(f[15, 0:100], src_slow[15, 0:100]))
            self.assertTrue(np.array_equal(src.frame_at(5 / FPS)[201, 40:360], frames[5][1][201, 40:360]))
            self.assertIsNone(src.frame_at(1.0))

    def test_good_learn_take_deletes_the_older_captures_of_the_song(self):
        from types import SimpleNamespace
        from festival_od.__main__ import tidy_captures
        from festival_od.video.source import FcapWriter
        with tempfile.TemporaryDirectory() as d:
            def capture(name, mode):
                p = os.path.join(d, name)
                with FcapWriter(p, self.REGIONS[:1], W, H, {"mode": mode}) as w:
                    w.write(0, 0.0, np.zeros((3, 320, 3), np.uint8))
                return p
            plan = os.path.join(d, "plan.txt")
            for name in ("old.fcap", "bad.fcap", "good.fcap"):
                capture(name, "learn")
            capture("play.fcap", "play")
            with open(plan, "w") as f:
                f.write("Song   [old.fcap]\nNotes: 10\nLearn captures: old.fcap\n")
            line, msg = tidy_captures(SimpleNamespace(chart=os.path.join(d, "bad.fcap")), plan, good=False)
            self.assertEqual(line, "Learn captures: old.fcap, bad.fcap")      # a failed take keeps them all
            self.assertTrue(os.path.isfile(os.path.join(d, "old.fcap")))
            with open(plan, "w") as f:
                f.write(f"Song   [bad.fcap]\n{line}\n")
            line, msg = tidy_captures(SimpleNamespace(chart=os.path.join(d, "good.fcap")), plan, good=True)
            self.assertEqual(line, "Learn captures: good.fcap")
            self.assertEqual(sorted(os.listdir(d)), ["good.fcap", "plan.txt", "play.fcap"])
            with open(plan, "w") as f:
                f.write(f"Song   [good.fcap]\n{line}\n")
            line, msg = tidy_captures(SimpleNamespace(chart=os.path.join(d, "play.fcap")), plan, good=True)
            self.assertEqual(line, "Learn captures: good.fcap")                # not a --learn take: list kept as is
            self.assertTrue(os.path.isfile(os.path.join(d, "good.fcap")))

    def test_note_record_sets_the_mode_after_the_take(self):
        # the overlay's automatic mode knows only during the song whether it learns or plays
        from festival_od.video.source import FcapSource, FcapWriter
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.fcap")
            with FcapWriter(path, self.REGIONS[:1], W, H, {"mode": "auto"}) as w:
                w.write(0, 0.0, np.zeros((3, 320, 3), np.uint8))
                w.key(0.1, 68, True)
                w.note(0.2, {"mode": "learn"})
                w.write(0, 0.3, np.zeros((3, 320, 3), np.uint8))
            src = FcapSource(path)
            self.assertEqual((src.header["mode"], src.frame_count, len(src.keys)), ("learn", 2, 1))

    def test_cut_off_capture_keeps_the_frames_before_the_cut(self):
        # the overlay's window closed during a take: the gzip stream is never finished
        from festival_od.video.source import FcapSource
        rng = np.random.default_rng(2)
        frames = [(i / FPS, rng.integers(0, 255, (H, W, 3), dtype=np.uint8)) for i in range(60)]
        with tempfile.TemporaryDirectory() as d:
            path = self.write(d, frames)
            with open(path, "rb") as f:
                data = f.read()
            with open(path, "wb") as f:
                f.write(data[:len(data) * 6 // 10])
            src = FcapSource(path)
            self.assertTrue(20 <= src.frame_count < 60, src.frame_count)
            for i, (t, f) in enumerate(src.frames()):
                self.assertTrue(np.array_equal(f[199:202, 40:360], frames[i][1][199:202, 40:360]))

    def test_chart_from_capture_matches_the_video(self):
        from festival_od.video.capture import read_colors
        cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES, hi_threshold=60, lo_threshold=20,
                          fall_fraction=0.25, color_half_width=8, phrase_gap_beats=6.0)
        frames = [(i / FPS, render(i / FPS)) for i in range(int(6.5 * FPS))]
        with tempfile.TemporaryDirectory() as d:
            t, cols, wide, _, _ = read_colors(self.write(d, frames), cfg, progress=False)
        self.assertTrue(np.array_equal(cols, np.array([sample_frame(f, cfg) for _, f in frames])))
        ev, _ = detect_events(t, cols, cfg, wide)
        self.assertEqual(len(ev), len(TRUTH))

    def test_fast_highway_keeps_its_weak_notes(self):
        """Alien Boy at track speed 2: a head is 2-3 frames long and peaked at 47-88 instead of ~117 in the outer lanes."""
        cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES, hi_threshold=70, lo_threshold=20, signal_mix=0.5)

        def found(frames):                                # 20 notes in each of two lanes, every 5th one weak, one with a dark edge
            t = np.arange(0, 22, 1 / 60)
            col = np.full((len(t), 3, 3), 60.0)
            for i in range(40):
                k = 60 + 30 * i
                col[k:k + frames, i % 2] += (55 if i % 5 == 4 else 120)      # white = glowing
            col[60 + 30 * 10 - 1, 0] -= 45                # dark edge in front of note 10: above the lowered threshold
            return detect_events(t, col, cfg)[0]
        fast = found(2)
        self.assertEqual(len(fast), 40)
        self.assertTrue(all(e.white > 0.9 for e in fast))
        self.assertEqual(len(found(5)), 32)               # speed 1: the limits stay as they were

    def test_fast_highway_dark_lane_and_very_short_heads(self):
        cfg = VideoConfig(scan_y=SCAN_Y, lanes=LANES, hi_threshold=70, lo_threshold=20, signal_mix=0.5)

        def found(head, fps, weak):                       # 40 notes in each of three lanes; weak(i) = a dark note
            t = np.arange(0, 33, 1 / fps)
            col = np.full((len(t), 3, 3), 60.0)
            for i in range(120):
                a = 1 + 0.25 * i
                cover = np.clip(np.minimum(t + 1 / fps, a + head) - np.maximum(t, a), 0, 1 / fps) * fps
                col[:, i % 3] += (cover * (62 if weak(i) else 120))[:, None]
            return len(detect_events(t, col, cfg)[0])
        # speed 2: lane 0 has only 4 notes over hi_threshold, too few for a typical peak of its own
        self.assertEqual(found(0.0385, 60, lambda i: i % 3 == 0 and i % 30 != 0), 120)
        # speed 3 and 4: the heads are shorter than head_min_s
        self.assertEqual(found(0.0257, 100, lambda i: i % 10 == 0), 120)
        self.assertEqual(found(0.0193, 100, lambda i: i % 10 == 0), 120)

    def test_travel_is_not_saved_from_unrelated_presses(self):
        import json
        import os
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        from festival_od.__main__ import measure_travel
        from festival_od.video.signals import Event
        rnd = np.random.default_rng(1)
        lanes = [65, 66, 67, 68, 69]
        ev = [Event(t, t + 0.05, int(rnd.integers(0, 5)), 0.0) for t in np.sort(rnd.uniform(0, 180, 870))]
        good = [(e.time + 0.31 + rnd.normal(0, 0.015), lanes[e.lane], True) for e in ev]
        noise = [(t, lanes[int(rnd.integers(0, 5))], True) for t in np.sort(rnd.uniform(0, 180, 800))]
        with tempfile.TemporaryDirectory() as d:
            for keys, saved in ((noise, False), (good, True)):
                src = SimpleNamespace(header=dict(lane_vk=lanes, mode="learn"), keys=keys)
                with mock.patch("festival_od.video.source.open_source", return_value=src):
                    measure_travel(SimpleNamespace(chart="x.fcap", out_dir=d), VideoConfig(), ev)
                f = os.path.join(d, "settings.json")
                self.assertEqual(os.path.exists(f), saved)
            with open(f, encoding="utf-8") as fh:
                self.assertAlmostEqual(json.load(fh)["travel_s"], 0.31, delta=0.005)

    def test_press_offset(self):
        from festival_od.video.signals import Event
        from festival_od.video.source import press_offset
        ev = [Event(1.0 + 0.5 * i, 1.05 + 0.5 * i, i % 2, 0.0) for i in range(40)]
        keys = [(e.time + 0.41 + (0.01 if i % 3 else -0.01), 68 + 2 * e.lane, True) for i, e in enumerate(ev)]
        keys += [(k[0] + 0.05, k[1], False) for k in keys]          # releases are ignored
        off, n = press_offset(ev, keys, [68, 70])
        self.assertEqual(n, 40)
        self.assertAlmostEqual(off, 0.42, places=3)

    def test_press_offset_at_other_highway_speeds(self):    # dense lanes: the note nearest to a guess would be wrong
        from festival_od.video.signals import Event
        from festival_od.video.source import press_offset
        rnd = np.random.default_rng(11)
        ts = 1.0 + np.cumsum(rnd.choice([0.15, 0.2, 0.3], 200))
        ev = [Event(t, t + 0.05, int(rnd.integers(0, 3)), 0.0) for t in ts]
        for travel in (0.13, 0.2, 0.31, 0.6, 1.0):
            keys = [(e.time + travel + rnd.normal(0, 0.015), 68 + e.lane, True) for e in ev]
            off, n = press_offset(ev, keys, [68, 69, 70])
            self.assertAlmostEqual(off, travel, delta=0.006)
            self.assertGreater(n, 190)


class MergeTakes(unittest.TestCase):
    """Several takes of one song: a phrase broken in one take comes from a take where it is whole."""
    PHRASES = [(10, 15), (25, 29)]                       # first and last note of the two phrases

    def take(self, name, shift=0.0, broken=None, seed=0, lanes=3):
        """40 notes half a second apart. `broken` = (phrase, notes that still glow): the rest of that phrase is
        coloured and the Overdrive bar does not jump. Other takes start `shift` s later, every note up to 30 ms
        off and drifting 40 ms apart over the song (as two real recordings do)."""
        from types import SimpleNamespace
        from festival_od.video.signals import Event
        from festival_od.video.extract import phrases_of
        rng = np.random.default_rng(seed)
        t = 5.0 + 0.5 * np.arange(40) + shift
        if seed:
            t = t + rng.uniform(-0.03, 0.03, 40) + np.linspace(0, 0.04, 40)
        glow = np.zeros(40, bool)
        all_t = np.arange(0, 30 + shift, 1 / 60)
        bar = np.zeros(len(all_t))
        for k, (a, b) in enumerate(self.PHRASES):
            if broken and broken[0] == k:
                glow[a:a + broken[1]] = True
            else:
                glow[a:b + 1] = True
                bar[all_t >= t[b] + 0.4] += 0.25
        ev = [Event(float(x), float(x) + 0.05, i % lanes, 0.9 if g else 0.0) for i, (x, g) in enumerate(zip(t, glow))]
        take = SimpleNamespace(video=name, events=ev, all_t=all_t, bar=bar, song=None, grid=None, beat_lines=[])
        take.phrases = phrases_of(take, VideoConfig())
        return take

    def chart(self, take, *others):
        from festival_od.video.extract import chart_of
        return chart_of(take, VideoConfig(), bpm=120.0, log=lambda m: None, merge=others)

    def test_broken_phrase_is_taken_from_a_take_where_it_is_whole(self):
        alone = self.chart(self.take("a", broken=(0, 3)))
        self.assertEqual(([p["notes"] for p in alone.phrase_info], alone.lost, alone.borrowed), ([3, 5], [1], []))
        both = self.chart(self.take("a", broken=(0, 3)), self.take("b", 3.2, seed=1))
        self.assertEqual(([p["notes"] for p in both.phrase_info], both.lost, both.borrowed), ([6, 5], [], ["b"]))
        whole = self.chart(self.take("b", 3.2, seed=1))
        self.assertEqual(len(both.notes), len(whole.notes))
        for p, q in zip(both.phrases, whole.phrases):                 # the same phrases as the whole take alone
            self.assertAlmostEqual(p[0], q[0], delta=0.2)
            self.assertAlmostEqual(p[1], q[1], delta=0.2)

    def test_each_take_gives_the_phrase_it_completed(self):
        c = self.chart(self.take("a", broken=(0, 3)), self.take("b", 1.5, broken=(1, 2), seed=2))
        self.assertEqual(([p["notes"] for p in c.phrase_info], c.lost, c.borrowed), ([6, 5], [], ["b"]))

    def test_phrase_broken_in_every_take_stays_lost(self):
        c = self.chart(self.take("a", broken=(0, 3)), self.take("b", 2.0, broken=(0, 4), seed=3))
        self.assertEqual(([p["notes"] for p in c.phrase_info], c.lost), ([4, 5], [1]))
        self.assertTrue(any(w.startswith("WARNING: phrase 1") for w in c.warnings))

    def test_take_of_another_chart_is_not_used(self):
        c = self.chart(self.take("a", broken=(0, 3)), self.take("b", 2.0, seed=4, lanes=5))
        self.assertEqual(([p["notes"] for p in c.phrase_info], c.lost, c.borrowed), ([3, 5], [1], []))

    def test_which_plan_and_captures_are_kept(self):
        from festival_od.__main__ import keeps_plan, notes_missing, replaces_captures
        self.assertEqual([notes_missing(100, n) for n in (100, 99, 98, 97, 101)], [0, 1, 2, None, None])
        for was, was_missing, status, missing, want in (
                (None, 0, "incomplete", 0, False), ("ok", 0, "ok", 0, False), ("ok", 0, "ok", 1, True),
                ("ok", 1, "ok", 1, False), ("ok", 2, "ok", 0, False), ("ok", 2, "unchecked", 0, True),
                ("unchecked", 0, "ok", 2, False), ("unchecked", 0, "incomplete", 0, True),
                ("incomplete", 0, "incomplete", 1, False),            # a lost phrase, but better than 27 missing notes
                ("incomplete", 0, "incomplete", None, False)):
            self.assertEqual(keeps_plan(was, was_missing, status, missing), want, (was, was_missing, status, missing))
        for args, want in ((("incomplete", 0, "ok", 0, []), True), (("ok", 0, "ok", 0, ["b"]), False),
                           (("ok", 1, "ok", 1, []), True), (("ok", 0, "ok", 1, []), False),
                           (("incomplete", 0, "ok", 1, []), False), (("ok", 0, "incomplete", None, []), False)):
            self.assertEqual(replaces_captures(*args), want, args)

    def test_plan_status_of_a_song_folder(self):
        import json
        from festival_od.__main__ import plan_missing, plan_status
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(plan_status(d))
            for status, plan, want in (("unchecked", "", "unchecked"), (None, "Notes: 5\n", "ok"),
                                       (None, "Notes: 5\n\nWARNING: phrase 2 ...\n", "incomplete")):
                with open(os.path.join(d, "overlay.json"), "w") as f:
                    json.dump({"notes": [], **({"status": status} if status else {})}, f)
                with open(os.path.join(d, "plan.txt"), "w") as f:
                    f.write(plan)
                self.assertEqual(plan_status(d), want)
                self.assertEqual(plan_missing(d), 0)
            with open(os.path.join(d, "overlay.json"), "w") as f:
                json.dump({"status": "ok", "missing": 1}, f)
            self.assertEqual((plan_status(d), plan_missing(d)), ("ok", 1))


class Platforms(unittest.TestCase):
    """The analysis runs on Windows Python, in WSL and as the packed exe."""

    def test_captures_that_must_not_or_cannot_be_deleted(self):
        from types import SimpleNamespace
        from unittest import mock
        from festival_od.__main__ import tidy_captures
        from festival_od.video.source import FcapWriter
        with tempfile.TemporaryDirectory() as d:
            for name in ("new.fcap", "old.fcap"):
                with FcapWriter(os.path.join(d, name), LiveCapture.REGIONS[:1], W, H, {"mode": "learn"}) as w:
                    w.write(0, 0.0, np.zeros((3, 320, 3), np.uint8))
            plan = os.path.join(d, "plan.txt")
            with open(plan, "w") as f:
                f.write("Learn captures: NEW.fcap, old.fcap\n")     # this capture, listed in another case
            me = SimpleNamespace(chart=os.path.join(d, "new.fcap"))
            with mock.patch("os.remove", side_effect=PermissionError("in use")) as remove:
                line, msg = tidy_captures(me, plan, good=True)
            remove.assert_called_once_with(os.path.join(d, "old.fcap"))
            self.assertEqual((line, msg), ("Learn captures: old.fcap, new.fcap", None))   # listed for the next time
            line, msg = tidy_captures(me, plan, good=True)
            self.assertEqual((line, sorted(os.listdir(d))), ("Learn captures: new.fcap", ["new.fcap", "plan.txt"]))

    def test_ocr_crops_in_a_folder_with_accents(self):
        import cv2
        from unittest import mock
        from festival_od.video import hud
        img = np.arange(300, dtype=np.uint8).reshape(10, 10, 3)
        seen = []

        def ocr(paths):
            for p in paths:
                with open(p, "rb") as f:
                    seen.append(cv2.imdecode(np.frombuffer(f.read(), np.uint8), cv2.IMREAD_COLOR))
            return [["text"]] * len(paths)
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "Jiří Žluťoučký")
            os.mkdir(folder)
            with mock.patch.object(hud, "run_ocr", ocr), mock.patch("tempfile.gettempdir", return_value=folder):
                self.assertEqual(hud.ocr_images(os.path.join(folder, "v.mp4"), [img]), ([["text"]], ""))
            self.assertTrue(np.array_equal(seen[0], img))
            self.assertEqual(os.listdir(folder), [])

    def test_output_is_utf8_and_flushed_per_line(self):
        import io
        from unittest import mock
        from festival_od.runtime import setup_output
        raw = io.BytesIO()
        with mock.patch("sys.stdout", io.TextIOWrapper(raw, encoding="cp1250", newline="\n")):
            setup_output()
            print("Song: Beyoncé – 夜に駆ける")
            self.assertEqual(raw.getvalue().decode("utf-8"), "Song: Beyoncé – 夜に駆ける\n")

    def test_folders_from_source_and_packed(self):
        from unittest import mock
        from festival_od import runtime
        self.assertTrue(os.path.isfile(os.path.join(runtime.resource_dir(), "video", "ocr.ps1")))
        self.assertTrue(os.path.isdir(os.path.join(runtime.app_dir(), "source", "festival_od")))
        exe = os.path.join(os.path.abspath("FestivalOD"), "analyze", "festival_od.exe")
        with mock.patch.object(runtime, "FROZEN", True), mock.patch("sys.executable", exe), \
                mock.patch("sys._MEIPASS", os.path.dirname(exe), create=True):
            self.assertEqual(runtime.app_dir(), os.path.abspath("FestivalOD"))
            self.assertEqual(runtime.resource_dir(), os.path.join(os.path.dirname(exe), "festival_od"))

    def test_frame_times_do_not_depend_on_the_opencv_version(self):
        import cv2
        from unittest import mock
        from festival_od.video.source import VideoSource
        got = []
        for last_bits in (-4e-12, 0.0, 4e-12):                         # ms, as OpenCV 4.6 and 4.14 differ
            src = VideoSource.__new__(VideoSource)
            src.cv2, src.fps, src.cap = cv2, 60.0, mock.Mock()
            src.cap.read.side_effect = [(True, None)] * 30 + [(False, None)]
            src.cap.get.side_effect = [k * 1000 / 60 + last_bits for k in range(30)]
            got.append([t for t, _ in src.frames()])
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[2], got[1])

    def test_relative_path_on_another_drive(self):
        from unittest import mock
        from festival_od.runtime import rel_path
        self.assertEqual(rel_path(os.path.abspath("songs")), "songs")
        with mock.patch("os.path.relpath", side_effect=ValueError("path is on mount 'D:'")):
            self.assertEqual(rel_path("songs"), os.path.abspath("songs"))


class Highway(unittest.TestCase):
    """Notes from the lanes' columns a learned take keeps (highway.py)."""

    def columns(self, notes, speed=1.0, fps=100.0, dur=4.0):
        """Made-up columns: dark highway, notes as 28 px tall gold gems with a white rim and a shadow under it."""
        import numpy as np
        from festival_od.video.signals import VideoConfig
        view = VideoConfig.load(os.path.join(os.path.dirname(__file__), "..", "video", "video_config.json")).highway_view
        h, a = view["horizon"], view["a"]
        t = np.arange(0, dur, 1 / fps)
        cols = np.full((len(t), 172, 5, 2, 3), 20, np.uint8)
        ys = 450 + 2 * np.arange(172)
        for lane, t0, glow in notes:
            for k, tk in enumerate(t):
                y = h + a / (a / (640 - h) - (tk - t0) * speed)          # the rim's row
                if not 450 <= y < 800:
                    continue
                size = 28 * (y - h) / (640 - h)
                body = (ys > y - size) & (ys <= y)
                cols[k, body, lane, :, :] = (230, 235, 240) if glow else (36, 135, 181)
                cols[k, (ys > y - 4) & (ys <= y), lane, :, :] = (160, 230, 250)
                cols[k, (ys > y) & (ys <= y + 4), lane, :, :] = 5
        return t, cols, VideoConfig.load(os.path.join(os.path.dirname(__file__), "..", "video", "video_config.json"))

    def test_close_notes_are_found_with_their_glow(self):
        from festival_od.video.highway import lane_heads
        notes = [(1, 1.50, False), (1, 1.59, False), (1, 1.70, True), (3, 2.20, False), (3, 2.29, True)]
        t, cols, cfg = self.columns(notes)
        heads, speed = lane_heads(t, cols, cfg)
        self.assertAlmostEqual(speed, 1.0, delta=0.04)
        for lane in (1, 3):
            want = [(t0, g) for l, t0, g in notes if l == lane]
            got = heads[lane]
            self.assertEqual(len(got), len(want), got)
            for (t0, g), (u, votes, white) in zip(want, got):
                self.assertAlmostEqual(u, t0, delta=0.01)
                self.assertGreaterEqual(votes, 30)
                self.assertEqual(white >= 0.68, g)

    def test_another_track_speed(self):
        from festival_od.video.highway import lane_heads
        t, cols, cfg = self.columns([(0, 1.5, False), (0, 1.8, False), (2, 2.0, False)], speed=2.0)
        heads, speed = lane_heads(t, cols, cfg)
        self.assertAlmostEqual(speed, 2.0, delta=0.08)
        self.assertEqual([round(u, 2) for u, _, _ in heads[0]], [1.5, 1.8])

    def test_notes_added_only_where_the_scan_row_has_none(self):
        from festival_od.video.highway import add_heads
        from festival_od.video.signals import Event
        import numpy as np
        events = [Event(time=1.0 + 0.5 * k, fall=1.05 + 0.5 * k, lane=0, white=0.1) for k in range(60)]
        heads = [[(e.time - 0.03, 70, 0.05) for e in events] + [(5.23, 70, 0.9), (40.0, 70, 0.9)], [], [], [], []]
        out = add_heads(events, heads, np.arange(0, 32, 0.01), log=lambda *_: None)
        new = [e for e in out if e not in events]
        self.assertEqual(len(new), 1)                           # 40.0 s is outside the analysed frames
        self.assertAlmostEqual(new[0].time, 5.26, delta=0.002)  # shifted onto the scan row's timing
        self.assertGreaterEqual(new[0].white, 0.6)

    def test_a_lift_lying_on_a_note(self):
        """A triangle right on a note (bright at the lane's centre only, no shadow) is added where the scan row saw one
        long pulse; a centre-only run with no note under it (a hold's beam) is not a lift."""
        import numpy as np
        from festival_od.video.highway import lane_heads, lane_lifts, add_heads
        from festival_od.video.signals import Event
        t, cols, cfg = self.columns([(2, 1.5, True), (2, 2.5, False)])
        view = cfg.highway_view
        h, a = view["horizon"], view["a"]
        ys = 450 + 2 * np.arange(172)
        for k, tk in enumerate(t):
            y = h + a / (a / (640 - h) - (tk - 1.5))                      # the note's rim
            size = 28 * (y - h) / (640 - h)
            if 450 <= y < 800:
                cols[k, (ys > y - 2.2 * size) & (ys <= y - size), 2, 1, :] = 235   # the lift, centre column only
            y = h + a / (a / (640 - h) - (tk - 3.2))                      # a lone centre-only run
            if 450 <= y < 800:
                cols[k, (ys > y - size) & (ys <= y), 4, 1, :] = 235
        heads, speed = lane_heads(t, cols, cfg)
        lifts = lane_lifts(t, cols, cfg, speed, heads)
        self.assertEqual([round(u, 1) for u, _ in lifts[2]], [1.6])
        self.assertEqual(lifts[4], [])
        events = [Event(time=0.2 + 0.25 * k, fall=0.25 + 0.25 * k, lane=0, white=0.1) for k in range(60)]
        heads[0] = [(e.time - 0.03, 70, 0.05) for e in events]          # the scan row sees notes 30 ms after the heads
        events += [Event(time=1.53, fall=1.53, lane=2, white=0.9, length_s=0.15),      # note + lift = one long pulse
                   Event(time=2.53, fall=2.56, lane=2, white=0.1)]
        out = add_heads(sorted(events, key=lambda e: e.time), heads, t, lifts=lifts, log=lambda *_: None)
        new = [e for e in out if e.lift]
        self.assertEqual(len(new), 1)
        self.assertAlmostEqual(new[0].time, 1.6, delta=0.03)
        self.assertGreaterEqual(new[0].white, 0.6)                     # glows with its note
        self.assertEqual([e.length_s for e in out if e.lane == 2 and not e.lift], [0.0, 0.0])   # the "hold" was two notes

    def test_highway_columns_dropped_from_a_capture(self):
        import tempfile
        import numpy as np
        from festival_od.video.source import FcapSource, FcapWriter, drop_region
        scan = {"id": 1, "name": "scan", "y0": 640, "y1": 641, "x0": 0, "x1": 4, "step": 1}
        lanes = {"id": 9, "name": "lanes", "y0": 0, "y1": 1, "x0": 0, "x1": 1720, "step": 1}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.fcap")
            with FcapWriter(path, [scan, lanes], extra={"mode": "auto"}) as w:
                for k in range(20):
                    w.write(1, k * 0.01, np.full((1, 4, 3), k, np.uint8))
                    w.write(9, k * 0.01, np.full((1, 1720, 3), 200, np.uint8))
                    if k == 5:
                        w.key(0.05, 68, True)
                w.note(0.2, {"mode": "learn"})
            self.assertGreater(drop_region(path, "lanes", highway_added=1), 0)
            src = FcapSource(path)
            self.assertEqual([r["name"] for r in src.regions.values()], ["scan"])
            self.assertEqual(len(src.times[1]), 20)
            self.assertEqual(src.data[1][7].max(), 7)
            self.assertEqual(src.keys, [(0.05, 68, True)])
            self.assertEqual((src.header["mode"], src.header["highway_added"]), ("learn", 1))


class MultiplierRing(unittest.TestCase):
    """video/ring.py on made-up ring pictures (the sample row of the capture region "mult")."""
    CYAN, DARK, ORANGE, PURPLE = (230, 220, 40), (20, 20, 25), (90, 200, 210), (175, 90, 100)   # BGR

    def px(self, steps=0, lit=0, segs=5, glow=None):
        from festival_od.video.ring import DEFAULT
        g = DEFAULT
        na, nr, ns, ng = g["arc_points"], len(g["arc_radii"]), g["seg_points"], g["glow_points"]
        out = np.empty((na * nr + ns + ng, 3), np.uint8)
        out[:] = self.DARK
        out[:(int(steps * 7.2) + 1 if steps else 0) * nr] = self.CYAN if lit < segs else self.DARK
        if lit >= segs:
            out[:na * nr] = self.CYAN                   # the top level: the whole arc
        out[na * nr:na * nr + ns * lit // segs] = self.CYAN
        out[na * nr + ns:] = glow or self.ORANGE
        return out

    def test_overdrive_gold_and_white_count_as_lit(self):
        """During Overdrive the arc and the segments turn gold, when it ends they flash white: still read (a game run read
        them as empty and found 4 false misses, one at every Overdrive press)."""
        from festival_od.video.ring import read
        cyan = read(self.px(steps=4, lit=2))
        for colour in ((40, 205, 229), (180, 215, 223)):          # gold, white (BGR, from the run)
            p = self.px(steps=4, lit=2)
            p[(p == self.CYAN).all(axis=1)] = colour
            r = read(p)
            self.assertAlmostEqual(r.fill, cyan.fill, delta=0.02)
            self.assertAlmostEqual(r.seg, cyan.seg, delta=0.03)

    def feed(self, seq, segs=5, fps=60.0, t0=0.0):
        """seq = [(frames, steps, lit, highway, paused, glow)] -> (events, reader)"""
        from festival_od.video.ring import MultRing
        ring, ev, t = MultRing(), [], t0
        for frames, steps, lit, hw, paused, glow in seq:
            for _ in range(frames):
                ev += ring.feed(t, self.px(steps, lit, segs, glow), hw, paused)
                t += 1 / fps
        return ev, ring

    @staticmethod
    def play(n, start=0, segs=5, per=6, glow=None):
        """n hit notes from progress `start`, `per` frames each (the top level stays full)"""
        out = []
        for p in range(start, start + n + 1):
            lit = min(segs, p // 10)
            out.append((per, 0 if lit >= segs else p % 10, lit, True, False, glow))
        return out

    def test_points_and_region(self):
        from festival_od.video.ring import ring_points, mult_region, geometry, sample, read
        cfg = VideoConfig.load(os.path.join(os.path.dirname(__file__), "..", "video", "video_config.json"))
        pts = ring_points(geometry(cfg))
        self.assertEqual(mult_region(cfg), {"id": 10, "name": "mult", "y0": 0, "y1": 1, "x0": 0, "x1": len(pts), "step": 1})
        self.assertTrue(all(905 <= y <= 1003 and 911 <= x <= 1024 for x, y in pts))
        frame = np.zeros((1080, 1920, 3), np.uint8)
        want = self.px(steps=4, lit=2)
        for (x, y), c in zip(pts, want):
            frame[y, x] = c
        got = sample(frame, pts)
        self.assertEqual(got.shape, (1, len(pts), 3))
        r = read(got)
        self.assertEqual((round(r.fill * 10 - 0.25), round(r.seg * 5), r.fc), (4, 2, 1))

    def test_flawless_run_levels_up_and_never_misses(self):
        ev, ring = self.feed([(60, 0, 0, True, False, None)] + self.play(70))
        self.assertEqual([e.level for e in ev if e.kind == "level"], [2, 3, 4, 5, 6])
        self.assertFalse([e for e in ev if e.kind == "miss"])
        self.assertEqual((ring.level, ring.steps), (6, 0))

    def test_miss_is_found_with_level_and_fill_before(self):
        seq = [(60, 0, 0, True, False, None)] + self.play(25) + [(40, 0, 0, True, False, self.PURPLE)] + \
            self.play(3, per=8, glow=self.PURPLE)
        ev, ring = self.feed(seq)
        miss = [e for e in ev if e.kind == "miss"]
        self.assertEqual([(e.level, e.steps, e.fc) for e in miss], [(3, 5, 1)])
        self.assertAlmostEqual(miss[0].t, (60 + 26 * 6) / 60.0, delta=1e-6)     # the first empty frame
        self.assertEqual((ring.level, ring.steps, ring.fc), (1, 3, 0))

    def test_one_empty_frame_or_a_fade_is_no_miss(self):
        flash = [(60, 0, 0, True, False, None)] + self.play(14) + [(1, 0, 0, True, False, None)] + \
            [(30, 4, 1, True, False, None)]
        ev, _ = self.feed(flash)
        self.assertFalse([e for e in ev if e.kind == "miss"])
        fade = [(60, 0, 0, True, False, None)] + self.play(14) + [(8, 0, 0, True, False, None),
                                                                  (120, 0, 0, False, False, None),
                                                                  (60, 4, 1, True, False, None)]
        ev, ring = self.feed(fade)                     # the HUD fades out before the rings go at a break
        self.assertFalse([e for e in ev if e.kind == "miss"])
        self.assertEqual((ring.level, ring.steps), (2, 4))

    def test_miss_then_pause_menu(self):
        seq = [(60, 0, 0, True, False, None)] + self.play(14) + [(6, 0, 0, True, False, None),
                                                                 (60, 0, 0, False, True, None)]
        ev, _ = self.feed(seq)
        self.assertEqual([(e.kind, e.level, e.steps) for e in ev if e.kind == "miss"], [("miss", 2, 4)])

    def test_three_segments(self):
        ev, ring = self.feed([(60, 0, 0, True, False, None)] + self.play(40, segs=3), segs=3)
        self.assertEqual(ring.max_segments, 3)
        self.assertEqual([e.level for e in ev if e.kind == "level"], [2, 3, 4])
        self.assertFalse([e for e in ev if e.kind == "miss"])


if __name__ == "__main__":
    unittest.main()
