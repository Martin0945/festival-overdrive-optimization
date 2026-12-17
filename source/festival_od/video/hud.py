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
import sys
import tempfile
from collections import Counter
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ..runtime import resource_dir

INSTRUMENTS = [("VOCAL", "Tap Vocals"), ("BASS", "Bass"), ("LEAD", "Lead"), ("DRUM", "Drums")]
# (y0, y1, x0, x1) at 1920x1080
LINES = {"artist": (700, 728, 20, 560), "title": (728, 762, 20, 560), "instrument": (995, 1035, 20, 260)}
OCR_SCRIPT = os.path.join(resource_dir(), "video", "ocr.ps1")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)          # Windows only: no console window for powershell.exe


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
    """The path as powershell.exe needs it: translated when running in WSL, unchanged on Windows."""
    if sys.platform != "win32" and shutil.which("wslpath"):
        return subprocess.run(["wslpath", "-w", path], capture_output=True, text=True, check=True).stdout.strip()
    return path


def run_ocr(images: Sequence[str]) -> Optional[List[List[str]]]:
    """-> text lines per image, or None when Windows OCR is not available (not on Windows / WSL)."""
    ps = shutil.which("powershell.exe") or os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                                                        r"System32\WindowsPowerShell\v1.0\powershell.exe")
    if not ps or not images:
        return None
    try:
        out = subprocess.run([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", _win_path(OCR_SCRIPT)]
                             + [_win_path(p) for p in images], stdin=subprocess.DEVNULL,
                             capture_output=True, timeout=120, creationflags=NO_WINDOW)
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


def ocr_images(video: str, images) -> Tuple[Optional[List[List[str]]], str]:
    """OCR images (numpy) via a temp folder: the system's on Windows, next to the video in WSL (visible to Windows).
    -> (lines per image, "") or (None, reason)."""
    import cv2
    folder = tempfile.gettempdir() if sys.platform == "win32" else os.path.dirname(os.path.abspath(video))
    tmp = None
    try:
        tmp = os.path.realpath(tempfile.mkdtemp(prefix=".ocr_", dir=folder))
        paths = []
        for i, img in enumerate(images):
            paths.append(os.path.join(tmp, f"{i}.png"))
            with open(paths[-1], "wb") as f:                # cv2.imwrite fails on Windows paths with accents
                f.write(cv2.imencode(".png", img)[1].tobytes())
        res = run_ocr(paths)
    except OSError as err:
        return None, f"cannot write the OCR crops to {folder} ({err})"
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return (res, "") if res is not None else (None, "Windows OCR is not available")


def text_mask(crop):
    """White HUD text over a moving background -> float mask (1 = text)."""
    import numpy as np
    g = crop.astype(int)
    lo, hi = g.min(axis=2), g.max(axis=2)
    return ((lo > 150) & (hi - lo < 60)).astype(np.float32)


def stitch(masks, fine=None, scale=1):
    """Masks of one text line on consecutive frames -> one mask of the whole line.

    A title too long for its box scrolls left and jumps back (marquee), so every frame shows a different part.
    Every frame is placed where it matches the line built so far best (any offset, so a jump back is fine), and
    the line is the per-pixel average. A static line just averages to itself. The offsets are found on `masks`;
    `fine` (the same frames at `scale` x, smoother edges for OCR) are averaged instead when given.
    None when no frame has text."""
    import numpy as np
    keep = [i for i, m in enumerate(masks) if m.any()]
    if not keep:
        return None
    masks = [masks[i] for i in keep]
    fine = [fine[i] for i in keep] if fine is not None else masks
    k = scale if fine is not masks else 1
    # A still line: the pixels that stay white (95 % of the frames) make up most of a usual frame. No placing then: white
    # bits of the stage behind it made it look scrolled (Fat Lip: "Sum 41 cnnucn")
    still = np.mean(masks, axis=0) >= 0.95
    if still.sum() >= 0.7 * np.median([m.sum() for m in masks]):
        cols = np.flatnonzero(still.any(axis=0))
        a, b = cols[0], cols[-1] + 1
        return np.mean([f[:, a * k:b * k] for f in fine], axis=0)
    # columns with text in at least 10 % of the frames (a stray white background pixel does not widen the window)
    cols = np.flatnonzero(np.mean([m.max(axis=0) for m in masks], axis=0) >= 0.1)
    if not len(cols):
        return None
    moving = max(np.abs(m - masks[0]).mean() for m in masks) > 0.01
    cut = 2 if moving else 0                                # columns at the box edge show clipped letters
    L, R = cols[0] + cut, cols[-1] + 1 - cut
    W = R - L
    if W < 8:
        return None
    acc, cnt, origin = np.zeros((masks[0].shape[0], W)), np.zeros(W), 0
    pos = {0: 0}                                            # frame -> column of its left edge in the line

    def place(v, o):
        nonlocal acc, cnt, origin
        if o < 0:
            acc, cnt, origin = np.pad(acc, ((0, 0), (-o, 0))), np.pad(cnt, (-o, 0)), origin - o
            o = 0
        if o + W > acc.shape[1]:
            e = o + W - acc.shape[1]
            acc, cnt = np.pad(acc, ((0, 0), (0, e))), np.pad(cnt, (0, e))
        acc[:, o:o + W] += v
        cnt[o:o + W] += 1
        return o

    def err(v, o):
        a, b = max(o, 0), min(o + W, acc.shape[1])
        c = cnt[a:b] > 0
        if c.sum() < min(40, W):
            return None
        return float(np.abs(acc[:, a:b][:, c] / cnt[a:b][c] - v[:, a - o:b - o][:, c]).mean())

    prev = place(masks[0][:, L:R], 0)
    todo = list(range(1, len(masks)))
    while todo:                       # a frame that overlaps too little yet (after a jump back) waits for a later pass
        left = []
        for i in todo:
            v, best = masks[i][:, L:R], None
            for rng in (range(prev - 30, prev + 31), range(-W + 1, acc.shape[1])):   # near the last place, else anywhere
                for o in rng:
                    e = err(v, o)
                    if e is not None and (best is None or e < best[0]):
                        best = (e, o)
                if best and best[0] < 0.03:
                    break
            if best is None or best[0] > 0.15:
                left.append(i)
            else:
                prev = place(v, best[1])                    # index in the (possibly left-padded) line
                pos[i] = prev - origin
        if len(left) == len(todo):
            break
        todo = left
    lo = min(pos.values())
    width = (max(pos.values()) - lo + W) * k
    out, n = np.zeros((fine[0].shape[0], width)), np.zeros(width)
    for i, p in pos.items():
        x = (p - lo) * k
        out[:, x:x + W * k] += fine[i][:, L * k:R * k]
        n[x:x + W * k] += 1
    return out / np.maximum(n, 1)


def read_song_info(video: str, times: Sequence[float], log: Callable[[str], None] = print,
                   window_s: float = 20.0, spans: Optional[Sequence[Tuple[float, float]]] = None
                   ) -> Optional[Dict[str, str]]:
    """OCR the HUD. `times` = a few video seconds during play: the instrument is read on those frames, the artist
    and title on a line stitched from `window_s` seconds of frames (5 per second) starting at two of them, so a
    scrolling title is read whole. Only frames inside `spans` [(t0, t1)] (the highway runs) are stitched, so a
    window never reaches the results screen (its score sits where the title is), a break or the pause menu;
    default = from the first to the last of `times`. -> dict(artist, title, instrument) or None."""
    import cv2
    import numpy as np
    from .source import open_source
    src = open_source(video)
    fps = src.fps
    frames = []
    for t in times:
        f = src.frame_at(t)
        if f is not None and f.shape[0] >= 1080 and f.shape[1] >= 1920:
            frames.append(f)
    if not frames:
        src.close()
        return None
    lines = {"artist": [], "title": []}
    step = max(1, round(fps / 5))
    spans = list(spans) if spans else [(min(times), max(times))]
    in_play = lambda x: any(a <= x <= b for a, b in spans)
    starts = sorted(times)[len(times) // 4::max(1, len(times) // 2)][:2]
    cover = src.coverage("hud_text") if src.kind == "fcap" else None
    if cover:                                  # a live capture keeps the title strip only at the start of the song
        # (not its first seconds: the HUD text may still be animating in)
        starts = [x for x in (cover[0] + 15.0, cover[0] + 15.0 + 1.5 * window_s) if x + window_s <= cover[1] + 1.0]
        starts = starts or [cover[0]]
    for t in starts:
        ms = {k: [] for k in lines}
        hi = {k: [] for k in lines}
        for i, (_, f) in enumerate(src.frames(t, t + window_s)):
            if i % step == 0 and in_play(t + i / fps):
                for k in lines:
                    y0, y1, x0, x1 = LINES[k]
                    ms[k].append(text_mask(f[y0:y1, x0:x1]))
                    hi[k].append(text_mask(cv2.resize(f[y0:y1, x0:x1], None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)))
        for k in lines:
            pano = stitch(ms[k], hi[k], 3)
            if pano is not None:
                lines[k].append(pano)
    src.close()
    images, keys = [], []
    y0, y1, x0, x1 = LINES["instrument"]
    for f in frames:                           # purple text: colour crop on a black border
        img = cv2.resize(f[y0:y1, x0:x1], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        images.append(cv2.copyMakeBorder(img, 20, 20, 40, 40, cv2.BORDER_CONSTANT, value=(0, 0, 0)))
        keys.append("instrument")
    for key, panos in lines.items():           # stitched white text (already x3) as black on white
        for pano in panos:
            img = np.where(pano > 0.5, 0, 255).astype(np.uint8)
            images.append(cv2.copyMakeBorder(img, 20, 20, 90, 90, cv2.BORDER_CONSTANT, value=255))  # 40 lost the "4" of "4 Raws"
            keys.append(key)
    res, why = ocr_images(video, images)
    if res is None:
        log(f"HUD text: {why}; the folder is named after the video file")
        return None
    votes = {k: Counter() for k in LINES}
    for key, lines_ in zip(keys, res):
        text = " ".join(lines_).strip()
        if key == "instrument":
            text = instrument_of(text) or ""
        if text:
            votes[key][text] += 1
    # most frequent reading; on a tie the longer one (a stitch that missed part of a scrolling line is shorter)
    info = {k: (max(v.items(), key=lambda kv: (kv[1], len(kv[0])))[0] if v else "") for k, v in votes.items()}
    if not info["title"] or not info["instrument"]:
        log(f"HUD text not recognised (read: {info}); the folder is named after the video file")
        return None
    return info


# results screen after the song: the STATS panel ("Total notes 339", "Perfect notes 180 (53%)", ...), 1920x1080
STATS = (480, 840, 560, 880)                                   # (y0, y1, x0, x1) of the whole panel
STAT_ROWS = {"total": 545, "perfect": 582, "good": 619, "missed": 656, "streak": 730}   # row centre y; value x 738-878
# (the OCR does not read the "0 (0%)" of Missed notes: then missed = total - perfect - good)


def _white_on_black(crop, scale):
    import cv2
    import numpy as np
    m = text_mask(cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
    return cv2.copyMakeBorder(np.where(m > 0, 0, 255).astype(np.uint8), 30, 30, 90, 90, cv2.BORDER_CONSTANT, value=255)


def first_int(text: str) -> Optional[int]:
    """A results cell: '339', '1,234' or '180 (53%)'; the cell must START with a clean number (a misread letter such as
    'l80' -> None), what follows may be the percentage in any OCR shape ('(440/0)') or the panel edge ('|')."""
    m = re.fullmatch(r"(\d{1,3}(?:[,.]\d{3})+|\d+)(?:\s*[(|].*)?", text.strip())
    return int(re.sub(r"\D", "", m.group(1))) if m else None


def read_results(video: str, start_s: float, max_s: float = 120.0) -> Tuple[Optional[Dict[str, int]], str]:
    """Look for the STATS panel of the results screen at 1 s steps from `start_s` (the end of the song) for up to
    `max_s`. -> (dict(total, perfect, good, missed), "") or (None, reason)."""
    from .source import open_source
    src = open_source(video)
    end = src.duration
    frames, t, read = [], start_s, 0
    while t < min(end, start_s + max_s):
        f = src.frame_at(t)
        if f is None:
            break
        read += 1
        if f.shape[0] >= 1080 and f.shape[1] >= 1920:
            frames.append(f)
        t += 1.0
    src.close()
    if not read:
        return None, "the recording ends with the song"
    if not frames:
        return None, "the recording is not 1920x1080"
    y0, y1, x0, x1 = STATS
    res, why = ocr_images(video, [_white_on_black(f[y0:y1, x0:x1], 2) for f in frames])
    if res is None:
        return None, why
    shown = [f for f, lines in zip(frames, res) if "total notes" in " ".join(lines).lower()]
    if not shown:
        return None, "the results screen with its STATS panel is not in the recording"
    shown = shown[-5:]                                           # the panel is static; a few frames for a vote
    # two scales: the OCR drops some short cells at one of them ("461" read only at x2 on Die With A Smile)
    cells = [_white_on_black(f[y - 17:y + 17, 738:878], s) for s in (3, 2) for f in shown for y in STAT_ROWS.values()]
    res, why = ocr_images(video, cells)
    if res is None:
        return None, why
    votes = {k: Counter() for k in STAT_ROWS}
    for i, lines in enumerate(res):
        n = first_int(" ".join(lines))
        if n is not None:
            votes[list(STAT_ROWS)[i % len(STAT_ROWS)]][n] += 1
    out = results_from_votes(votes)
    if out is None:
        return None, "the STATS panel was found but its note count could not be read"
    return out, ""


def results_from_votes(votes: Dict[str, Counter]) -> Optional[Dict[str, int]]:
    """OCR readings of the STATS cells {row: Counter(value)} -> dict(total, perfect, good[, missed]) or None.
    One reading of the total can be wrong in a digit ("591" read as "691" in one of six cells on Congratulations,
    where Perfect 328 + Good 263 = 591 and Missed 0), so the total is checked against the other cells: a reading equal
    to Perfect + Good + Missed (Missed 0 when its cell was not read) wins over a more frequent one; without such a
    reading it must be at least the longest streak (a misread streak, "616" for 516, must not drop a total that adds up)."""
    top = {k: v.most_common(1)[0][0] for k, v in votes.items() if v}
    p, g, m = top.get("perfect"), top.get("good"), top.get("missed")
    read = votes.get("total", Counter())
    totals = Counter({n: c for n, c in read.items() if n >= top.get("streak", 0)})
    whole = p + g + (m or 0) if p is not None and g is not None else None
    if whole is not None and (whole in read or (not read and m is not None)):
        total = whole                                   # the cells agree (or the total was not read at all)
    elif totals:
        total = totals.most_common(1)[0][0]
    else:
        return None
    if p is not None and g is not None and p + g <= total:
        return dict(total=total, perfect=p, good=g, missed=total - p - g)
    return dict(total=total)                            # a breakdown that does not add up is left out
