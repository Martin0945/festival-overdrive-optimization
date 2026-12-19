"""Image sources: a screen recording (OpenCV) or a live capture file (.fcap) written by the overlay.

A .fcap holds only a few strips of the screen (the scan row, the hit-line rings, the Overdrive bar, the HUD text ...),
each at its own rate. Its frames are a full-size canvas into which the latest record of every strip is pasted, so the
detection code reads the same pixels as from a video.

File format (gzip): one JSON header line {"format": "fodcap", "version": 1, "width", "height", "regions": [...]},
each region {"id", "name", "y0", "y1", "x0", "x1", "step"} (rows y0, y0+step, ... < y1; columns x0 .. x1-1), then
records: <u8 id><f64 time s> + the region's BGR bytes (rows x width x 3); id 255 = a key: <u16 virtual key><u8 down>;
id 254 = a note: <u16 length> + JSON, merged into the header (the overlay's automatic mode knows only after the
song has started whether the take is "mode": "learn" or "play").
"""
from __future__ import annotations

import bisect
import gzip
import json
import os
import struct
import zlib
from typing import Dict, Iterator, List, Optional, Sequence, Tuple

import numpy as np

FCAP_EXT = ".fcap"
KEY_ID = 255
NOTE_ID = 254
_HEAD = struct.Struct("<Bd")
_KEY = struct.Struct("<HB")
_LEN = struct.Struct("<H")


def read_gzip(path: str) -> bytes:
    """The decompressed bytes, also of a file whose gzip stream was cut off (the overlay's window was closed during a
    take, so the stream was never finished): everything before the cut is kept, gzip.open would raise EOFError."""
    out, d = [], zlib.decompressobj(16 + zlib.MAX_WBITS)
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            while chunk:
                try:
                    out.append(d.decompress(chunk))
                except zlib.error:                      # damaged data at the cut: keep what came before
                    return b"".join(out)
                if not d.eof:
                    break
                chunk = d.unused_data                   # a second gzip member (concatenated files)
                d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    return b"".join(out)


def region_rows(r: dict) -> int:
    return len(range(r["y0"], r["y1"], r.get("step", 1)))


def region_shape(r: dict) -> Tuple[int, int, int]:
    return region_rows(r), r["x1"] - r["x0"], 3


def crop_region(frame: np.ndarray, r: dict) -> np.ndarray:
    return frame[r["y0"]:r["y1"]:r.get("step", 1), r["x0"]:r["x1"]]


def fcap_header(path: str) -> dict:
    """The header line of a capture, without reading the rest (the notes the overlay adds at the end are not in it)."""
    with gzip.open(path, "rb") as f:
        return json.loads(f.readline())


def has_highway(path: str) -> bool:
    """A capture keeps the lanes' columns, or kept them until they added nothing (highway_added)."""
    try:
        head = fcap_header(path)
    except (OSError, ValueError, EOFError):
        return False
    return "highway_added" in head or any(r.get("name") == "lanes" for r in head.get("regions", []))


def drop_region(path: str, name: str, **header) -> int:
    """Rewrites a capture without the records of region `name` (keys and notes stay), `header` added to its header.
    -> bytes saved."""
    raw = read_gzip(path)
    nl = raw.find(b"\n")
    head = json.loads(raw[:nl])
    drop = {r["id"] for r in head["regions"] if r["name"] == name}
    size = {r["id"]: int(np.prod(region_shape(r))) for r in head["regions"]}
    head["regions"] = [r for r in head["regions"] if r["id"] not in drop]
    head.update(header)
    before = os.path.getsize(path)
    tmp = path + ".tmp"
    with gzip.open(tmp, "wb", compresslevel=1) as f:
        f.write((json.dumps(head) + "\n").encode())
        pos, n, start = nl + 1, len(raw), nl + 1
        while pos + _HEAD.size <= n:
            rid = raw[pos]
            k = _HEAD.size + (_KEY.size if rid == KEY_ID else _LEN.size + _LEN.unpack_from(raw, pos + _HEAD.size)[0]
                              if rid == NOTE_ID else size.get(rid, 0))
            if rid not in size and rid not in (KEY_ID, NOTE_ID) or pos + k > n:
                break
            if rid in drop:
                f.write(raw[start:pos])
                start = pos + k
            pos += k
        f.write(raw[start:pos])
    os.replace(tmp, path)
    return before - os.path.getsize(path)


