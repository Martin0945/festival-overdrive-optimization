"""The multiplier ring at the bottom centre of the HUD (1920x1080): misses from the screen (v0.10).

    python3 -m festival_od.video.ring ../recordings/SONG.mp4|.fcap [--hits]

What the game draws (measured on five recordings, 2026-12-18):
- a cyan arc on an ellipse (centre 967.5/949.5, half axes 50 x 40.5 px at the middle of the 7 px band) fills clockwise
  from the top (it starts ~5 degrees left of it), one tenth per hit note; with the tenth note it empties and
- one more of the segments under the ring lights (left to right): 5 segments up to 6x (Tap Vocals, Bass), 3 up to 4x
  (Lead; Drums assumed). At the top level all segments and the whole arc stay lit.
- a miss empties both in ONE frame, 0.485-0.51 s after the missed note crossed the scan row (y 640): ~0.1 s after a hit
  of it would have started to fill the arc (0.38-0.40 s); the "Nx" text goes and a big "1x" zooms in for ~0.3 s.
- the disc inside glows orange/yellow with a crown while the run has no miss (full combo), purple after the first one.
- the whole HUD fades out ~0.1-0.3 s before the highway's rings go at a break or the song end (and back in after it):
  a fade reads like a miss, so a miss counts only when the highway stays on for `confirm_s` after it.
A miss at 1x with an empty arc changes nothing on the screen: it is not seen. Not checked: Overdrive (no recording
with it), other resolutions, the HUD of Drums / Bass.

The samples: `ring_points` (arc at three radii, the segment band, the inner glow) = the capture region "mult" (one
row of packed pixels, ~0.8 KB per frame; its "ring" part in video_config.json holds the geometry and limits).
"""
from __future__ import annotations

import argparse
import math
import os
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

import numpy as np

DEFAULT = {
    "centre": [967.5, 949.5],
    "arc": [50.0, 40.5], "arc_radii": [-2, 0, 2], "arc_start": -5.0, "arc_points": 72,
    "segments": [68.0, 52.5, 235.0, 125.0], "seg_points": 44,     # half axes, angle of the left end and of the right end
    "glow": [42.0, 34.0, 140.0, 220.0], "glow_points": 9,
    "lit": 40,             # min(G, B) - R (cyan), min(G, R) - B (gold) or min(B, G, R) - WHITE above this = a lit pixel
    "gap": 2,              # unlit samples tolerated inside the lit run (the arc's antialiased start, sparks)
    "confirm_s": 0.4,      # a miss counts when the highway stays on this long after it (a fading HUD reads as a miss)
    "settle_s": 0.6,       # ... and the highway has been on this long before it (the HUD fades in)
    "off_s": 0.1,          # the highway off this long = gone (hit flashes hide a ring for a frame or two)
    "pause_s": 0.8,        # a miss then the highway gone: missed if the pause menu shows within this (it is read at 2 fps)
    "after_s": 0.3,        # after a miss the ring is not read this long (the big "1x" zooms in over it)
    "resync_frames": 30,   # a lower reading this many frames in a row is taken (a miss that was not seen as one)
    "max_segments": 0,     # 5 or 3; 0 = from what the song shows (3 when a lit share near 1/3 or 2/3 is seen)
}


def mult_entry(cfg) -> Optional[dict]:
    """The capture region "mult" of video_config.json (a VideoConfig or its capture_regions list), or None."""
    regions = cfg if isinstance(cfg, list) else getattr(cfg, "capture_regions", None) or []
    return next((r for r in regions if r.get("name") == "mult"), None)


def geometry(cfg=None) -> dict:
    """The ring's geometry and limits: the "ring" part of the capture region "mult" (cfg = a VideoConfig, the dict
    itself or None) over the defaults."""
    g = dict(DEFAULT)
    if isinstance(cfg, dict):
        g.update(cfg)
    elif cfg is not None:
        g.update((mult_entry(cfg) or {}).get("ring") or {})
    return g


def _ellipse(cx, cy, ax, ay, th0, th1, n) -> List[Tuple[int, int]]:
    out = []
    for k in range(n):
        th = math.radians(th0 + (k + 0.5) * (th1 - th0) / n)
        out.append((int(math.floor(cx + ax * math.sin(th) + 0.5)), int(math.floor(cy - ay * math.cos(th) + 0.5))))
    return out


def ring_points(g: Optional[dict] = None) -> List[Tuple[int, int]]:
    """Screen pixels (x, y) read per frame, in this order: the arc (per angle clockwise from its start, the radii
    `arc_radii` in turn), the segment band from left to right, the inner glow. app/Ring.cs makes the same list."""
    g = g or DEFAULT
    cx, cy = g["centre"]
    pts = []
    n = g["arc_points"]
    for k in range(n):
        for d in g["arc_radii"]:
            pts += _ellipse(cx, cy, g["arc"][0] + d, g["arc"][1] + d, g["arc_start"] + k * 360.0 / n,
                            g["arc_start"] + (k + 1) * 360.0 / n, 1)
    a, b, left, right = g["segments"]
    pts += _ellipse(cx, cy, a, b, left, right, g["seg_points"])
    a, b, th0, th1 = g["glow"]
    pts += _ellipse(cx, cy, a, b, th0, th1, g["glow_points"])
    return pts


