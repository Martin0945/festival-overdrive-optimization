"""Notes from the whole highway (2026-12-18): learned takes keep the lanes' columns (region "lanes", app/Highway.cs Saved),
one row every 2 px from y 450 to 792, per lane the mean of 3 px beside the centre (the overlay's column) and of 3 px at the centre.

The scan row alone merges notes that follow closely in one lane (Imperial March, Lead: a note and a lift ~0.1 s apart make one
ragged pulse; 959 of 1033 notes). On the highway every note is seen in ~70 frames on its way down: its bright bottom rim with the
dark shadow under it, mapped back through the perspective to the time it crosses the scan row, gives the same time within
~7 ms in every frame. Notes the scan row did not see are added to its events."""
from dataclasses import replace
from typing import Dict, List, Optional, Tuple

import numpy as np

from .signals import Event, VideoConfig

ROWS_Y0, ROWS_STEP, ROWS = 450, 2, 172
USE_Y = (470, 720)          # below ~720 the hit flashes and sparks cover the notes
RIM_MIN = 380               # B+G+R of a note's bottom rim
SHADOW = 0.4                # the row under it: at most this share of the rim (internal edges of a note stay above ~0.65)
GAP_S = 0.012               # one note's times stay within ~±7 ms; clusters split at this gap
MIN_VOTES = 30              # frames that saw the head (a note is visible in ~70 between y 470 and 720 at speed 1)
SAME_S = 0.05               # a weaker head this close after another one is a part of it (its inner edge, a lift on it)
WHITE_Y = 620               # the glow is read where the note is big: 6-12 px above its rim, heads at y >= 620
GLOW = 0.68                 # min/max channel of that colour: glowing notes 0.71-0.98, the others <= 0.10, the red lane 0.64
                            # (Imperial March, 897 notes seen on both, against the scan row's whiteness)


def lanes_of(src) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """(times, columns [frames, rows, lane, side/centre, BGR]) of a capture that keeps the lanes, else None."""
    for rid, r in getattr(src, "regions", {}).items():
        if r["name"] == "lanes" and r["x1"] - r["x0"] == ROWS * 5 * 2 and len(src.times[rid]):
            return src.times[rid], src.data[rid].reshape(-1, ROWS, 5, 2, 3)
    return None


def _tau(y, view: dict):
    h, a = view["horizon"], view["a"]
    return a / (640.0 - h) - a / (np.asarray(y, dtype=np.float64) - h)


def _bottoms(cols: np.ndarray, lane: int):
    """-> (frame, row, whiteness of the note above, or NaN where the note is too small) of every note rim with its
    shadow under it."""
    c = cols[:, :, lane, 1, :].astype(np.int16)
    s = c.sum(-1)
    bot = (s[:, :-1] > RIM_MIN) & (s[:, 1:] < SHADOW * s[:, :-1])
    ys = ROWS_Y0 + ROWS_STEP * np.arange(ROWS)
    bot[:, (ys[:-1] < USE_Y[0]) | (ys[:-1] > USE_Y[1])] = False
    f, i = np.nonzero(bot)
    body = np.zeros((len(f), 3))
    for k in range(3, 7):                      # the note's colour: 6-12 px above the rim (a note is ~28 px tall at y 600)
        body += c[f, np.maximum(0, i - k)]
    white = body.min(1) / np.maximum(1.0, body.max(1))
    white[ys[i] < WHITE_Y] = np.nan
    return f, i, white


def _speed(t, rows_y, frames, rows, view) -> float:
    """The highway speed that makes the heads' times sharpest (the player's setting; 1 = the perspective's own)."""
    best, arg = -1.0, 1.0
    for sp in np.exp(np.linspace(np.log(0.5), np.log(3.0), 61)):
        u = t[frames] - _tau(rows_y[rows] + 1.0, view) / sp
        h = np.bincount(((u - u.min()) / 0.004).astype(np.int64))
        score = float((h.astype(np.float64) ** 2).sum())
        if score > best:
            best, arg = score, sp
    return arg