class FcapWriter:
    """Python writer (the converter and the tests; the overlay writes the same format from C#)."""

    def __init__(self, path: str, regions: Sequence[dict], width: int = 1920, height: int = 1080,
                 extra: Optional[dict] = None):
        self.regions = {r["id"]: r for r in regions}
        self.f = gzip.open(path, "wb", compresslevel=1)
        head = {"format": "fodcap", "version": 1, "width": width, "height": height, **(extra or {}),
                "regions": list(regions)}
        self.f.write((json.dumps(head) + "\n").encode())

    def write(self, rid: int, t: float, data: np.ndarray) -> None:
        r = self.regions[rid]
        data = np.ascontiguousarray(data, dtype=np.uint8)
        if data.shape != region_shape(r):
            raise ValueError(f"region {r['name']}: shape {data.shape}, expected {region_shape(r)}")
        self.f.write(_HEAD.pack(rid, t) + data.tobytes())

    def key(self, t: float, vk: int, down: bool) -> None:
        self.f.write(_HEAD.pack(KEY_ID, t) + _KEY.pack(vk, int(down)))

    def note(self, t: float, fields: dict) -> None:
        data = json.dumps(fields).encode()
        self.f.write(_HEAD.pack(NOTE_ID, t) + _LEN.pack(len(data)) + data)

    def close(self) -> None:
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class FcapSource:
    """A live capture file. The clock is the "scan" region (one record per captured screen frame)."""
    kind = "fcap"

    def __init__(self, path: str):
        raw = read_gzip(path)
        nl = raw.find(b"\n")
        if nl < 0:
            raise IOError(f"{path}: no header (the capture was stopped right away?)")
        head = json.loads(raw[:nl])
        if head.get("format") != "fodcap":
            raise IOError(f"Not a live capture file: {path}")
        self.header = head
        self.width, self.height = head["width"], head["height"]
        self.regions: Dict[int, dict] = {r["id"]: r for r in head["regions"]}
        times: Dict[int, List[float]] = {rid: [] for rid in self.regions}
        offs: Dict[int, List[int]] = {rid: [] for rid in self.regions}
        size = {rid: int(np.prod(region_shape(r))) for rid, r in self.regions.items()}
        self.keys: List[Tuple[float, int, bool]] = []
        pos, n = nl + 1, len(raw)
        while pos + _HEAD.size <= n:
            rid, t = _HEAD.unpack_from(raw, pos)
            pos += _HEAD.size
            if rid == KEY_ID:
                if pos + _KEY.size > n:
                    break
                vk, down = _KEY.unpack_from(raw, pos)
                self.keys.append((t, vk, bool(down)))
                pos += _KEY.size
                continue
            if rid == NOTE_ID:
                if pos + _LEN.size > n or pos + _LEN.size + _LEN.unpack_from(raw, pos)[0] > n:
                    break
                size_n = _LEN.unpack_from(raw, pos)[0]
                head.update(json.loads(raw[pos + _LEN.size:pos + _LEN.size + size_n]))
                pos += _LEN.size + size_n
                continue
            if rid not in self.regions:
                raise IOError(f"{path}: unknown region id {rid} at byte {pos}")
            if pos + size[rid] > n:                     # cut off (the overlay was killed): drop the last record
                break
            times[rid].append(t)
            offs[rid].append(pos)
            pos += size[rid]
        start = head.get("start_from")                 # the song was started over from the pause menu: only the last try
        if start is not None:
            for rid in self.regions:
                keep = [i for i, x in enumerate(times[rid]) if x >= start]
                times[rid] = [times[rid][i] for i in keep]
                offs[rid] = [offs[rid][i] for i in keep]
            self.keys = [k for k in self.keys if k[0] >= start]
        buf = np.frombuffer(raw, dtype=np.uint8)
        self.times = {rid: np.asarray(v, dtype=np.float64) for rid, v in times.items()}
        self.data = {rid: np.stack([buf[o:o + size[rid]].reshape(region_shape(self.regions[rid])) for o in offs[rid]])
                     if offs[rid] else np.zeros((0,) + region_shape(self.regions[rid]), np.uint8)
                     for rid in self.regions}
        by_name = {r["name"]: rid for rid, r in self.regions.items()}
        if "scan" not in by_name or not len(self.times[by_name["scan"]]):
            raise IOError(f"{path}: no scan-row records")
        self.clock = by_name["scan"]
        t = self.times[self.clock]
        self.fps = 1.0 / float(np.median(np.diff(t))) if len(t) > 1 else 60.0
        self.duration = float(t.max())
        self.frame_count = len(t)

    def coverage(self, name: str) -> Optional[Tuple[float, float]]:
        """(first, last) record time of a region, None if it has no records."""
        for rid, r in self.regions.items():
            if r["name"] == name and len(self.times[rid]):
                return float(self.times[rid][0]), float(self.times[rid][-1])
        return None

    def _paste(self, canvas: np.ndarray, rid: int, k: int) -> None:
        r, d = self.regions[rid], self.data[rid][k]
        step = r.get("step", 1)
        if step == 1:
            canvas[r["y0"]:r["y1"], r["x0"]:r["x1"]] = d
        else:                                           # repeat each row over its step (means/stds stay alike)
            for i, y in enumerate(range(r["y0"], r["y1"], step)):
                canvas[y:min(y + step, r["y1"]), r["x0"]:r["x1"]] = d[i]

    def screen(self) -> List[int]:
        """Regions that are parts of the screen picture ("lanes" = the lanes' columns, packed: app/Highway.cs Saved; "mult" = the
        multiplier ring's samples, packed: video/ring.py)."""
        return [rid for rid, r in self.regions.items() if r["name"] not in ("lanes", "mult")]

    def frames(self, start_s: float = 0.0, end_s: Optional[float] = None) -> Iterator[Tuple[float, np.ndarray]]:
        """(time, frame) for every captured screen frame in [start_s, end_s]; the frame is ONE canvas updated in
        place (copy it to keep it). Regions recorded more rarely keep their latest record."""
        canvas = np.zeros((self.height, self.width, 3), np.uint8)
        clock = self.times[self.clock]
        nxt = {rid: 0 for rid in self.regions}
        screen = self.screen()
        for i in range(bisect.bisect_left(clock, start_s - 1e-9), len(clock)):
            t = clock[i]
            if end_s is not None and t > end_s:
                break
            for rid in screen:
                ts = self.times[rid]
                k = nxt[rid]
                while k < len(ts) and ts[k] <= t + 1e-9:
                    k += 1
                if k != nxt[rid]:
                    self._paste(canvas, rid, k - 1)
                nxt[rid] = k
            yield float(t), canvas

    def frame_at(self, t: float) -> Optional[np.ndarray]:
        """A new canvas with the latest record of every region at time t (None after the end)."""
        if t > self.duration + 1e-9:
            return None
        canvas = np.zeros((self.height, self.width, 3), np.uint8)
        for rid in self.screen():
            ts = self.times[rid]
            k = bisect.bisect_right(ts, t + 1e-9)
            if k:
                self._paste(canvas, rid, k - 1)
        return canvas

    def close(self) -> None:
        pass


