"""Read a video with OpenCV and sample the scan line of every frame."""
from __future__ import annotations

from typing import List, Optional, Tuple

import numpy as np

from .signals import VideoConfig, sample_frame_both, sample_profile, frame_state
from .source import open_source


def read_colors(path: str, cfg: VideoConfig, start_s: float = 0.0, end_s: Optional[float] = None,
                progress: bool = True, lanes: Optional[list] = None) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """-> (times, narrow lane colours, wide lane colours, per-frame (rings, pause, Overdrive bar fill) state, lane
    profiles).
    `path`: a screen recording or a live capture (.fcap). `lanes`: a list that gets the capture's lanes' columns
    (highway.lanes_of) if it keeps them, None if they were dropped after they added nothing."""
    src = open_source(path)
    if lanes is not None:
        from .highway import lanes_of
        got = lanes_of(src)
        if got is not None or getattr(src, "header", {}).get("highway_added") is not None:
            lanes.append(got)
    stamps: List[float] = []
    cols: List[np.ndarray] = []
    wides: List[np.ndarray] = []
    states: List[Tuple[int, int, float]] = []
    profs: List[np.ndarray] = []
    black: List[bool] = []
    for i, (t, frame) in enumerate(src.frames(start_s, end_s), 1):
        stamps.append(t)
        n, w = sample_frame_both(frame, cfg)
        cols.append(n)
        wides.append(w)
        states.append(frame_state(frame, cfg))
        profs.append(sample_profile(frame, cfg))
        black.append(float(np.max(n)) < 12)      # the highway drawn black for a frame (all lanes ~1/1/1)
        if progress and src.frame_count and i % 150 == 0:       # the application shows it as a percentage
            print(f"  {i}/{src.frame_count} frames", flush=True)
    src.close()
    if not cols:
        raise IOError("No frames could be read")
    drop_black_frames(black, cols, wides, states, profs)
    t = np.asarray(stamps)
    if src.kind == "video" and (cfg.timestamps == "index" or not np.all(np.diff(t) > 0)):
        t = (src.first_index + np.arange(len(cols))) / src.fps   # missing or broken timestamps -> constant rate
    return t, np.asarray(cols), np.asarray(wides), np.asarray(states, dtype=np.float64).reshape(-1, 3), np.asarray(profs)


def drop_black_frames(black, *series, max_run: int = 2):
    """The game can draw the highway black for a single frame (Die With A Smile at 0:18.87, the rest of the image is
    normal): all lanes change at once -> a false note.
    Runs of at most `max_run` black frames between normal frames take the previous frame's values; longer dark
    stretches (fades to the lobby, loading) stay as they are. Edits the lists in place; -> number of frames fixed."""
    fixed, i, n = 0, 0, len(black)
    while i < n:
        if not black[i]:
            i += 1
            continue
        j = i
        while j < n and black[j]:
            j += 1
        if i > 0 and j < n and j - i <= max_run:
            for k in range(i, j):
                for s in series:
                    s[k] = s[i - 1]
            fixed += j - i
        i = j
    return fixed


def save_frame(path: str, out_png: str, at_s: float, cfg: Optional[VideoConfig] = None,
               grid: int = 100) -> Tuple[int, int]:
    """Save one frame with a labelled pixel grid and (optionally) the configured lanes/scan line."""
    import cv2
    src = open_source(path)
    img = src.frame_at(at_s)
    src.close()
    if img is None:
        raise IOError("Cannot read a frame at that time")
    h, w = img.shape[:2]
    for x in range(0, w, grid):
        cv2.line(img, (x, 0), (x, h), (255, 255, 255), 1)
        cv2.putText(img, str(x), (x + 3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
    for y in range(0, h, grid):
        cv2.line(img, (0, y), (w, y), (255, 255, 255), 1)
        cv2.putText(img, str(y), (3, y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
    if cfg is not None:
        y0 = cfg.scan_y - cfg.scan_thickness // 2
        for x0, x1 in cfg.lanes:
            cv2.rectangle(img, (x0, y0), (x1, y0 + cfg.scan_thickness), (0, 0, 255), 2)
    cv2.imwrite(out_png, img)
    return w, h