def sample(frame: np.ndarray, pts: Sequence[Tuple[int, int]]) -> np.ndarray:
    """The BGR pixels of `pts` -> (1, N, 3) uint8: the packed record of the capture region "mult"."""
    p = np.asarray(pts)
    return frame[p[:, 1], p[:, 0]][None].astype(np.uint8)


def _run(lit: np.ndarray, gap: int) -> int:
    """Lit samples from the start, up to the last one before more than `gap` unlit ones."""
    n, miss = 0, 0
    for i, v in enumerate(lit):
        if v:
            n, miss = i + 1, 0
        else:
            miss += 1
            if miss > gap:
                break
    return n


WHITE = 110              # a white sample (every channel over WHITE + lit) is lit too


@dataclass
class RingRead:
    fill: float        # arc 0..1
    seg: float         # share of the segment band lit from the left, 0..1
    fc: int            # inner glow: 1 orange (no miss yet), 0 purple, -1 unclear (fading, other colours)


def read(px: np.ndarray, g: Optional[dict] = None) -> RingRead:
    """One frame's samples ((N, 3) or (1, N, 3) BGR, ring_points order) -> fill, segments, full-combo glow."""
    g = g or DEFAULT
    px = np.asarray(px, dtype=np.int32).reshape(-1, 3)
    na, nr, ns, ng = g["arc_points"], len(g["arc_radii"]), g["seg_points"], g["glow_points"]
    # lit = cyan (normal), gold (Overdrive: the arc and the segments turn gold) or white (the flash when an Overdrive ends)
    score = np.maximum.reduce([np.minimum(px[:, 0], px[:, 1]) - px[:, 2], np.minimum(px[:, 1], px[:, 2]) - px[:, 0],
                               px.min(axis=1) - WHITE])
    arc = score[:na * nr].reshape(na, nr).mean(axis=1) > g["lit"]
    seg = score[na * nr:na * nr + ns] > g["lit"]
    glow = px[na * nr + ns:na * nr + ns + ng].mean(axis=0)
    fc = 1 if glow[2] > glow[0] + 40 and glow[2] > 120 else 0 if glow[0] > glow[2] + 30 and glow[0] > 120 else -1
    return RingRead(_run(arc, g["gap"]) / na, _run(seg, g["gap"]) / ns, fc)


@dataclass
class RingEvent:
    kind: str          # "miss", "level" (one up), "hit" (the arc one step further; only with hits=True)
    t: float           # frame time the ring changed (s)
    level: int         # multiplier before (miss) / after (level, hit)
    steps: int = 0     # tenths of the arc before (miss) / after
    fc: int = -1       # the glow before (miss): 1 = it was the run's first miss
    n: int = 1         # hit: steps at once (chords)

    def __str__(self):
        if self.kind == "miss":
            return f"[{self.t:7.2f}] Ring: miss at {self.level}x (fill {self.steps / 10:.1f})" + \
                (" - the first one" if self.fc == 1 else "")
        return f"[{self.t:7.2f}] Ring: {self.kind} {self.level}x {self.steps}/10" + (f" (+{self.n})" if self.n > 1 else "")


