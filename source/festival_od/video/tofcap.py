"""Screen recording -> .fcap with the strips the overlay would capture live (checks the live pipeline without the
game: the chart from the .fcap must match the chart from the video).

    python3 -m festival_od.video.tofcap ../recordings/SONG.mp4 [OUT.fcap] [--config video_config.json] [--lanes]
"""
from __future__ import annotations

import argparse
import os

import numpy as np

from ..runtime import resource_dir, setup_output
from .ring import geometry, mult_region, ring_points, sample
from .signals import VideoConfig, frame_state
from .source import FcapWriter, VideoSource, crop_region

LANES = {"id": 9, "name": "lanes", "y0": 0, "y1": 1, "x0": 0, "x1": 172 * 5 * 2, "step": 1}     # --lanes: app/Highway.cs Saved


def lane_columns(frame, cfg: VideoConfig):
    """The lanes' columns as a take keeps them (Highway.Saved): rows 450, 452, ... x 5 lanes x (the mean of 3 px of the column the
    overlay follows the notes in, the mean of 3 px at the lane's centre)."""
    v = cfg.highway_view
    out = np.empty((1, LANES["x1"], 3), np.uint8)
    for i, y in enumerate(range(450, 794, 2)):
        for k, (far, near) in enumerate(zip(v["lanes_scan"], v["lanes_ring"])):
            c = far + (near - far) * (y - cfg.scan_y) / (cfg.ring_y - cfg.scan_y)
            x = int(c - 0.052 * (y - v["horizon"])) - 1
            at = (i * 5 + k) * 2
            out[0, at] = (frame[y, x:x + 3].astype(np.int32).sum(0) + 1) // 3
            out[0, at + 1] = (frame[y, int(c) - 1:int(c) + 2].astype(np.int32).sum(0) + 1) // 3
    return out


AFTER_SONG_S = 3.0     # "after_song" regions: the highway was seen and has been gone this long (as app/ScreenCap.cs)


def convert(video: str, out: str, cfg: VideoConfig, progress: bool = True, lanes: bool = False) -> int:
    regions = cfg.capture_regions
    if not regions:
        raise ValueError("video_config.json has no capture_regions")
    src = VideoSource(video)
    mult = mult_region(cfg)                    # the multiplier ring: packed samples, not a strip (ring.py)
    pts = ring_points(geometry(cfg)) if mult else None
    head = [mult if mult and r["id"] == mult["id"] else {k: r[k] for k in ("id", "name", "y0", "y1", "x0", "x1", "step")}
            for r in regions]
    last = {r["id"]: -1e9 for r in regions}
    count = {r["id"]: 0 for r in regions}
    gone_since, seen, n = None, False, 0
    with FcapWriter(out, head + [LANES] * lanes) as w:
        prev = -1e9
        for t, frame in src.frames():
            if t <= prev:                       # OpenCV gives the last frame time 0: keep the clock increasing
                t = prev + 1.0 / src.fps
            prev = t
            highway = frame_state(frame, cfg)[0] >= cfg.min_rings if cfg.ring_x else True
            seen = seen or highway
            gone_since = None if highway else (t if gone_since is None else gone_since)
            for r in regions:
                when = r.get("when", "always")
                if when == "highway" and not highway:
                    continue
                if when == "after_song" and not (seen and gone_since is not None and t - gone_since >= AFTER_SONG_S):
                    continue
                if r.get("max_records") and count[r["id"]] >= r["max_records"]:
                    continue
                fps = r.get("fps", 0)
                if fps and t - last[r["id"]] < 1.0 / fps - 1e-6:
                    continue
                w.write(r["id"], t, sample(frame, pts) if mult and r["id"] == mult["id"] else crop_region(frame, r))
                last[r["id"]] = t
                count[r["id"]] += 1
            if lanes:
                w.write(LANES["id"], t, lane_columns(frame, cfg))
            n += 1
            if progress and n % 1800 == 0:
                print(f"  {n}/{src.frame_count} frames", flush=True)
    src.close()
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--config", default=os.path.join(resource_dir(), "video", "video_config.json"))
    ap.add_argument("--lanes", action="store_true", help="also what the marks on the highway read (a test of the overlay)")
    a = ap.parse_args(argv)
    out = a.out or os.path.splitext(a.video)[0] + ".fcap"
    n = convert(a.video, out, VideoConfig.load(a.config), lanes=a.lanes)
    print(f"{n} frames -> {out} ({os.path.getsize(out) / 1e6:.1f} MB)")


if __name__ == "__main__":
    setup_output()
    main()
