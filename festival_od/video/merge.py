"""Several takes of one song -> one chart: a phrase broken in one take is taken from a take where it was whole.

The game shows the notes of a phrase glowing until one of them is missed; then all the rest turn coloured at once
(seen on basket_case_failed.mp4). A broken phrase is therefore always the beginning of the real one, never longer,
so a note that glowed inside a phrase in ANY take is a phrase note."""
from __future__ import annotations

from collections import deque
from typing import List, Optional, Tuple

import numpy as np

from .signals import Event


def align(base: List[Event], other: List[Event], tol_s: float = 0.05, pair_s: float = 0.1):
    """-> pairs [(base event, other event)] of the same note in two takes, each event used once.

    The takes start at different times: the shift shared by the most notes of the same lane is found first. Two
    recordings of one song still disagree by tens of ms from note to note and drift apart slowly (the two Basket
    Case videos: -59 to +45 ms around the best constant shift, ~40 ms of drift in 40 s), so the notes are paired
    in order, lane by lane, within `pair_s` of a shift that follows the last pairs."""
    lanes = {}
    for e in sorted(other, key=lambda e: e.time):
        lanes.setdefault(e.lane, []).append(e)
    diffs = [(np.array([e.time for e in base if e.lane == lane])[:, None]
              - np.array([o.time for o in seq])[None, :]).ravel() for lane, seq in lanes.items()]
    d = np.sort(np.concatenate(diffs)) if diffs else np.zeros(0)
    if not len(d):
        return []
    hi = np.searchsorted(d, d + 2 * tol_s, side="right")       # the shift shared by the most note pairs
    i = int(np.argmax(hi - np.arange(len(d))))
    off = float(np.median(d[i:hi[i]]))
    nxt = {lane: 0 for lane in lanes}
    recent, pairs = deque(maxlen=9), []
    for e in sorted(base, key=lambda e: e.time):
        seq = lanes.get(e.lane, [])
        j = nxt.get(e.lane, 0)
        while j < len(seq) and seq[j].time + off < e.time - pair_s:
            j += 1
        best = None
        for k in range(j, len(seq)):
            dt = seq[k].time + off - e.time
            if dt > pair_s:
                break
            if best is None or abs(dt) < best[0]:
                best = (abs(dt), k)
        if best:
            pairs.append((e, seq[best[1]]))
            j = best[1] + 1
            recent.append(e.time - seq[best[1]].time)
            if len(recent) >= 5:
                off = float(np.median(recent))
        nxt[e.lane] = j
    return pairs


def merge_glow(base: List[Event], other: List[Event], other_phrases, min_fit: float = 0.9, min_notes: int = 20
               ) -> Tuple[Optional[list], float]:
    """Mark (`glow`) the notes of `base` that are phrase notes in the other take.

    -> (the other take's phrases as sets of base notes [frozenset of id(event)], None for a phrase with a note that
    has no partner; share of the notes that fit). The list is None when the takes are not the same chart (another
    song or difficulty): nothing is marked then. A take that ends early still fits with the notes it has."""
    pairs = align(base, other)
    n = min(len(base), len(other))
    fit = len(pairs) / n if n else 0.0
    if n < min_notes or fit < min_fit:
        return None, fit
    partner = {id(o): b for b, o in pairs}
    spans = []
    for ph in other_phrases:
        mine = [partner.get(id(e)) for e in ph["events"]]
        for b in mine:
            if b is not None:
                b.glow = True
        spans.append(None if any(b is None for b in mine) else frozenset(id(b) for b in mine))
    return spans, fit
