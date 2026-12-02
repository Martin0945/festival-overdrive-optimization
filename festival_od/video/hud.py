"""Read artist, song title and instrument from the HUD of a recording (Windows built-in OCR via ocr.ps1).

The HUD (1920x1080) shows the artist and title in a box at the bottom left and the instrument ("TAP VOCALS SCORE",
"BASS SCORE", ...) under the stars. Every line is cropped separately and OCR'd on several frames; the most frequent
reading wins (a single isolated character such as the "4" of "4 Raws" is only read when the line is on its own).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from typing import Callable, Dict, List, Optional, Sequence

INSTRUMENTS = [("VOCAL", "Tap Vocals"), ("BASS", "Bass"), ("LEAD", "Lead"), ("DRUM", "Drums")]
# (y0, y1, x0, x1) at 1920x1080
LINES = {"artist": (700, 728, 20, 560), "title": (728, 762, 20, 560), "instrument": (995, 1035, 20, 260)}
OCR_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr.ps1")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def label(info: Dict[str, str]) -> str:
    """'Artist - Title (Instrument)', without the artist part when it was not read."""
    song = f"{info['artist']} - {info['title']}" if info.get("artist") else info["title"]
    return f"{song} ({info['instrument']})"


def instrument_of(text: str) -> Optional[str]:
    up = text.upper()
    for key, name in INSTRUMENTS:
        if key in up:
            return name
    return None


def _win_path(path: str) -> str:
    if shutil.which("wslpath"):
        return subprocess.run(["wslpath", "-w", path], capture_output=True, text=True, check=True).stdout.strip()
    return path


def run_ocr(images: Sequence[str]) -> Optional[List[List[str]]]:
    """-> text lines per image, or None when Windows OCR is not available (not on Windows / WSL)."""
    ps = shutil.which("powershell.exe") or shutil.which("powershell")
    if not ps or not images:
        return None
    try:
        out = subprocess.run([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", _win_path(OCR_SCRIPT)]
                             + [_win_path(p) for p in images], capture_output=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    blocks, cur = [], []
    for line in out.stdout.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if line == "---":
            blocks.append(cur)
            cur = []
        elif line:
            cur.append(line)
    return blocks if len(blocks) == len(images) else None


def read_song_info(video: str, times: Sequence[float], log: Callable[[str], None] = print) -> Optional[Dict[str, str]]:
    """OCR the HUD on frames at `times` (video seconds, during play). -> dict(artist, title, instrument) or None."""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(video)
    frames = []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
        ok, f = cap.read()
        if ok and f.shape[0] >= 1080 and f.shape[1] >= 1920:
            frames.append(f)
    cap.release()
    if not frames:
        return None
    try:
        tmp = tempfile.mkdtemp(prefix=".ocr_", dir=os.path.dirname(os.path.abspath(video)))   # visible to Windows
    except OSError as err:
        log(f"HUD text: cannot write the OCR crops next to the video ({err}); the folder is named after the video file")
        return None
    try:
        paths, keys = [], []
        for i, f in enumerate(frames):
            for key, (y0, y1, x0, x1) in LINES.items():
                if key == "instrument":        # purple text: colour crop on a black border
                    img = cv2.resize(f[y0:y1, x0:x1], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                    img = cv2.copyMakeBorder(img, 20, 20, 40, 40, cv2.BORDER_CONSTANT, value=(0, 0, 0))
                else:                          # white text over a moving background: keep only white, x3
                    g = cv2.resize(f[y0:y1, x0:x1], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC).astype(int)
                    lo, hi = g.min(axis=2), g.max(axis=2)
                    img = np.where((lo > 150) & (hi - lo < 60), 0, 255).astype(np.uint8)
                    img = cv2.copyMakeBorder(img, 20, 20, 40, 40, cv2.BORDER_CONSTANT, value=255)
                p = os.path.join(tmp, f"{i}_{key}.png")
                cv2.imwrite(p, img)
                paths.append(p)
                keys.append(key)
        res = run_ocr(paths)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if res is None:
        log("HUD text: Windows OCR is not available, the folder is named after the video file")
        return None
    votes = {k: Counter() for k in LINES}
    for key, lines in zip(keys, res):
        text = " ".join(lines).strip()
        if key == "instrument":
            text = instrument_of(text) or ""
        if text:
            votes[key][text] += 1
    info = {k: (v.most_common(1)[0][0] if v else "") for k, v in votes.items()}
    if not info["title"] or not info["instrument"]:
        log(f"HUD text not recognised (read: {info}); the folder is named after the video file")
        return None
    return info
