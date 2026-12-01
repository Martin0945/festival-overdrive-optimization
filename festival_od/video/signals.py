"""Pure-numpy analysis: per-frame lane colours -> notes, phrases, Chart.

Method: watch a thin scan line across the highway, above the hit line (so hit effects do
not interfere). A note head crossing the scan line makes the lane colour change for a short
time; a hold tail keeps it changed for as long as the hold lasts. In the TIME domain this is
exact regardless of perspective: the time a note spends on the scan line equals its musical
duration. Only relative timing matters for the optimizer, so the scan-line -> hit-line
travel time can be ignored (offset_s).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from typing import List, Optional, Sequence, Tuple

import numpy as np

from ..model import Chart, Note


@dataclass
class VideoConfig:
    scan_y: int = 800                 # pixel row of the scan line (above the hit line)
    scan_thickness: int = 3           # rows averaged
    # x-range per lane: choose a NARROW strip around each lane centre (inside hold tails)
    lanes: List[Tuple[int, int]] = field(default_factory=lambda: [(900, 920)])
    hi_threshold: float = 50.0        # colour change (0-255) that starts a note
    lo_threshold: float = 20.0        # colour change below which a note/hold has ended
    noise_sigmas: float = 5.0         # thresholds are raised to at least this many noise sigmas
    min_pulse_s: float = 0.03         # shorter blips are noise / beat lines crossing the lane
    head_min_s: float = 0.03          # note-head duration is estimated from pulses of this length ...
    head_max_s: float = 0.15          # ... up to this length (longer ones are holds)
    fall_fraction: float = 0.4        # a note/hold ends when the signal drops below this fraction of its peak
    line_peak_max: float = 90.0       # pulses shorter than min_pulse_s are only kept if their peak reaches this
    min_peak_fraction: float = 0.0    # OFF by default (0): pulses weaker than this fraction of the lane's median pulse are dropped
    min_phrase_notes: int = 2         # fewer glowing notes in a row are not a phrase (false detections)
    beat_line_min: float = 8.0        # minimum strength of a beat line (for tempo estimation)
    sustain_min_s: float = 0.15       # holds shorter than this are treated as taps
    chord_tol_s: float = 0.03         # onsets closer than this (any lane) form one chord
    signal_mix: float = 0.0           # 0 = mean |colour change| over R,G,B; 1 = max over channels (helps saturated notes)
    merge_onset_s: float = 0.08       # pulses in the SAME lane starting closer than this are one note split in two
    od_whiteness: float = 0.6         # min/max channel ratio of a note colour above which it is glowing/white
    od_whiteness_soft: float = 0.35   # a note this white, between two glowing notes, counts as glowing too
    color_half_width: int = 25        # glow/colour is judged on a strip this far to each side of the lane centre
    phrase_gap_beats: float = 6.0     # gap from the END of a glowing note to the next glowing note that starts a new phrase
    offset_s: float = 0.0             # constant shift (irrelevant for optimization)
    timestamps: str = "pos_msec"      # "pos_msec" (video timestamps) or "index" (frame/fps)

    @classmethod
    def load(cls, path: str) -> "VideoConfig":
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        d = {k: v for k, v in d.items() if not k.startswith("_")}
        if "lanes" in d:
            d["lanes"] = [tuple(x) for x in d["lanes"]]
        return cls(**d)

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2)


@dataclass
class Event:
    time: float       # onset (s)
    fall: float       # end of the pulse (s)
    lane: int
    white: float      # whiteness of the note colour, 0..1
    length_s: float = 0.0
    peak: float = 0.0     # strongest colour change seen on the scan line


# ------------------------------------------------------------------ frames
def sample_frame_both(frame_bgr: np.ndarray, cfg: VideoConfig):
    """Mean RGB per lane of (narrow strip for timing, wide strip for colour) -> two (lanes, 3) arrays."""
    y0 = max(0, cfg.scan_y - cfg.scan_thickness // 2)
    strip = frame_bgr[y0:y0 + cfg.scan_thickness, :, ::-1]
    n = np.empty((len(cfg.lanes), 3), dtype=np.float64)
    w = np.empty_like(n)
    for i, (x0, x1) in enumerate(cfg.lanes):
        n[i] = strip[:, x0:x1].reshape(-1, 3).mean(axis=0)
        c = (x0 + x1) // 2
        w[i] = strip[:, max(0, c - cfg.color_half_width):c + cfg.color_half_width].reshape(-1, 3).mean(axis=0)
    return n, w


def sample_frame(frame_bgr: np.ndarray, cfg: VideoConfig) -> np.ndarray:
    return sample_frame_both(frame_bgr, cfg)[0]


def estimate_background(x: np.ndarray) -> np.ndarray:
    """x: (frames, lanes, 3). Background = median of the darkest 60 % of frames per lane
    (notes are brighter than the lane, so they are excluded; robust to many/long holds)."""
    bg = np.empty(x.shape[1:], dtype=np.float64)
    lum = x.mean(axis=2)
    for l in range(x.shape[1]):
        keep = lum[:, l] <= np.percentile(lum[:, l], 60)
        bg[l] = np.median(x[keep, l], axis=0)
    return bg


def lane_signal(colors: np.ndarray) -> np.ndarray:
    return np.abs(colors - estimate_background(colors)).sum(axis=2) / 3.0


# ------------------------------------------------------------------ pulses
def detect_pulses(t: np.ndarray, s: np.ndarray, hi: float, lo: float, min_pulse_s: float,
                  fall_fraction: float = 0.4, line_peak_max: float = 90.0):
    """Pulses = notes/holds on the scan line, with linear sub-frame interpolation of both edges.

    Start: the signal crosses `hi` (or jumps up by `hi` in one frame). End: it drops below
    max(lo, fall_fraction x the pulse's running peak). Holds end with a sharp drop followed by a slow
    afterglow, and the afterglow must neither extend the hold nor swallow the next note.
    Short pulses (< min_pulse_s) are dropped unless strong (beat lines are short AND weak).
    Returns (rise, fall, first_frame, end_frame, peak) tuples."""
    n, out, k = len(s), [], 0
    while k < n:
        if not (s[k] >= hi and (k == 0 or s[k - 1] < hi or s[k] - s[k - 1] >= hi)):
            k += 1
            continue
        if k > 0 and s[k - 1] < hi:
            r0 = t[k - 1] + (hi - s[k - 1]) / (s[k] - s[k - 1]) * (t[k] - t[k - 1])
        else:
            r0 = t[k]
        peak, j = s[k], k
        while j + 1 < n and s[j + 1] >= max(lo, fall_fraction * peak):
            j += 1
            peak = max(peak, s[j])
        thr = max(lo, fall_fraction * peak)
        if j + 1 < n and s[j] > thr > s[j + 1]:
            f = t[j] + (s[j] - thr) / (s[j] - s[j + 1]) * (t[j + 1] - t[j])
        else:
            f = t[min(j + 1, n - 1)]
        out.append((r0, f, k, j + 1, float(peak)))
        k = j + 1
    return [p for p in out if p[1] - p[0] >= min_pulse_s or p[4] >= line_peak_max]


def detect_events(times: Sequence[float], colors: np.ndarray, cfg: VideoConfig,
                  wide: Optional[np.ndarray] = None, grid: Optional[dict] = None):
    """colors: (frames, lanes, 3) narrow strips (timing). wide: same, wide strips (glow). -> (events, stats)"""
    t = np.asarray(times, dtype=np.float64)
    wide = colors if wide is None else wide
    bg = estimate_background(colors)
    d = colors - bg
    s = np.abs(d).sum(axis=2) / 3.0                      # (frames, lanes)
    if cfg.signal_mix > 0:
        # saturated notes (dark red) change ONE channel a lot but the mean little; lines/glows change all equally
        s = (1 - cfg.signal_mix) * s + cfg.signal_mix * np.abs(d).max(axis=2)
    dw = wide - estimate_background(wide)
    dt = float(np.median(np.diff(t))) if len(t) > 1 else 1 / 60
    raw, stats = [], []
    for lane in range(s.shape[1]):
        sig = s[:, lane]
        quiet = sig[sig < cfg.hi_threshold]              # noise from frames without notes
        sigma = 1.4826 * float(np.median(np.abs(quiet - np.median(quiet)))) if len(quiet) else 0.0
        hi = max(cfg.hi_threshold, cfg.noise_sigmas * sigma)
        lo = max(cfg.lo_threshold, 0.4 * cfg.noise_sigmas * sigma)
        ps = detect_pulses(t, sig, hi, lo, cfg.min_pulse_s, cfg.fall_fraction, cfg.line_peak_max)
        ref = float(np.median([p[4] for p in ps])) if len(ps) >= 5 else 0.0
        weak = [p for p in ps if p[4] < cfg.min_peak_fraction * ref]
        ps = [p for p in ps if p[4] >= cfg.min_peak_fraction * ref]
        stats.append(dict(lane=lane, pulses=len(ps), weak_rejected=len(weak), noise_sigma=round(sigma, 2),
                          hi=round(hi, 1), lo=round(lo, 1), peak=round(float(sig.max()), 1), ref=round(ref, 1)))
        for rise, fall, k0, k1, peak in ps:
            on_grid = False
            if grid and fall - rise < 0.12:
                ph = ((rise - grid["phase"] + grid["period"] / 2) % grid["period"]) - grid["period"] / 2
                on_grid = abs(ph) < 0.03
            if on_grid:
                # short pulse on a beat: a line crosses ALL lanes at once, a real note mostly one or two
                win = s[max(0, k0 - 2):k1 + 2]
                others = sum(1 for l2 in range(s.shape[1]) if l2 != lane and win[:, l2].max() >= max(6.0, 0.4 * peak))
                if others >= 2:
                    continue
            if fall - rise < 2.2 * dt:
                # at most ~2 frames long: a beat line crossing the whole highway is about equally strong in
                # the other lanes, a real note (even on the same beat) is far stronger than the line there
                win = s[max(0, k0 - 1):k1 + 1]
                others = sum(1 for l2 in range(s.shape[1]) if l2 != lane and win[:, l2].max() >= max(8.0, 0.5 * peak))
                if others >= min(3, s.shape[1] - 1):
                    continue
            if raw and raw[-1][2] == lane and rise - raw[-1][0] < cfg.merge_onset_s:
                # one note split in two pulses (1-frame bright rim + darker body, or head + hold): one note
                # from the first rise to the last fall; every part's head takes part in the glow test
                p = raw[-1]
                raw[-1] = (p[0], max(p[1], fall), lane, p[3], max(p[4], k1), p[5], max(p[6], peak),
                           p[7] + [(rise, fall, k0, k1)])
                continue
            raw.append((rise, fall, lane, k0, k1, hi, peak, [(rise, fall, k0, k1)]))
    if not raw:
        return [], stats
    durs = [q[1] - q[0] for x in raw for q in x[7]]
    heads = [x for x in durs if cfg.head_min_s <= x <= cfg.head_max_s]
    head = float(np.median(heads)) if heads else 2 * cfg.head_min_s   # typical note-head duration (taps only)
    events = []
    for rise, fall, lane, k0, k1, hi, peak, parts in raw:
        # glow test on the head only, on the wide strip: the LEAST white frame above threshold.
        # A glowing note is white all over; coloured notes have pale highlights but a saturated body.
        ks = [k for r0, _, a, b in parts for k in range(a, b) if t[k] <= r0 + head and s[k, lane] >= hi] or [k0]
        ratios = []
        for k in ks:
            c = np.clip(dw[k, lane], 0, None)
            ratios.append(float(c.min() / c.max()) if c.max() > 0 else 0.0)
        onset = rise + head / 2 + cfg.offset_s
        length = fall + cfg.offset_s - onset
        events.append(Event(onset, fall + cfg.offset_s, lane, min(ratios),
                            length if length >= cfg.sustain_min_s else 0.0, peak))
    events.sort(key=lambda e: e.time)
    for st in stats:
        st["head_s"] = round(head, 4)
    return events, stats


# ------------------------------------------------------------------ beat lines
def detect_beat_lines(times: Sequence[float], colors: np.ndarray, cfg: VideoConfig) -> np.ndarray:
    """Thin lines that cross the whole highway (beats/measures) show up in all lanes at once.
    Use the 3rd strongest lane per frame: notes occupy at most 1-2 lanes, lines occupy all."""
    t = np.asarray(times, dtype=np.float64)
    sig = lane_signal(colors)
    if sig.shape[1] < 3 or len(t) < 5:
        return np.array([])
    m = np.sort(sig, axis=1)[:, ::-1][:, 2]
    base = float(np.median(m))
    sigma = 1.4826 * float(np.median(np.abs(m - base)))
    thr = base + max(cfg.beat_line_min, 6 * sigma)
    peaks = [k for k in range(1, len(m) - 1) if m[k] >= thr and m[k] >= m[k - 1] and m[k] > m[k + 1]]
    merged = []
    for k in peaks:                                   # keep the strongest of peaks closer than 0.15 s
        if merged and t[k] - t[merged[-1]] < 0.15:
            if m[k] > m[merged[-1]]:
                merged[-1] = k
        else:
            merged.append(k)
    out = []
    for k in merged:
        y0, y1, y2 = m[k - 1], m[k], m[k + 1]
        den = y0 - 2 * y1 + y2
        off = float(np.clip(0.5 * (y0 - y2) / den, -0.5, 0.5)) if den != 0 else 0.0
        out.append(t[k] + off * (t[k + 1] - t[k - 1]) / 2.0)
    return np.array(out)


def describe_beat_lines(lines: np.ndarray):
    """-> (typical gap in s, BPM, fraction of regular gaps) or None."""
    if len(lines) < 4:
        return None
    g = np.diff(lines)
    base = float(np.median(g[g < 1.5 * np.percentile(g, 25)]))
    regular = float(np.mean(np.abs(g - base) < 0.08 * base))
    return base, 60.0 / base, regular


def fit_beat_grid(lines: Sequence[float], t_min: float = 0.2, t_max: float = 1.2):
    """Fit a constant beat grid t = phase + k*period to detected line times.

    Robust to missing lines (only some beats are visible) and to a few spurious detections:
    scan the period, score = length of the mean phase vector of the lines folded on it, take the
    LARGEST period that fits as well as the best one (sub-harmonics fit equally well), then refine
    with a regression on the lines that lie on the grid. Returns dict or None."""
    x = np.asarray(lines, dtype=np.float64)
    if len(x) < 8:
        return None
    periods = np.arange(t_min, t_max, 0.0005)
    r = np.abs(np.exp(2j * np.pi * x[None, :] / periods[:, None]).sum(axis=1)) / len(x)
    ok = np.where(r >= 0.85 * r.max())[0]
    p0 = periods[ok.max()]
    win = (periods > 0.97 * p0) & (periods < 1.03 * p0)
    period = float(periods[win][np.argmax(r[win])])
    phase = float(np.angle(np.exp(2j * np.pi * x / period).sum()) * period / (2 * np.pi))
    k = np.round((x - phase) / period)
    on = np.abs(x - phase - k * period) < 0.15 * period
    if on.sum() >= 4:
        slope, icpt = np.polyfit(k[on], x[on], 1)
        period, phase = float(slope), float(icpt)
    return dict(period=period, bpm=60.0 / period, phase=phase, on_grid=float(on.mean()),
                lines=int(len(x)), distinct=int(len(set(k[on]))), strength=float(r.max()))


# ------------------------------------------------------------------ chart
def make_beat_fn(tempo_map: Sequence[Tuple[float, float]], t0: float):
    """tempo_map: [(time_s, bpm), ...] -> beats(t) measured from t0 (piecewise linear)."""
    tm = sorted(tempo_map)
    times = [tm[0][0]] + [x[0] for x in tm[1:]]
    beats = [0.0]
    for i in range(1, len(tm)):
        beats.append(beats[-1] + (times[i] - times[i - 1]) * tm[i - 1][1] / 60.0)
    origin = _beat_at(t0, times, beats, tm)

    def fn(t):
        return _beat_at(t, times, beats, tm) - origin
    return fn


def _beat_at(t, times, beats, tm):
    i = max(0, np.searchsorted(times, t, side="right") - 1)
    return beats[i] + (t - times[i]) * tm[i][1] / 60.0


def build_chart(events: List[Event], tempo_map, timesig=(4, 4), cfg: Optional[VideoConfig] = None,
                song_start_s: Optional[float] = None) -> Chart:
    cfg = cfg or VideoConfig()
    if not events:
        return Chart([], [], [(0.0, tempo_map[0][1])], [(0.0, *timesig)])
    t0 = events[0].time if song_start_s is None else song_start_s
    beat = make_beat_fn(tempo_map, t0)

    # group simultaneous onsets (chords) into one note
    groups, cur = [], [events[0]]
    for e in events[1:]:
        if e.time - cur[0].time <= cfg.chord_tol_s:
            cur.append(e)
        else:
            groups.append(cur)
            cur = [e]
    groups.append(cur)

    notes, whites, times_s = [], [], []
    for g in groups:
        b = beat(float(np.mean([e.time for e in g])))
        length = max(beat(e.time + e.length_s) - beat(e.time) for e in g)
        notes.append(Note(round(b, 5), round(length, 5), tuple(sorted({e.lane for e in g}))))
        whites.append(float(np.mean([e.white for e in g])))
        times_s.append(float(np.mean([e.time for e in g])))
    od = [w >= cfg.od_whiteness for w in whites]
    for i in range(1, len(notes) - 1):       # a pale note between two glowing ones is glowing too
        if not od[i] and whites[i] >= cfg.od_whiteness_soft and whites[i - 1] >= cfg.od_whiteness \
                and whites[i + 1] >= cfg.od_whiteness:
            od[i] = True

    phrases, info = [], []
    start = last = None

    def close(i_end):
        nonlocal start, last
        if start is None:
            return
        if last - start + 1 < cfg.min_phrase_notes:         # lone glowing "notes" are false detections
            start = last = None
            return
        nxt = notes[i_end].beat if i_end < len(notes) else notes[last].beat + 1.0
        phrases.append((notes[start].beat, notes[last].beat + min(0.25, 0.5 * max(nxt - notes[last].beat, 0.0))))
        info.append(dict(start_s=times_s[start], end_s=times_s[last], notes=last - start + 1))
        start = last = None

    for i, n in enumerate(notes):
        if od[i]:
            if start is None:
                start = i
            last = i
        elif start is not None:          # first non-glowing note of any colour ends the phrase
            close(i)
    close(len(notes))

    tempos = [(max(0.0, beat(t)), bpm) for t, bpm in sorted(tempo_map)]
    tempos[0] = (0.0, tempos[0][1])
    chart = Chart(notes, phrases, tempos, [(0.0, timesig[0], timesig[1])])
    chart.phrase_info = info
    return chart
