"""Screen recording -> .fcap with the strips the overlay would capture live (checks the live pipeline without the
game: the chart from the .fcap must match the chart from the video).

    python3 -m festival_od.video.tofcap ../recordings/SONG.mp4 [OUT.fcap] [--config video_config.json]
"""
from __future__ import annotations

import argparse
import os

from ..runtime import resource_dir, setup_output
from .signals import VideoConfig, frame_state
from .source import FcapWriter, VideoSource, crop_region

AFTER_SONG_S = 3.0     # "after_song" regions: the highway was seen and has been gone this long (as app/ScreenCap.cs)


def convert(video: str, out: str, cfg: VideoConfig, progress: bool = True) -> int:
    regions = cfg.capture_regions
    if not regions:
        raise ValueError("video_config.json has no capture_regions")
    src = VideoSource(video)
    last = {r["id"]: -1e9 for r in regions}
    count = {r["id"]: 0 for r in regions}
    gone_since, seen, n = None, False, 0
    with FcapWriter(out, [{k: r[k] for k in ("id", "name", "y0", "y1", "x0", "x1", "step")} for r in regions]) as w:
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
                w.write(r["id"], t, crop_region(frame, r))
                last[r["id"]] = t
                count[r["id"]] += 1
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
    a = ap.parse_args(argv)
    out = a.out or os.path.splitext(a.video)[0] + ".fcap"
    n = convert(a.video, out, VideoConfig.load(a.config))
    print(f"{n} frames -> {out} ({os.path.getsize(out) / 1e6:.1f} MB)")


if __name__ == "__main__":
    setup_output()
    main()
