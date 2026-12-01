"""Chart readers: standard MIDI (.mid) and Clone Hero (.chart). No external deps."""
from __future__ import annotations

import struct
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from .model import Chart, Note

DIFF_BASE = {"easy": 60, "medium": 72, "hard": 84, "expert": 96}   # 5 lanes: base..base+4
OD_PITCH = 116
MIDI_TAP_BEATS = 0.125   # shorter MIDI notes are taps (the video exporter writes taps as 1/16 beat)


# ---------------------------------------------------------------- MIDI ----
def _vlq(d: bytes, p: int) -> Tuple[int, int]:
    v = 0
    while True:
        b = d[p]
        p += 1
        v = (v << 7) | (b & 0x7F)
        if not b & 0x80:
            return v, p


def _parse_track(b: bytes):
    p, tick, status, name, events = 0, 0, 0, "", []
    while p < len(b):
        delta, p = _vlq(b, p)
        tick += delta
        s = b[p]
        if s == 0xFF:
            typ = b[p + 1]
            ln, q = _vlq(b, p + 2)
            data = b[q:q + ln]
            p = q + ln
            if typ == 0x03 and not name:
                name = data.decode("latin-1")
            elif typ == 0x51:
                events.append((tick, "tempo", int.from_bytes(data, "big"), 0))
            elif typ == 0x58:
                events.append((tick, "ts", data[0], 2 ** data[1]))
            elif typ == 0x2F:
                break
            continue
        if s in (0xF0, 0xF7):
            ln, q = _vlq(b, p + 1)
            p = q + ln
            continue
        if s & 0x80:
            status = s
            p += 1
        hi = status & 0xF0
        if hi in (0xC0, 0xD0):
            p += 1
            continue
        a, v = b[p], b[p + 1]
        p += 2
        if hi == 0x90 and v > 0:
            events.append((tick, "on", a, v))
        elif hi in (0x80, 0x90):
            events.append((tick, "off", a, 0))
    return name, events


def read_midi(path: str):
    with open(path, "rb") as fh:
        d = fh.read()
    if d[:4] != b"MThd":
        raise ValueError("Not a MIDI file")
    _fmt, ntr, div = struct.unpack(">HHH", d[8:14])
    if div & 0x8000:
        raise ValueError("SMPTE time division is not supported")
    p = 8 + struct.unpack(">I", d[4:8])[0]
    tracks = []
    for _ in range(ntr):
        if d[p:p + 4] != b"MTrk":
            raise ValueError("Corrupt MIDI track header")
        ln = struct.unpack(">I", d[p + 4:p + 8])[0]
        tracks.append(_parse_track(d[p + 8:p + 8 + ln]))
        p += 8 + ln
    return div, tracks


def list_midi_tracks(path: str) -> List[str]:
    return [n for n, _ in read_midi(path)[1]]


def midi_to_chart(path: str, track: Optional[str] = None, difficulty: str = "expert") -> Chart:
    res, tracks = read_midi(path)
    names = [n for n, _ in tracks]
    chosen = None
    wanted = [track] if track else ["PLASTIC GUITAR", "PART GUITAR"]
    for w in wanted:
        for n, ev in tracks:
            if n.strip().upper() == w.upper():
                chosen = ev
                break
        if chosen is not None:
            break
    if chosen is None:
        raise ValueError(f"Track not found. Available tracks: {names}. Use --track.")

    tempos, sigs = [], []
    for _, ev in tracks:
        for tick, kind, a, b in ev:
            if kind == "tempo":
                tempos.append((tick / res, 60e6 / a))
            elif kind == "ts":
                sigs.append((tick / res, a, b))

    lo = DIFF_BASE[difficulty.lower()]
    open_at: Dict[int, int] = {}
    spans = []   # (pitch, start_tick, end_tick)
    for tick, kind, a, _ in chosen:
        if kind == "on":
            open_at[a] = tick
        elif kind == "off" and a in open_at:
            spans.append((a, open_at.pop(a), tick))

    by_tick = defaultdict(float)
    lanes_at = defaultdict(set)
    phrases = []
    for pitch, s, e in spans:
        if lo <= pitch <= lo + 4:
            # MIDI has no zero-length notes: anything shorter than MIDI_TAP_BEATS is a tap, not a hold
            ln = (e - s) / res
            by_tick[s] = max(by_tick[s], ln if ln >= MIDI_TAP_BEATS else 0.0)
            lanes_at[s].add(pitch - lo)
        elif pitch == OD_PITCH:
            phrases.append((s / res, e / res))
    notes = [Note(t / res, ln, tuple(sorted(lanes_at[t]))) for t, ln in by_tick.items()]
    return Chart(notes, phrases, tempos or [(0.0, 120.0)], sigs or [(0.0, 4, 4)])


# --------------------------------------------------------------- .chart ----
def chart_file_to_chart(path: str, difficulty: str = "expert", instrument: str = "Single") -> Chart:
    sections: Dict[str, List[Tuple[str, str]]] = {}
    cur = None
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line == "{":
                continue
            if line == "}":
                cur = None
            elif line.startswith("[") and line.endswith("]"):
                cur = line[1:-1]
                sections[cur] = []
            elif cur is not None and "=" in line:
                k, v = line.split("=", 1)
                sections[cur].append((k.strip(), v.strip()))

    res = 192
    for k, v in sections.get("Song", []):
        if k == "Resolution":
            res = int(v)

    tempos, sigs = [], []
    for k, v in sections.get("SyncTrack", []):
        parts, tick = v.split(), int(k)
        if parts[0] == "B":
            tempos.append((tick / res, int(parts[1]) / 1000.0))
        elif parts[0] == "TS":
            den = 2 ** int(parts[2]) if len(parts) > 2 else 4
            sigs.append((tick / res, int(parts[1]), den))

    sec = difficulty.capitalize() + instrument
    if sec not in sections:
        raise ValueError(f"Section [{sec}] not found. Available: {list(sections)}")
    by_tick = defaultdict(float)
    phrases = []
    for k, v in sections[sec]:
        parts, tick = v.split(), int(k)
        if parts[0] == "N" and int(parts[1]) in (0, 1, 2, 3, 4, 7):
            by_tick[tick] = max(by_tick[tick], int(parts[2]) / res)
        elif parts[0] == "S" and parts[1] == "2":
            phrases.append((tick / res, (tick + int(parts[2])) / res))
    notes = [Note(t / res, ln) for t, ln in by_tick.items()]
    return Chart(notes, phrases, tempos or [(0.0, 120.0)], sigs or [(0.0, 4, 4)])


def load_chart(path: str, **kw) -> Chart:
    if path.lower().endswith(".chart"):
        return chart_file_to_chart(path, kw.get("difficulty", "expert"))
    return midi_to_chart(path, kw.get("track"), kw.get("difficulty", "expert"))