class VideoSource:
    """A screen recording read with OpenCV."""
    kind = "video"

    def __init__(self, path: str):
        import cv2
        self.cv2 = cv2
        self.cap = cv2.VideoCapture(path)
        if not self.cap.isOpened():
            raise IOError(f"Cannot open video: {path}")
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 60.0
        self.frame_count = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.duration = self.frame_count / self.fps
        self.first_index = 0

    def frames(self, start_s: float = 0.0, end_s: Optional[float] = None) -> Iterator[Tuple[float, np.ndarray]]:
        cv2, cap = self.cv2, self.cap
        if start_s > 0:
            cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000.0)
            self.first_index = int(round(cap.get(cv2.CAP_PROP_POS_FRAMES)))
        else:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            self.first_index = 0
        i = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            # rounded: OpenCV 4.6 and 4.14 differ in the last bits, enough to tip a limit of whole frames (0.15 s = 9)
            yield round(cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0, 9), frame
            i += 1
            if end_s is not None and (self.first_index + i) / self.fps >= end_s:
                break

    def frame_at(self, t: float) -> Optional[np.ndarray]:
        self.cap.set(self.cv2.CAP_PROP_POS_MSEC, t * 1000.0)
        ok, f = self.cap.read()
        return f if ok else None

    def close(self) -> None:
        self.cap.release()