def lane_heads(t: np.ndarray, cols: np.ndarray, cfg: VideoConfig, speed: Optional[float] = None):
    """-> ([lane] -> [(time at the scan row (s), frames that saw it, whiteness)], speed)."""
    view = cfg.highway_view
    ys = ROWS_Y0 + ROWS_STEP * np.arange(ROWS)
    found = [_bottoms(cols, lane) for lane in range(5)]
    if speed is None:
        f = np.concatenate([x[0] for x in found]); i = np.concatenate([x[1] for x in found])
        pick = np.random.default_rng(0).choice(len(f), min(len(f), 200000), replace=False) if len(f) else []
        speed = _speed(t, ys, f[pick], i[pick], view) if len(f) else 1.0
    heads = []
    for f, i, white in found:
        u = t[f] - _tau(ys[i] + 1.0, view) / speed
        o = np.argsort(u)
        u, white = u[o], white[o]
        cl, s = [], 0
        for k in range(1, len(u) + 1):
            if k == len(u) or u[k] - u[k - 1] > GAP_S:
                if k - s >= MIN_VOTES:
                    w = white[s:k]; w = w[~np.isnan(w)]
                    item = (float(np.median(u[s:k])), k - s, float(np.median(w)) if len(w) >= 3 else 0.0)
                    if cl and item[0] - cl[-1][0] < SAME_S:
                        if item[1] > cl[-1][1]:
                            cl[-1] = item
                    else:
                        cl.append(item)
                s = k
        heads.append(cl)
    return heads, speed


LIFT_D = 150               # a lift (triangle) is bright at the lane's centre only: centre minus side column (B+G+R)
LIFT_H = (0.8, 2.0)         # its height in note heights (a note's narrower top is 2-3 rows, a hold's tail longer)
LIFT_VOTES = 30          # as many frames as a head (MIN_VOTES): 20-26 gave 2 lifts the other take did not have


def lane_lifts(t: np.ndarray, cols: np.ndarray, cfg: VideoConfig, speed: float, heads):
    """Lifts lying right on a note (no shadow of their own, so no head): a centre-only bright run with a note's body right
    under it. -> [lane] -> [(time at the scan row, frames)], without those at a head (a note itself).
    Imperial March: 42 a take, 35 of them in the other take too; the 9 no note was near were the 9 the chart lacked."""
    view = cfg.highway_view
    ys = ROWS_Y0 + ROWS_STEP * np.arange(ROWS)
    hrow = np.maximum(2, (14 * (ys - view["horizon"]) / (640.0 - view["horizon"])).astype(int))
    out = []
    for lane in range(5):
        c = cols[:, :, lane, 1, :].astype(np.int16).sum(-1)
        s = cols[:, :, lane, 0, :].astype(np.int16).sum(-1)
        run = (c - s) > LIFT_D
        length = np.zeros(run.shape, np.int16)
        for i in range(ROWS):
            length[:, i] = np.where(run[:, i], (length[:, i - 1] if i else 0) + 1, 0)
        body = (c > 300) & (s > 300)
        under = np.zeros(run.shape, bool)
        for k in range(1, 5):
            under[:, :-k] |= body[:, k:]
        bot = np.zeros(run.shape, bool)
        bot[:, :-1] = run[:, :-1] & ~run[:, 1:]
        bot &= (length >= LIFT_H[0] * hrow) & (length <= LIFT_H[1] * hrow) & under
        bot[:, (ys < USE_Y[0]) | (ys > USE_Y[1])] = False
        f, i = np.nonzero(bot)
        u = np.sort(t[f] - _tau(ys[i] + 1.0, view) / speed)
        cl, s0 = [], 0
        for k in range(1, len(u) + 1):
            if k == len(u) or u[k] - u[k - 1] > GAP_S:
                if k - s0 >= LIFT_VOTES:
                    m = float(np.median(u[s0:k]))
                    if not any(abs(m - h[0]) < 0.025 for h in heads[lane]):
                        cl.append((m, k - s0))
                s0 = k
        out.append(cl)
    return out


