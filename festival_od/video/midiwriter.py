"""Write a Chart as a standard MIDI file readable by festival_od.parsers (and Clone Hero/YARG)."""
from __future__ import annotations

import math
import struct

from ..model import Chart
from ..parsers import DIFF_BASE, OD_PITCH


def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def _track(events, name: str) -> bytes:
    data = b"\x00\xff\x03" + bytes([len(name)]) + name.encode("latin-1")
    last = 0
    for tick, _order, msg in sorted(events, key=lambda e: (e[0], e[1])):
        data += _vlq(tick - last) + msg
        last = tick
    data += b"\x00\xff\x2f\x00"
    return b"MTrk" + struct.pack(">I", len(data)) + data


def write_midi(chart: Chart, path: str, track_name: str = "PART GUITAR",
               difficulty: str = "expert", res: int = 480) -> None:
    tick = lambda beat: int(round(beat * res))
    meta = []
    for beat, bpm in chart.tempos:
        meta.append((tick(beat), 0, b"\xff\x51\x03" + int(round(60e6 / bpm)).to_bytes(3, "big")))
    for beat, num, den in chart.time_sigs:
        meta.append((tick(beat), 0, b"\xff\x58\x04" + bytes([num, int(math.log2(den)), 24, 8])))
    base = DIFF_BASE[difficulty.lower()]
    ev = []
    for n in chart.notes:
        s = tick(n.beat)
        e = max(s + res // 16, tick(n.beat + n.length))
        for lane in (n.lanes or (0,)):
            p = base + min(max(lane, 0), 4)
            ev.append((s, 1, b"\x90" + bytes([p, 100])))
            ev.append((e, 0, b"\x80" + bytes([p, 0])))
    for s, e in chart.phrases:
        ev.append((tick(s), 1, b"\x90" + bytes([OD_PITCH, 100])))
        ev.append((max(tick(e), tick(s) + 1), 0, b"\x80" + bytes([OD_PITCH, 0])))
    with open(path, "wb") as f:
        f.write(b"MThd" + struct.pack(">IHHH", 6, 1, 2, res))
        f.write(_track(meta, "tempo") + _track(ev, track_name))