_last_fcap: Dict[str, FcapSource] = {}


def open_source(path: str):
    """A video, or a live capture (the last one is kept in memory: it is read several times per analysis)."""
    if not path.lower().endswith(FCAP_EXT):
        return VideoSource(path)
    if path not in _last_fcap:
        _last_fcap.clear()
        _last_fcap[path] = FcapSource(path)
    return _last_fcap[path]


def press_offset(events, keys, lane_vk: Sequence[int], guess: float = 0.4, window: float = 0.08):
    """Key presses of a live capture against the notes on the scan row -> (median press - note time, presses matched).
    That is the note's travel to the hit line plus the player's own timing: what the overlay's screen sync needs.
    The highway speed is a setting of the game, so every travel from 0.1 to 1.2 s is tried: the one where the most
    presses have a note of their lane within 30 ms wins (`guess` only settles a tie)."""
    lanes = {vk: i for i, vk in enumerate(lane_vk)}
    by_lane: Dict[int, List[float]] = {}
    for e in events:
        if not getattr(e, "lift", False):
            by_lane.setdefault(e.lane, []).append(e.time)
    for v in by_lane.values():
        v.sort()
    presses = [(t, lanes[vk]) for t, vk, down in keys if down and vk in lanes]

    def match(center, tol):
        out = []
        for t, lane in presses:
            ts = by_lane.get(lane, [])
            k = bisect.bisect_left(ts, t - center)
            best = min((t - ts[j] for j in (k - 1, k) if 0 <= j < len(ts)), key=lambda d: abs(d - center), default=None)
            if best is not None and abs(best - center) <= tol:
                out.append(best)
        return out
    tries = [(len(match(k / 100, 0.03)), -abs(k / 100 - guess), k / 100) for k in range(10, 121)]
    n, _, center = max(tries)
    if n < 5:
        return None, n
    final = match(float(np.median(match(center, 0.05))), window)
    return (float(np.median(final)) if final else None), len(final)


def summary(path: str) -> str:
    """Capture check (overlay --capture-test): frame rate, gaps, repeated frames, records per region."""
    src = open_source(path)
    if src.kind != "fcap":
        return f"{path}: not a live capture"
    t = src.times[src.clock]
    scan = src.data[src.clock]
    dt = np.diff(t) if len(t) > 1 else np.array([0.0])
    same = int(sum(np.array_equal(scan[i], scan[i - 1]) for i in range(1, len(scan))))
    lines = [f"{path}: {len(t)} frames in {t[-1] - t[0]:.1f} s = {src.fps:.1f} fps (median), "
             f"longest gap {dt.max() * 1000:.0f} ms, gaps over 25 ms: {int((dt > 0.025).sum())}, "
             f"scan row unchanged from the frame before: {same}",
             "records: " + ", ".join(f"{r['name']} {len(src.times[rid])}" for rid, r in src.regions.items()),
             f"key events: {len(src.keys)}"]
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    from ..runtime import setup_output
    setup_output()
    for p in sys.argv[1:]:
        print(summary(p))
