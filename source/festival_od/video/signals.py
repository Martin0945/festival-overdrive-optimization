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
from dataclasses import asdict, dataclass, field, replace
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
    head_ref_s: float = 0.077         # ... and this long at highway speed 1, where the times here were set. The speed is a
    fast_highway: float = 0.75        # setting of the game: heads shorter than this x head_ref_s = a faster highway, then the
    fast_hi_fraction: float = 0.4     # times of a note's passage shrink with it and hi_threshold falls to this x the lane's
                                      # typical peak, at least 2 x lo_threshold (0 = off)
    fall_fraction: float = 0.4        # a note/hold ends when the signal drops below this fraction of its peak
    line_peak_max: float = 90.0       # pulses shorter than min_pulse_s are only kept if their peak reaches this
    min_peak_fraction: float = 0.0    # OFF by default (0): pulses weaker than this fraction of the lane's median pulse are dropped
    min_phrase_notes: int = 2         # fewer glowing notes in a row are not a phrase (false detections)
    beat_line_min: float = 8.0        # minimum strength of a beat line (for tempo estimation)
    sustain_min_s: float = 0.15       # holds shorter than this are treated as taps
    chord_tol_s: float = 0.03         # onsets closer than this (different lanes) form one chord
    signal_mix: float = 0.0           # 0 = mean |colour change| over R,G,B; 1 = max over channels (helps saturated notes)
    merge_onset_s: float = 0.08       # pulses in the SAME lane starting closer than this are one note split in two
    od_whiteness: float = 0.6         # min/max channel ratio of a note colour above which it is glowing/white
    od_whiteness_soft: float = 0.35   # a note this white, between two glowing notes, counts as glowing too
    color_half_width: int = 25        # glow/colour is judged on a strip this far to each side of the lane centre
    phrase_gap_beats: float = 6.0     # gap from the END of a glowing note to the next glowing note that starts a new phrase
    offset_s: float = 0.0             # constant shift (irrelevant for optimization)
    timestamps: str = "pos_msec"      # "pos_msec" (video timestamps) or "index" (frame/fps)
    lift_grey: float = 0.18           # a pulse turning from coloured to grey (saturation below this) = note + lift (0 = off)
    lift_colour: float = 0.3          # ... after lift_frames frames more saturated than this (a coloured note)
    lift_bright: float = 120.0        # the grey part must be at least this bright (not the dark highway)
    lift_frames: int = 2
    lift_gap_colour: float = 0.6      # a lift merged across a gap: the note before it at least this saturated ...
    lift_gap_pale: float = 0.5        # ... and the triangle part paler than this (median saturation)
    lift_gap_max_s: float = 0.12      # ... and short (a hold beam is long)
    lift_tint: float = 0.35           # a lift glued to its note may be tinted instead of grey (blue lane): below this
    lift_side: float = 0.55           # a triangle by its SHAPE: the note's sides are darker than this x its centre ...
    lift_side_s: float = 0.04         # ... for at least this long (a spark below a glowing note: at most 0.033 s) ...
    spark_max_s: float = 0.034        # ... on a fast highway too: a spark's length does not depend on the highway speed
    lift_base_s: float = 0.012        # ... with a flat base this long (a spark is a thin streak); needs the lane profile
    # song state (v0.3): the highway is on screen when the coloured rings at the hit line are visible.
    # Empty ring_x = off (the whole video is treated as playing).
    od_bar_rows: List[int] = field(default_factory=lambda: [903, 905])   # rows through the Overdrive bar
    od_bar_x: List[int] = field(default_factory=list)  # [left, right] end of the bar; empty = not measured
    ring_y: int = 870                 # pixel row through the rings at the hit line
    ring_x: List[int] = field(default_factory=list)    # ring centres, one per lane
    ring_hue: List[int] = field(default_factory=list)  # OpenCV hue (0-179) of every ring
    ring_half_width: int = 40
    min_rings: int = 4                # this many rings visible = highway on screen
    state_margin_s: float = 0.3       # frames this close to a highway on/off change are ignored (fades)
    min_play_s: float = 2.0           # shorter highway intervals are ignored (flashes in the lobby)
    # live capture (v0.6): screen strips the overlay records, [{"id", "name", "y0", "y1", "x0", "x1", "step",
    # "fps" (0 = every frame), "when" ("always" / "highway" / "after_song"), "max_records"}]; see source.py
    capture_regions: List[dict] = field(default_factory=list)
    travel_s: float = 0.40            # a note needs this long from the scan row to the hit line (screen sync; measured
                                      # on the presses of a live capture, see songs/settings.json)

    highway_view: dict = field(default_factory=dict)  # perspective of the highway, for the overlay's marks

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
    lift: bool = False    # grey triangle split off the note in front of it
    glow: bool = False    # glowing in another take of the song (merge.py): the phrase was broken before it here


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


