"""Read a video with OpenCV and sample the scan line of every frame."""
from __future__ import annotations

from typing import List, Optional, Tuple

import numpy as np

from .signals import VideoConfig, sample_frame_both, frame_state


def read_colors(path: str, cfg: VideoConfig, start_s: float = 0.0, end_s: Optional[float] = None,
                progress: bool = True) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """-> (times, narrow lane colours, wide lane colours, per-frame (rings, pause, Overdrive bar fill) state)."""
    import cv2
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise IOError(f"Cannot open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 60.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if start_s > 0:
        cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000.0)
    first = int(round(cap.get(cv2.CAP_PROP_POS_FRAMES))) if start_s > 0 else 0
    stamps: List[float] = []
    cols: List[np.ndarray] = []
    wides: List[np.ndarray] = []
    states: List[Tuple[int, int, float]] = []
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        stamps.append(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0)
        n, w = sample_frame_both(frame, cfg)
        cols.append(n)
        wides.append(w)
        states.append(frame_state(frame, cfg))
        i += 1
        if end_s is not None and (first + i) / fps >= end_s:
            break
        if progress and total and i % 600 == 0:
            print(f"  {i}/{total} frames", flush=True)
    cap.release()
    if not cols:
        raise IOError("No frames could be read")
    idx_times = (first + np.arange(len(cols))) / fps
    t = np.asarray(stamps)
    if cfg.timestamps == "index" or not np.all(np.diff(t) > 0):
        t = idx_times        # missing or broken timestamps -> assume constant frame rate
    return t, np.asarray(cols), np.asarray(wides), np.asarray(states, dtype=np.float64).reshape(-1, 3)


def save_frame(path: str, out_png: str, at_s: float, cfg: Optional[VideoConfig] = None,
               grid: int = 100) -> Tuple[int, int]:
    """Save one frame with a labelled pixel grid and (optionally) the configured lanes/scan line."""
    import cv2
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise IOError(f"Cannot open video: {path}")
    cap.set(cv2.CAP_PROP_POS_MSEC, at_s * 1000.0)
    ok, img = cap.read()
    cap.release()
    if not ok:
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