def add_heads(events: List[Event], heads, play_t: np.ndarray, pair: float = 0.08, among: float = 1.0,
              merged: float = 0.06, lifts=None, log=print) -> List[Event]:
    """Events + the heads no event is paired with (a note the scan row missed). The heads' times are shifted onto the
    events' (median difference of the pairs; the events are timed at rise + head/2). Every event takes the nearest free
    head of its lane within `pair` s: one note's two times differ by up to ~65 ms (Basket Case), while a pulse the scan row
    merged from two notes ~90 ms apart takes only one of their heads. A free head that close to an event is added only when
    that event's pulse is long enough for two notes (> `merged` s); else it is the event's own note (both times off). A head
    is added only inside the analysed frames and with an event within `among` s before and after it (Basket Case: flashes
    in its break and after the last note). `lifts` (lane_lifts): added where no note is within 50 ms in their lane."""
    by_lane: Dict[int, np.ndarray] = {l: np.array(sorted(e.time for e in events if e.lane == l)) for l in range(5)}
    diffs = []
    for lane, hs in enumerate(heads):
        ev = by_lane[lane]
        for u, _, _ in hs:
            if len(ev):
                k = np.searchsorted(ev, u)
                d = [ev[j] - u for j in (k - 1, k) if 0 <= j < len(ev)]
                d = min(d, key=abs)
                if abs(d) < 0.08:
                    diffs.append(d)
    if len(diffs) < 50:
        log(f"Highway: only {len(diffs)} notes seen both on the scan row and on the highway, nothing added.")
        return events
    off = float(np.median(diffs))
    every = np.array(sorted(e.time for e in events))
    added = []
    for lane, hs in enumerate(heads):
        ev = by_lane[lane]
        span = {round(e.time, 6): e.fall - e.time for e in events if e.lane == lane}
        cand = sorted((abs(ev[j] - (u + off)), j, i) for i, (u, _, _) in enumerate(hs)
                      for j in range(max(0, np.searchsorted(ev, u + off - pair)), min(len(ev), np.searchsorted(ev, u + off + pair))))
        used_e, used_h = set(), set()
        for d, j, i in cand:
            if j not in used_e and i not in used_h:
                used_e.add(j); used_h.add(i)
        for i, (u, votes, white) in enumerate(hs):
            t = u + off
            if i in used_h:
                continue
            k = np.searchsorted(ev, t)
            close = [j for j in (k - 1, k) if 0 <= j < len(ev) and abs(ev[j] - t) < pair]
            if close and all(span[round(ev[j], 6)] <= merged for j in close):
                continue                       # that event is this note: its time and the head's are both a bit off
            k = np.searchsorted(play_t, t)
            if not any(0 <= j < len(play_t) and abs(play_t[j] - t) < 0.1 for j in (k - 1, k)):
                continue                       # outside the song (a break, the lobby)
            k = np.searchsorted(every, t)
            if not (k > 0 and t - every[k - 1] <= among and k < len(every) and every[k] - t <= among):
                continue
            # white: the scan row's scale differs, only glowing or not is carried over (signals: od_whiteness 0.6)
            added.append(Event(time=t, fall=t + 0.04, lane=lane, white=0.8 if white >= GLOW else 0.1, peak=0.0))
    # a lift lying on a note crosses the scan row right behind it: one long pulse there ("hold" or a long span), else
    # the scan row would have seen it on its own (Imperial March: the 9 lifts found in both takes were all inside one)
    n_lifts = 0
    for lane, ls in enumerate(lifts or []):
        mine = [e for e in events if e.lane == lane] + [a for a in added if a.lane == lane]
        have = np.array(sorted(e.time for e in mine))
        for u, votes in ls:
            t = u + off
            k = np.searchsorted(have, t)
            if any(0 <= j < len(have) and abs(have[j] - t) < 0.05 for j in (k - 1, k)):
                continue
            under = [e for e in events if e.lane == lane and e.time < t <= e.time + max(e.length_s, e.fall - e.time) + 0.03
                     and max(e.length_s, e.fall - e.time) > merged]
            if not under:
                continue
            # it glows with the note it lies on (a phrase's notes all glow)
            added.append(Event(time=t, fall=t + 0.03, lane=lane, white=under[-1].white, peak=0.0, lift=True))
            n_lifts += 1
    # a "hold" with an added note inside it in its lane was a note and the note (or lift) right behind it, one long pulse
    # on the scan row (Imperial March: 12 holds of 0.27-0.46 beats; the MIDI round trip dropped the note inside)
    cut = 0
    out = []
    for e in events:
        if e.length_s > 0 and any(a.lane == e.lane and e.time < a.time < e.time + e.length_s for a in added):
            e = replace(e, length_s=0.0)
            cut += 1
        out.append(e)
    log(f"Highway: {sum(len(h) for h in heads)} note heads, {len(added)} not seen on the scan row - added "
        f"(heads vs scan row {off * 1000:+.0f} ms)" + (f", {n_lifts} of them lifts lying on a note" if n_lifts else "")
        + (f"; {cut} holds were two notes" if cut else "") + ".")
    return sorted(out + added, key=lambda e: (e.time, e.lane))