@dataclass
class MultRing:
    """Reads the ring frame by frame (the same as app/Ring.cs): feed(t, samples, highway) -> new events.
    progress = (level - 1) * 10 + steps; a miss = progress falls to 0 or 1 from more (two frames in a row), while the
    highway is on and stays on (`confirm_s`)."""
    g: dict = field(default_factory=lambda: dict(DEFAULT))
    hits: bool = False
    level: int = 1
    steps: int = 0
    fc: int = -1
    segments: int = 0
    on_since: Optional[float] = None
    off_since: Optional[float] = None
    _prog: int = 0
    _last: int = -1
    _run: int = 0
    _cand: Optional[RingEvent] = None
    _cand_prog: int = 0
    _cand_frames: int = 0
    _zeros: int = 0
    _freeze: float = -1e9
    _thirds: int = 0

    def __post_init__(self):
        self.segments = self.g.get("max_segments") or 0

    @property
    def max_segments(self) -> int:
        return self.segments or 5

    def progress(self, r: RingRead) -> Tuple[int, int, int]:
        """-> (progress, level, steps) of one reading. Until the number of segments is known, a share that fits
        thirds (and not fifths) is read as thirds; seen in 10 frames, the song has 3 segments."""
        n = self.max_segments
        if not self.segments and 0.05 < r.seg < 0.95:
            d3 = abs(r.seg * 3 - round(r.seg * 3)) / 3
            d5 = abs(r.seg * 5 - round(r.seg * 5)) / 5
            if d3 < 0.04 and d5 > 0.06:
                n = 3
                self._thirds += 1
                if self._thirds >= 10:
                    self.segments = 3
        lit = min(n, int(round(r.seg * n)))
        steps = 0 if lit == n else max(0, min(9, int(round(r.fill * 10 - 0.25))))
        return lit * 10 + steps, lit + 1, steps

    def _set(self, p: int) -> None:
        self._prog, self.level, self.steps = p, p // 10 + 1, p % 10

    def feed(self, t: float, px: np.ndarray, highway: bool = True, paused: bool = False) -> List[RingEvent]:
        """One frame: its samples (ring_points order), the highway's rings visible, the pause menu open."""
        g, out = self.g, []
        if not highway:
            if self.off_since is None:
                self.off_since = t
            if paused and self._cand is not None and self._zeros >= 2:
                out.append(self._cand)               # missed, then paused (Esc): the pause menu is no fade
                self._cand = None
            if t - self.off_since >= g["off_s"]:
                self.on_since = None
            if self._cand is not None and t - self.off_since >= g["pause_s"]:
                self._set(self._cand_prog)           # the HUD faded out with the highway, no pause menu came: no miss
                self._cand, self._freeze = None, -1e9
            return out
        self.off_since = None
        if self.on_since is None:
            self.on_since = t
        r = read(px, g)
        p, level, _ = self.progress(r)
        self._run = self._run + 1 if p == self._last else 1
        self._last = p
        if self._cand is not None and self._zeros >= 2 and t - self._cand.t >= g["confirm_s"]:
            out.append(self._cand)
            self._cand = None
        if t < self._freeze:                         # after a miss the big "1x" zooms in over the ring
            return out
        if self._cand is not None and self._zeros < 2:
            self._cand_frames += 1
            if p <= 1:
                self._zeros += 1
            if self._zeros >= 2:                     # two empty frames of the first three: the streak is gone
                self._set(0)
                self._freeze = self._cand.t + g["after_s"]
            elif self._cand_frames >= 3:             # a level-up's animation, a flash
                self._cand = None
            return out
        if self._cand is None and t - self.on_since >= g["settle_s"] and p <= 1 \
                and (self._prog >= 1 if p == 0 else self._prog >= 3):
            self._cand = RingEvent("miss", t, self.level, self.steps, self.fc)
            self._cand_prog, self._cand_frames, self._zeros = self._prog, 1, 1
            return out
        if self._run >= 2 and p > self._prog:
            if self.hits:
                out.append(RingEvent("hit", t, level, p % 10, n=p - self._prog))
            for lv in range(self.level + 1, level + 1):
                out.append(RingEvent("level", t, lv, p % 10))
            self._set(p)
        elif self._run >= g["resync_frames"] and p < self._prog and self._cand is None:
            self._set(p)                             # read lower for long: a miss not seen as one
        if r.fc >= 0 and self._run >= 2:
            self.fc = r.fc
        return out


def mult_region(cfg) -> Optional[dict]:
    """The region "mult" as a .fcap header stores it (one row of packed samples), or None."""
    r = mult_entry(cfg)
    if r is None:
        return None
    n = len(ring_points(geometry(cfg)))
    if (r.get("y0", 0), r.get("y1", 1), r.get("x0", 0), r.get("x1", n)) != (0, 1, 0, n):
        raise ValueError(f"video_config.json: region 'mult' must be y0 0, y1 1, x0 0, x1 {n} (its samples)")
    return {"id": r["id"], "name": "mult", "y0": 0, "y1": 1, "x0": 0, "x1": n, "step": 1}


def ring_events(path: str, cfg=None, hits: bool = False, log=None) -> List[RingEvent]:
    """A recording or a live capture -> its ring events (the capture needs the region "mult")."""
    from .signals import VideoConfig, frame_state
    from .source import open_source
    from ..runtime import resource_dir
    if cfg is None:
        cfg = VideoConfig.load(os.path.join(resource_dir(), "video", "video_config.json"))
    g = geometry(cfg)
    pts = ring_points(g)
    ring = MultRing(dict(g), hits=hits)
    src = open_source(path)
    events: List[RingEvent] = []
    if src.kind == "fcap":
        rid = next((k for k, r in src.regions.items() if r["name"] == "mult"), None)
        if rid is None:
            raise ValueError(f"{path}: the capture has no multiplier ring (region 'mult')")
        times, data = src.times[rid], src.data[rid]
        k = 0
        for t, frame in src.frames():
            while k + 1 < len(times) and times[k + 1] <= t + 1e-9:
                k += 1
            if not len(times) or times[k] > t + 1e-9:
                continue
            st = frame_state(frame, cfg)
            events += ring.feed(t, data[k], st[0] >= cfg.min_rings, bool(st[1]))
    else:
        prev = -1e9
        for t, frame in src.frames():
            if t <= prev:
                t = prev + 1.0 / src.fps
            prev = t
            st = frame_state(frame, cfg)
            events += ring.feed(t, sample(frame, pts), st[0] >= cfg.min_rings, bool(st[1]))
    src.close()
    if log:
        log(f"Ring: {sum(e.kind == 'miss' for e in events)} misses, top level {ring.max_segments + 1}x")
    return events


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path")
    ap.add_argument("--hits", action="store_true", help="also every step of the arc")
    a = ap.parse_args(argv)
    for e in ring_events(a.path, hits=a.hits, log=print):
        print(e)


if __name__ == "__main__":
    from ..runtime import setup_output
    setup_output()
    main()