def sample_profile(frame_bgr: np.ndarray, cfg: VideoConfig) -> np.ndarray:
    """Mean RGB of ten 10 px columns across every lane (centre -50..+50 px) -> (lanes, 10, 3): the width of what
    crosses the scan line. A note fills the lane, the triangle of a lift only its middle."""
    y0 = max(0, cfg.scan_y - cfg.scan_thickness // 2)
    row = frame_bgr[y0:y0 + cfg.scan_thickness, :, ::-1].mean(axis=0)
    out = np.zeros((len(cfg.lanes), 10, 3))
    for i, (x0, x1) in enumerate(cfg.lanes):
        for k in range(10):
            x = (x0 + x1) // 2 - 50 + 10 * k
            px = row[max(0, x):max(0, x + 10)]
            if len(px):
                out[i, k] = px.mean(axis=0)
    return out


def sample_frame(frame_bgr: np.ndarray, cfg: VideoConfig) -> np.ndarray:
    return sample_frame_both(frame_bgr, cfg)[0]


def frame_state(frame_bgr: np.ndarray, cfg: VideoConfig) -> Tuple[int, int, float]:
    """-> (number of visible hit-line rings, 1 if the player's pause menu is open, Overdrive bar fill 0..1 or -1).

    Rings: saturated pixels of the expected hue around each ring centre. Pause menu (Esc): a uniform dark navy
    bar at the top of the screen with the yellow-underlined 'SONG MENU' tab (the song keeps running under it)."""
    if not cfg.ring_x:
        return len(cfg.lanes), 0, -1.0
    y0 = max(0, cfg.ring_y - 10)
    band = frame_bgr[y0:cfg.ring_y + 10]
    rings = 0
    for x, hue in zip(cfg.ring_x, cfg.ring_hue):
        seg = band[:, max(0, x - cfg.ring_half_width):x + cfg.ring_half_width].reshape(-1, 3).astype(np.int32)
        b, g, r = seg[:, 0], seg[:, 1], seg[:, 2]
        mx, mn = seg.max(axis=1), seg.min(axis=1)
        sat = np.where(mx > 0, 255 * (mx - mn) // np.maximum(mx, 1), 0)
        d = np.maximum(mx - mn, 1)
        h6 = np.where(mx == r, ((g - b) * 60 // d) % 360, np.where(mx == g, (b - r) * 60 // d + 120,
                                                                       (r - g) * 60 // d + 240)) // 2
        dh = np.abs(h6 - hue)
        dh = np.minimum(dh, 180 - dh)
        if np.mean((dh < 12) & (sat > 100) & (mx > 120)) > 0.08:
            rings += 1
    pause = 0
    if frame_bgr.shape[0] > 70 and frame_bgr.shape[1] >= 1900:
        bar = frame_bgr[10:55, 1000:1900].reshape(-1, 3)
        m, sd = bar.mean(axis=0), bar.std(axis=0)
        tab = frame_bgr[60:68, 30:180].reshape(-1, 3).astype(np.int32)
        yellow = np.mean((tab[:, 1] > 200) & (tab[:, 2] > 200) & (tab[:, 0] < 120))
        if m[0] > 40 and m[1] < 30 and m[2] < 30 and sd.max() < 10 and yellow > 0.8:
            pause = 1
    return rings, pause, od_fill(frame_bgr, cfg)


def od_fill(frame_bgr: np.ndarray, cfg: VideoConfig) -> float:
    """Overdrive bar under the hit line: fraction of its length that is orange (25 % per completed phrase)."""
    if not cfg.od_bar_x or frame_bgr.shape[0] <= max(cfg.od_bar_rows):
        return -1.0
    x0, x1 = cfg.od_bar_x
    n = 0.0
    for y in cfg.od_bar_rows:
        r = frame_bgr[y, x0:x1].astype(np.int32)
        n += np.count_nonzero((r[:, 2] > 180) & (r[:, 1] > 80) & (r[:, 1] < 210) & (r[:, 0] < 100))
    return float(min(1.0, n / len(cfg.od_bar_rows) / max(1, x1 - x0)))


def _runs(flags: np.ndarray):
    """Boolean array -> [(first, last_exclusive)] of True runs."""
    f = np.concatenate([[False], np.asarray(flags, bool), [False]])
    d = np.diff(f.astype(np.int8))
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def song_states(times: np.ndarray, state: np.ndarray, cfg: VideoConfig):
    """Per-frame (rings, pause) -> dict(play=mask of frames to analyse, segments=[(t0, t1)] with the highway on,
    breaks=[(t0, t1)] gaps inside the song without a pause, pauses=[(t0, t1)] player pauses, song=(t0, t1))."""
    t = np.asarray(times, dtype=np.float64)
    on = state[:, 0] >= cfg.min_rings
    dt = float(np.median(np.diff(t))) if len(t) > 1 else 1 / 60
    # close short dropouts: a hit flash can hide a ring for a frame or two, and on dense notes one or two rings for
    # 0.33 s (Bling-Bang-Bang-Born). A real break or fade takes all the rings away
    for a, b in _runs(~on):
        if 0 < a and b < len(on) and t[b - 1] - t[a] < (1.0 if state[a:b, 0].min() >= 2 else 0.25):
            on[a:b] = True
    segs = [(a, b) for a, b in _runs(on) if t[b - 1] - t[a] >= cfg.min_play_s]
    play = np.zeros(len(t), bool)
    for a, b in segs:
        play[(t >= t[a] + cfg.state_margin_s) & (t <= t[b - 1] - cfg.state_margin_s)] = True
    pause_f = state[:, 1] > 0
    pauses = [(float(t[a]), float(t[b - 1] + dt)) for a, b in _runs(pause_f)]
    if segs:
        song = (float(t[segs[0][0]]), float(t[segs[-1][1] - 1]))
        pauses = [p for p in pauses if song[0] - 1 <= p[0] <= song[1] + 1]
    else:
        song = None
    gaps = [(float(t[segs[i][1] - 1]), float(t[segs[i + 1][0]])) for i in range(len(segs) - 1)]
    breaks = [g for g in gaps if not any(p[0] < g[1] and p[1] > g[0] for p in pauses)]
    return dict(play=play, segments=[(float(t[a]), float(t[b - 1])) for a, b in segs], breaks=breaks,
                pauses=pauses, song=song)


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
                  fall_fraction: float = 0.4, line_peak_max: float = 90.0, min_gap_s: float = 0.25):
    """Pulses = notes/holds on the scan line, with linear sub-frame interpolation of both edges.

    Start: the signal crosses `hi` (or jumps up by `hi` in one frame). End: it drops below
    max(lo, fall_fraction x the pulse's running peak). Holds end with a sharp drop followed by a slow
    afterglow, and the afterglow must neither extend the hold nor swallow the next note.
    Short pulses (< min_pulse_s) are dropped unless strong (beat lines are short AND weak).
    Returns (rise, fall, first_frame, end_frame, peak) tuples."""
    n, out, k = len(s), [], 0
    # frames may be missing (breaks / pauses cut out): a pulse never spans or interpolates across such a gap.
    # A short stall (a live capture lost ~70 ms every ~5 s in game) is not a gap: it split holds in two notes.
    dts = np.diff(t)
    gap = max(3 * float(np.median(dts)), min_gap_s) if n > 1 else 0.0
    gap_after = np.append(dts > gap, True) if n > 1 else np.array([True] * n)
    while k < n:
        first = k == 0 or gap_after[k - 1]
        if not (s[k] >= hi and (first or s[k - 1] < hi or s[k] - s[k - 1] >= hi)):
            k += 1
            continue
        if not first and s[k - 1] < hi:
            r0 = t[k - 1] + (hi - s[k - 1]) / (s[k] - s[k - 1]) * (t[k] - t[k - 1])
        else:
            r0 = t[k]
        peak, j = s[k], k
        while j + 1 < n and not gap_after[j] and s[j + 1] >= max(lo, fall_fraction * peak):
            j += 1
            peak = max(peak, s[j])
        thr = max(lo, fall_fraction * peak)
        if j + 1 < n and not gap_after[j] and s[j] > thr > s[j + 1]:
            f = t[j] + (s[j] - thr) / (s[j] - s[j + 1]) * (t[j + 1] - t[j])
        elif gap_after[j]:
            f = t[j]
        else:
            f = t[min(j + 1, n - 1)]
        out.append((r0, f, k, j + 1, float(peak)))
        k = j + 1
    return [p for p in out if p[1] - p[0] >= min_pulse_s or p[4] >= line_peak_max]


def detect_events(times: Sequence[float], colors: np.ndarray, cfg: VideoConfig,
                  wide: Optional[np.ndarray] = None, grid: Optional[dict] = None, profile: Optional[np.ndarray] = None):
    """colors: (frames, lanes, 3) narrow strips (timing). wide: same, wide strips (glow). profile: (frames, lanes, 10,
    3) columns across the lane (sample_profile; lifts by their shape). -> (events, stats)

    On a faster highway (found by its short note heads) a second pass uses adapted limits: at speed 2 a head is 2-3
    frames on the scan row, its brightest part falls between two frames and the darker outer lanes peaked at 47-88
    (8 of 303 notes lost on Alien Boy)."""
    events, stats = _detect_events(times, colors, cfg, wide, grid, profile)
    k = stats[0]["speed_head_s"] / cfg.head_ref_s if events else 1.0
    if cfg.fast_hi_fraction > 0 and k < cfg.fast_highway:
        fast = replace(cfg, min_pulse_s=cfg.min_pulse_s * k,
                       head_min_s=cfg.head_min_s * k, head_max_s=cfg.head_max_s * k, merge_onset_s=cfg.merge_onset_s * k,
                       lift_gap_max_s=cfg.lift_gap_max_s * k, lift_side_s=max(cfg.lift_side_s * k, min(cfg.lift_side_s, cfg.spark_max_s)),
                       lift_base_s=cfg.lift_base_s * k)
        # a lane with hardly any note above hi_threshold (ref 0) is the darkest one: it takes the others' typical peak
        refs = [x["ref"] for x in stats if x["ref"] > 0]
        usual = float(np.median(refs)) if refs else cfg.hi_threshold / cfg.fast_hi_fraction
        his = [min(cfg.hi_threshold, max(2 * cfg.lo_threshold, cfg.fast_hi_fraction * (x["ref"] or usual))) for x in stats]
        events, stats = _detect_events(times, colors, fast, wide, grid, profile, his)
    return events, stats


def _detect_events(times, colors, cfg: VideoConfig, wide=None, grid=None, profile=None, lane_hi=None):
    # lane_hi: every lane's own start threshold instead of hi_threshold; the glow is still judged on frames above hi_threshold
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
    off_beat = lambda x: abs(((x - grid["phase"] + grid["period"] / 2) % grid["period"]) - grid["period"] / 2) >= 0.03
    lanes, raw, stats = [], [], []
    for lane in range(s.shape[1]):
        sig = s[:, lane]
        quiet = sig[sig < cfg.hi_threshold]              # noise from frames without notes
        sigma = 1.4826 * float(np.median(np.abs(quiet - np.median(quiet)))) if len(quiet) else 0.0
        hi = max(lane_hi[lane] if lane_hi else cfg.hi_threshold, cfg.noise_sigmas * sigma)
        lo = max(cfg.lo_threshold, 0.4 * cfg.noise_sigmas * sigma)
        ps = detect_pulses(t, sig, hi, lo, cfg.min_pulse_s, cfg.fall_fraction, cfg.line_peak_max)
        ref = float(np.median([p[4] for p in ps])) if len(ps) >= 5 else 0.0
        weak = [p for p in ps if p[4] < cfg.min_peak_fraction * ref]
        ps = [p for p in ps if p[4] >= cfg.min_peak_fraction * ref]
        stats.append(dict(lane=lane, pulses=len(ps), weak_rejected=len(weak), noise_sigma=round(sigma, 2),
                          hi=round(hi, 1), lo=round(lo, 1), peak=round(float(sig.max()), 1), ref=round(ref, 1)))
        lanes.append((ps, hi, [p[4] for p in ps if grid and off_beat(p[0])]))
    # peak of a typical note, from pulses off the beat only: in a lane with few notes the beat lines are the majority
    all_off = [x for _, _, off in lanes for x in off]
    for lane, (ps, hi, off) in enumerate(lanes):
        off = off if len(off) >= 5 else all_off
        typical = float(np.median(off)) if len(off) >= 5 else 0.0
        for rise, fall, k0, k1, peak in ps:
            on_grid = False
            # a pulse as strong as a typical note is a note, also on the beat with its neighbours lit (three were lost on
            # Bling-Bang-Bang-Born at 0.97-1.07 of the typical peak; false ones on 4 Raws reach 0.74)
            if grid and fall - rise < 0.12 and not (typical and peak >= 0.85 * typical):
                on_grid = not off_beat(rise)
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
    # for the highway speed: when most pulses are shorter than head_min_s, the heads are (track speed 3 and more)
    short = [x for x in durs if x < cfg.head_min_s]
    speed_head = float(np.median(short + heads)) if len(short) > len(heads) else head
    raw = _split_lifts(raw, t, s, colors, cfg, None if profile is None else _widths(profile, cfg))
    events = []
    last_white = {}
    for item in raw:
        rise, fall, lane, k0, k1, hi, peak, parts = item[:8]
        if len(item) > 8:                                # lift: same glow as the note in front of it
            onset = rise + head / 2 + cfg.offset_s       # timed like a note head, the same as every note
            events.append(Event(onset, fall + cfg.offset_s, lane, last_white.get(lane, 0.0), 0.0, peak, True))
            continue
        # glow test on the head only, on the wide strip: the LEAST white frame above threshold.
        # A glowing note is white all over; coloured notes have pale highlights but a saturated body.
        ks = [k for r0, _, a, b in parts for k in range(a, b)
              if t[k] <= r0 + head and s[k, lane] >= max(hi, cfg.hi_threshold)]
        if not ks:                                       # a weak note of a fast highway: its strongest frame (the first
            ks = [k0 + int(np.argmax(s[k0:k1, lane]))] if lane_hi else [k0]          # one may be the note's dark edge)
        ratios = []
        for k in ks:
            c = np.clip(dw[k, lane], 0, None)
            ratios.append(float(c.min() / c.max()) if c.max() > 0 else 0.0)
        onset = rise + head / 2 + cfg.offset_s
        length = fall + cfg.offset_s - onset
        events.append(Event(onset, fall + cfg.offset_s, lane, min(ratios),
                            length if length >= cfg.sustain_min_s else 0.0, peak))
        last_white[lane] = min(ratios)
    events.sort(key=lambda e: e.time)
    for st in stats:
        st["head_s"], st["speed_head_s"] = round(head, 4), round(speed_head, 4)
    return events, stats


def _saturation(c) -> float:
    return float((c.max() - c.min()) / c.max()) if c.max() > 0 else 0.0


def _split_gap_lifts(raw, s, colors, cfg: VideoConfig):
    """A lift a little behind its note (a dark gap between them) is a separate pulse, but closer than
    merge_onset_s, so it got merged into the note. Such a triangle is pale and TINTED by the lane colour (pink over
    red, sat. 0.2-0.5), not grey, so the grey test below misses it. Split a merged part off as a lift when it is
    short, bright, as strong as a note and clearly paler (median saturation < lift_gap_pale) than the coloured
    note before it (median >= lift_gap_colour). Glowing (white) notes split by a glint, the pale rim of a blue note
    and the hold beam (long) stay merged. Seen on Misery Business (red 1:21.7, blue 1:49.5)."""
    if cfg.lift_grey <= 0:
        return raw

    def lit(ps, lane):                                   # frames of these parts above the low threshold
        return [k for _, _, a, b in ps for k in range(a, b) if s[k, lane] >= cfg.lo_threshold]

    def median_sat(ks, lane):
        return float(np.median([_saturation(colors[k, lane]) for k in ks])) if ks else 0.0

    def item(ps, lane, hi, *tag):                        # a raw pulse tuple made of these parts
        strength = float(max(s[k, lane] for _, _, a, b in ps for k in range(a, b)))
        return (ps[0][0], max(q[1] for q in ps), lane, ps[0][2], max(q[3] for q in ps), hi, strength, ps) + tag

    out = []
    for it in raw:
        lane, hi, parts = it[2], it[5], it[7]
        cut = None
        for j in range(1, len(parts)):
            r0, f0, _, _ = parts[j]
            if f0 - r0 > cfg.lift_gap_max_s:             # long: a hold beam, not a triangle
                continue
            ks = lit([parts[j]], lane)
            if (ks and median_sat(lit(parts[:j], lane), lane) >= cfg.lift_gap_colour
                    and median_sat(ks, lane) < cfg.lift_gap_pale
                    and max(float(colors[k, lane].max()) for k in ks) >= cfg.lift_bright
                    and max(s[k, lane] for k in ks) >= hi):
                cut = j
                break
        if cut is None:
            out.append(it)
        else:
            out += [item(parts[:cut], lane, hi), item(parts[cut:], lane, hi, "lift")]
    return out


def _widths(profile: np.ndarray, cfg: VideoConfig):
    """(frames, lanes, 10, 3) lane profile -> change of (centre, sides, the weaker shoulder), each (frames, lanes)."""
    x = np.empty(profile.shape[:3])
    for k in range(profile.shape[2]):
        d = np.abs(profile[:, :, k] - estimate_background(profile[:, :, k]))
        x[:, :, k] = (1 - cfg.signal_mix) * d.mean(axis=2) + cfg.signal_mix * d.max(axis=2)
    # the left side takes two columns: the bottom edge of a note reaches only -40..-32 px there
    return x[:, :, 4:6].mean(axis=2), np.maximum(x[:, :, :2].max(axis=2), x[:, :, 9]), np.minimum(x[:, :, 3], x[:, :, 6])


def _narrow_tail(t, rise, fall, lane, widths, cfg: VideoConfig):
    """A triangle glued to its note, found by its shape -> (first, last) frame of it or None. It works for every
    colour and behind glowing (white) notes too: the note is as wide as the lane, then only the middle is lit."""
    if fall - rise > cfg.lift_gap_max_s + 0.08:          # longer than a note head + a triangle: a hold (its beam is
        return None                                      # narrow too, and a glowing one can fade within 0.1 s)
    centre, side, shoulder = (w[:, lane] for w in widths)
    a, b = int(np.searchsorted(t, rise - 0.005)), int(np.searchsorted(t, fall + 0.02))
    body, k = False, a
    while k < b:
        if centre[k] < 50:
            k += 1
            continue
        if side[k] >= cfg.lift_side * centre[k]:
            body, k = True, k + 1
            continue
        j = k
        while j + 1 < b and centre[j + 1] >= 50 and side[j + 1] < cfg.lift_side * centre[j + 1]:
            j += 1
        flat = [q for q in range(k, j + 1) if centre[q] >= 80 and shoulder[q] >= 0.7 * centre[q]]
        if (body and flat and cfg.lift_side_s <= t[j] - t[k] <= cfg.lift_gap_max_s      # longer: a hold beam
                and t[flat[-1]] - t[flat[0]] >= cfg.lift_base_s):
            return k, j
        k = j + 1
    return None


def _split_lifts(raw, t, s, colors, cfg: VideoConfig, widths=None):
    """A lift note (grey triangle, played by releasing the key) right behind a coloured note in the same lane
    crosses the scan line as ONE pulse: coloured body, then GREY (all channels nearly equal). The game counts it
    as a separate note, so a pulse whose raw colour turns from saturated to grey (and stays grey) is split there.
    A brighter tint of the note colour (highlight, hold beam) is not grey; the opposite order (pale rim, then the
    coloured body of a blue note) is one note. The lift inherits the glow of the note in front of it."""
    if cfg.lift_grey <= 0:
        return raw
    out = []
    for item in _split_gap_lifts(raw, s, colors, cfg):
        if len(item) > 8:                                # already a lift
            out.append(item)
            continue
        rise, fall, lane, k0, k1, hi, peak, parts = item
        ks = [k for _, _, a, b in parts for k in range(a, b) if s[k, lane] >= cfg.lo_threshold]
        sat = [_saturation(colors[k, lane]) for k in ks]
        bright = [float(colors[k, lane].max()) for k in ks]
        cut = None
        for i in range(cfg.lift_frames, len(ks) - cfg.lift_frames + 1):
            before, after = min(sat[i - cfg.lift_frames:i]), max(sat[i:i + cfg.lift_frames])
            lit = bright[i:i + cfg.lift_frames]
            grey = before > cfg.lift_colour and after < cfg.lift_grey and min(lit) >= cfg.lift_bright
            # over the blue lane the grey triangle looks tinted (sat. 0.18-0.33): then the note must be clearly
            # coloured and the pale tail short (a hold beam is tinted too, but long); the first pale frame may be a
            # darker blend of both, so one bright frame is enough
            tinted = (before > cfg.lift_gap_colour and after < cfg.lift_tint and max(lit) >= cfg.lift_bright
                      and t[ks[-1]] - t[ks[i]] <= cfg.lift_gap_max_s)
            # not one frame captured twice (a live capture is faster than the game draws)
            if (grey or tinted) and t[ks[-1]] - t[ks[i]] >= 0.012 and max(s[k, lane] for k in ks[i:]) >= hi:   # as strong as a real note
                cut = i
                break
        if cut is not None:
            kc = ks[cut]
        else:
            tail = _narrow_tail(t, rise, fall, lane, widths, cfg) if widths is not None else None
            if tail is None or tail[0] <= k0:
                out.append(item)
                continue
            kc, k1, fall = tail[0], max(k1, tail[1] + 1), max(fall, float(t[tail[1]]))
        tc = t[kc - 1] if kc > 0 and t[kc] - t[kc - 1] < 0.05 else t[kc]   # edge between the two frames
        tc = 0.5 * (tc + t[kc])
        first = [(r0, min(f, tc), a, min(b, kc)) for r0, f, a, b in parts if a < kc]
        out.append((rise, tc, lane, k0, kc, hi, peak, first))
        out.append((tc, fall, lane, kc, k1, hi, float(s[kc:k1, lane].max()), [(tc, fall, kc, k1)],))
        out[-1] = out[-1] + ("lift",)
    return out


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


def tempo_drift(lines: Sequence[float], grid: dict, win_s: float = 20.0, step_s: float = 10.0, min_lines: int = 8,
                min_strength: float = 0.5, max_dev: float = 0.02, max_off: float = 0.25, min_on: float = 0.3):
    """Does the tempo stay constant? Every `win_s` window (step `step_s`) with enough beat lines gets its own grid
    fit (period within +-10 % of the global one). A window counts only when its own fit is clear (strength >=
    `min_strength`); it deviates when its tempo differs by more than `max_dev`, or when its lines sit more than
    `max_off` of a beat off the global grid (only judged while they still line up with it, strength >= `min_on`).
    Constant songs: within 1 % and 0.1 beat; Basket Case speeds up from ~170 to ~176-179 BPM.
    -> [(t0, t1, local_bpm, offset_beats)] of the deviating windows."""
    x = np.sort(np.asarray(lines, dtype=np.float64))
    if not grid or len(x) < min_lines:
        return []
    p, ph = grid["period"], grid["phase"]
    out = []
    for a in np.arange(x[0], max(x[0] + 1e-9, x[-1] - win_s / 2), step_s):
        w = x[(x >= a) & (x < a + win_s)]
        if len(w) < min_lines:
            continue
        local = fit_beat_grid(w, 0.9 * p, 1.1 * p)
        if not local or local["strength"] < min_strength:
            continue
        z = np.exp(2j * np.pi * (w - ph) / p).mean()
        off = float(np.angle(z) / (2 * np.pi))
        if abs(local["period"] / p - 1) > max_dev or (abs(z) >= min_on and abs(off) > max_off):
            out.append((float(w[0]), float(w[-1]), float(local["bpm"]), off))
    return out


def number_beat_lines(lines: Sequence[float], grid: dict, win_s: float = 20.0, tol: float = 0.15,
                      block_gap_s: float = 4.0):
    """Give every beat line its beat number when the tempo changes. Lines closer than `block_gap_s` form a block;
    within a block each line is counted from its neighbour with the local period (grid fit of the `win_s` around
    it), lines more than `tol` of a beat off are dropped (spurious). A block starts at the line that sits best on its
    local grid; the beats across a gap (break) are rounded with the mean local period. -> (times, beat numbers)."""
    x = np.sort(np.asarray(lines, dtype=np.float64))
    p0 = grid["period"]

    def local(t):
        w = x[(x >= t - win_s / 2) & (x < t + win_s / 2)]
        g = fit_beat_grid(w, 0.9 * p0, 1.1 * p0) if len(w) >= 8 else None
        return g if g and g["strength"] >= 0.5 else dict(period=p0, phase=grid["phase"])

    blocks = np.split(x, np.where(np.diff(x) > block_gap_s)[0] + 1)
    ts, ks = [], []
    for blk in blocks:
        if len(blk) < 4:
            continue
        g = local(float(np.median(blk)))
        res = np.abs((blk - g["phase"]) / g["period"] - np.round((blk - g["phase"]) / g["period"]))
        s = int(np.argmin(res))
        bt, bk = [blk[s]], [0.0]
        for step in (1, -1):                           # walk forward, then backward from the start line
            last_t, last_k = blk[s], 0.0
            for i in range(s + step, len(blk) if step > 0 else -1, step):
                d = (blk[i] - last_t) / local(blk[i])["period"]
                n = round(d)
                if n != 0 and abs(d - n) < tol:
                    last_t, last_k = blk[i], last_k + n
                    bt.append(blk[i])
                    bk.append(last_k)
        o = np.argsort(bt)
        bt, bk = np.array(bt)[o], np.array(bk)[o]
        bk -= bk[0]
        if ts:                                         # beats across the gap from the mean local period
            p = 0.5 * (local(ts[-1][-1])["period"] + local(bt[0])["period"])
            bk += ks[-1][-1] + round((bt[0] - ts[-1][-1]) / p)
        ts.append(bt)
        ks.append(bk)
    if not ts:
        return np.array([]), np.array([])
    return np.concatenate(ts), np.concatenate(ks)


def fit_tempo_map(lines: Sequence[float], grid: dict, knot_s: float = 10.0, merge: float = 0.01):
    """Tempo map for a song whose tempo changes: numbered beat lines (`number_beat_lines`) fitted by a continuous
    piecewise-linear beats(t) with a knot every `knot_s`; neighbouring pieces whose tempo differs by less than
    `merge` are joined and the fit repeated. -> [(video time s, bpm)] or None (too few lines)."""
    t, k = number_beat_lines(lines, grid)
    if len(t) < 8:
        return None
    knots = list(np.arange(t[0] + knot_s, t[-1] - knot_s / 2, knot_s))
    while True:
        a = np.column_stack([np.ones_like(t), t - t[0]] + [np.maximum(0.0, t - c) for c in knots])
        coef = np.linalg.lstsq(a, k, rcond=None)[0]
        slopes = np.cumsum(coef[1:])                   # beats per second of each piece
        bpm = 60.0 * slopes
        diff = np.abs(np.diff(bpm)) / bpm[:-1]
        if not len(knots) or diff.min() >= merge:
            break
        knots.pop(int(np.argmin(diff)))
    return [(float(t[0]), float(bpm[0]))] + [(float(c), float(b)) for c, b in zip(knots, bpm[1:])]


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

    # group simultaneous onsets (chords) into one note; two notes in the SAME lane are never a chord (a lift right
    # behind its note would otherwise vanish into it)
    groups, cur = [], [events[0]]
    for e in events[1:]:
        if e.time - cur[0].time <= cfg.chord_tol_s and all(c.lane != e.lane for c in cur):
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
    od = [w >= cfg.od_whiteness or any(e.glow for e in g) for w, g in zip(whites, groups)]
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
        # lone glowing "notes" are false detections; a chord counts by its notes: on Lead one glowing chord can be a whole
        # phrase (Waka Waka 2026-12-19: the bar jumped +25 % after a lone glowing 2-note chord, four such phrases)
        # A lone pale chord right behind a chord in the same lanes is its lifts, not a phrase (Imperial March: four such)
        lifts = last == start and start > 0 and times_s[start] - times_s[start - 1] <= 0.15 \
            and set(notes[start].lanes) & set(notes[start - 1].lanes)
        if lifts or sum(len(g) for g in groups[start:last + 1]) < cfg.min_phrase_notes:
            start = last = None
            return
        nxt = notes[i_end].beat if i_end < len(notes) else notes[last].beat + 1.0
        phrases.append((notes[start].beat, notes[last].beat + min(0.25, 0.5 * max(nxt - notes[last].beat, 0.0))))
        info.append(dict(start_s=times_s[start], end_s=times_s[last], notes=last - start + 1,
                         events=[e for g in groups[start:last + 1] for e in g]))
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
