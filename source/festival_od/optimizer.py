"""Optimal Overdrive activation via dynamic programming.

Assumes a perfect run (no misses), so the streak multiplier of every note is fixed
in advance. A note's gain from Overdrive is then (factor-1) * its normal value, and the
problem reduces to choosing activation windows that cover as much value as possible.

State: j = index of the first Overdrive phrase not yet consumed (bar is empty before j).
Move : wait, collect phrases, activate at time t -> window [t, end) (phrases completed
       inside the window extend it), continue from the first phrase after `end`.
Start state (re-planning during a song, `State`): notes before its beat are not scored, the streak goes on from
its count, lost phrases and those completed before it give nothing, the bar it holds is in the first state, and a
running activation is played out first (its gain is in the score, not in the activations).
Candidate start times (the optimum is always one of these):
  * just before a note onset (start-aligned),
  * the earliest start whose window still reaches a note (end-aligned),
  * the earliest moment activation is allowed.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from math import ceil
from typing import List, Optional

from .model import Chart, Rules, EPS


@dataclass
class Activation:
    start: float          # beat
    end: float            # beat
    bar: float            # bar fraction at activation
    gain: float           # extra points vs. not activating
    kind: str = ""        # safe plan: "hold" (during a long note), "pause" (first note after a pause) or "full"
                          # (bar full, no calm spot before the next phrase would be wasted)


def safe_spots(chart: Chart, pause_s: float = 0.5, margin_s: float = 0.2):
    """Calm moments to activate: (start beat, end beat, kind), sorted.
    * "pause": on the first note after at least `pause_s` without notes (the end of the previous note's hold counts);
    * "hold": while a long note is held, at least `margin_s` after its start and before its end, and at least
      `margin_s` away from any other note."""
    notes = chart.notes
    sec = chart.seconds_at
    onsets = [sec(n.beat) for n in notes]
    out, busy_until = [], float("-inf")
    for i, n in enumerate(notes):
        if i and onsets[i] - busy_until >= pause_s and onsets[i] > onsets[i - 1]:
            out.append((n.beat - EPS, n.beat - EPS, "pause"))
        busy_until = max(busy_until, sec(n.beat + n.length))
    for n in notes:
        if n.length <= 0:
            continue
        a, b = sec(n.beat) + margin_s, sec(n.beat + n.length) - margin_s
        cuts = [(t - margin_s, t + margin_s) for t in onsets if a - margin_s < t < b + margin_s and t != sec(n.beat)]
        lo = a
        for c0, c1 in sorted(cuts) + [(b, b)]:
            if min(c0, b) > lo:
                out.append((_beat_of(chart, lo), _beat_of(chart, min(c0, b)), "hold"))
            lo = max(lo, c1)
    return sorted(out)


def _beat_of(chart: Chart, t: float) -> float:
    """Inverse of chart.seconds_at."""
    for i, (b, bpm) in enumerate(chart.tempos):
        if i + 1 == len(chart.tempos) or t <= chart.seconds_at(chart.tempos[i + 1][0]):
            return b + (t - chart.seconds_at(b)) * bpm / 60.0


@dataclass
class Result:
    base_score: float
    optimal_score: float
    activations: List[Activation]
    running_gain: float = 0.0     # start state: gain of the activation still running at its beat (in optimal_score)


@dataclass(frozen=True)
class State:
    """A song in progress, to plan the rest of it. beat = now (notes from it on are still to be played);
    bar = Overdrive bar held now (0..1); streak = notes in the current streak (a miss sets it to 0; every note of a
    chord counts); lost = indices into chart.phrases that will not complete (a note of it was missed);
    active_until = beat where the running activation would end without more phrases (None = none running; then
    `bar` is ignored: the bar is empty after it)."""
    beat: float = 0.0
    bar: float = 0.0
    streak: int = 0
    lost: frozenset = frozenset()
    active_until: Optional[float] = None


def phrase_completions(chart: Chart):
    """(index into chart.phrases, beat of its last note) of every non-empty phrase, as Chart.phrase_completions."""
    onsets = [n.beat for n in chart.notes]
    out = []
    for k, (s, e) in enumerate(chart.phrases):
        lo, hi = bisect_left(onsets, s - EPS), bisect_left(onsets, e - EPS)
        if hi > lo:
            out.append((k, onsets[hi - 1]))
    return out


class Optimizer:
    def __init__(self, chart: Chart, rules: Rules, horizon_beats: Optional[float] = None, safe=None,
                 robust_s: float = 0.0, state: Optional[State] = None):
        """safe: list of (start beat, end beat, kind) from `safe_spots` - activations only inside them.
        robust_s: the press may be off by up to this many seconds either way; plan for the worst case.
        state: plan the rest of a song from this state (see State); None = the whole song played perfectly."""
        self.chart, self.r = chart, rules
        self.safe = sorted(safe) if safe is not None else None
        self.robust_s = robust_s
        self.state = state
        if state is None:
            self.pt = chart.phrase_completions()
        else:
            self.pt = [b for k, b in phrase_completions(chart) if k not in state.lost and b >= state.beat]
        self.onsets = [n.beat for n in chart.notes]
        self.L = rules.full_bar_beats
        self.horizon = horizon_beats
        self.k = max(1, ceil(rules.min_activation / rules.phrase_fill - 1e-9))
        self._build_events()
        # first DP state: j0 = first phrase not used yet, extra = bar held there besides its phrases
        self.j0, self.extra, self.running = 0, 0.0, 0.0
        self._start = False                 # solving the start state itself (its bar counts, see _extra)
        if state is not None:
            if state.active_until is not None:
                end = self._extend(0, state.active_until)[0]
                self.j0 = bisect_left(self.pt, end)
                self.running = (rules.overdrive_factor - 1.0) * max(0.0, self._range(state.beat, end))
            else:
                self.extra = min(rules.max_bar, max(0.0, state.bar))

    # --- base scoring (perfect play) ---
    def _build_events(self):
        r, ev = self.r, []
        streak = 0 if self.state is None else self.state.streak
        for n in self.chart.notes:
            if self.state is not None and n.beat < self.state.beat:
                continue                    # already played (or missed)
            # chord: every note of it scores, holds and counts for the streak (verified on Beanie: 138 notes in game)
            size = max(1, len(n.lanes)) if r.chord_notes_separate else 1
            mult = min(r.max_multiplier, 1 + streak // r.streak_per_level)
            streak += size
            ev.append((n.beat, r.note_points * mult * size))
            if n.length >= r.min_sustain_beats and r.sustain_points_per_beat > 0:
                tick, k = r.sustain_tick_beats, 1
                while k * tick <= n.length + 1e-9:
                    ev.append((n.beat + k * tick, r.sustain_points_per_beat * tick * mult * size))
                    k += 1
                rem = n.length - (k - 1) * tick
                if rem > 1e-9:
                    ev.append((n.beat + n.length, r.sustain_points_per_beat * rem * mult * size))
        ev.sort()
        self.times = [t for t, _ in ev]
        self.prefix = [0.0]
        for _, v in ev:
            self.prefix.append(self.prefix[-1] + v)
        self.base = self.prefix[-1]

    def _range(self, a: float, b: float) -> float:
        return self.prefix[bisect_left(self.times, b)] - self.prefix[bisect_left(self.times, a)]

    # --- overdrive mechanics ---
    def _extra(self, j: int) -> float:
        """Bar held in state j besides its phrases: only the start state's own bar. After an activation from it the
        DP goes on in a state without it, even at the same phrase j0."""
        return self.extra if self._start and j == self.j0 else 0.0

    def _bar(self, j: int, t: float) -> float:
        c = bisect_right(self.pt, t)
        return min(self.r.max_bar, self._extra(j) + (c - j) * self.r.phrase_fill)

    def _end(self, t: float, bar: float) -> float:
        """End beat of a window started at t with the given bar (with extensions)."""
        return self._end_lost(t, bar)[0]

    def _end_lost(self, t: float, bar: float):
        """(end beat, beats of Overdrive lost because a phrase completed while the bar was above 75 %)."""
        return self._extend(bisect_right(self.pt, t), t + bar * self.L)

    def _extend(self, i: int, end: float):
        """(end, lost) of a window that would end at `end`, extended by the phrases from pt[i] on."""
        L, cap, fill = self.L, self.r.max_bar, self.r.phrase_fill
        lost = 0.0
        while i < len(self.pt) and self.pt[i] < end:
            s = self.pt[i]
            lost += max(0.0, end - s + fill * L - cap * L)
            end = s + min(end - s + fill * L, cap * L)
            i += 1
        return end, lost

    def _wastes(self, j: int, t: float) -> bool:
        """Is any Overdrive lost: a phrase completed on a full bar before t, or during the window above 75 %?"""
        if self._extra(j) + (bisect_right(self.pt, t) - j) * self.r.phrase_fill > self.r.max_bar + 1e-9:
            return True
        return self._end_lost(t, self._bar(j, t))[1] > 1e-6

    def _window(self, j: int, t: float):
        bar = self._bar(j, t)
        end = self._end(t, bar)
        gain = (self.r.overdrive_factor - 1.0) * self._range(t, end)
        return bar, end, gain

    def _need(self, j: int, level: float, phrases: int) -> int:
        """Phrases to complete in state j until the bar reaches `level` (`phrases` of them from an empty bar)."""
        e = self._extra(j)
        return phrases if e == 0.0 else max(0, ceil((level - e) / self.r.phrase_fill - 1e-9))

    def _t_min(self, j: int) -> Optional[float]:
        need = self._need(j, self.r.min_activation, self.k)
        if need == 0:                       # the start state's bar is enough: from its beat on
            return self.state.beat - EPS
        idx = j + need - 1
        return self.pt[idx] + 2 * EPS if idx < len(self.pt) else None

    def _candidates(self, j: int, t_min: float):
        cands = {round(t_min, 9)}
        limit = t_min + self.horizon if self.horizon is not None else float("inf")
        e_min = self._window(j, t_min)[1]
        for o in self.onsets[bisect_left(self.onsets, t_min):]:
            if o > limit:
                break
            if o - EPS >= t_min:
                cands.add(round(o - EPS, 9))
            if o > t_min and e_min <= o:            # end-aligned: smallest t with end(t) > o
                lo, hi = t_min, o
                for _ in range(40):
                    mid = (lo + hi) / 2
                    if self._end(mid, self._bar(j, mid)) > o:
                        hi = mid
                    else:
                        lo = mid
                cands.add(round(hi, 9))
                if self.robust_s:                    # ... and late enough that an early press still reaches o
                    cands.add(round(hi + self._delta(hi) + 1e-6, 9))
        if self.robust_s:              # an early press must still come after the phrase that fills the bar
            cands.add(round(t_min + self._delta(t_min), 9))
            cands = {c for c in cands if c - self._delta(c) >= t_min - 1e-9}
        if self.safe is None:
            return sorted(cands)
        out = set()                 # safe plan: the gain is piecewise in t, so the ends of a spot plus the usual
        for a, b, _ in self.safe:   # candidates inside it cover the best start within the spot
            if b < t_min or a > limit:
                continue
            a = max(a, t_min)
            out.update([round(a, 9), round(b, 9)] + [c for c in cands if a <= c <= b])
        out = {c for c in out if not self._wastes(j, c)}             # never lose Overdrive in the safe plan
        full = self._full_span(j, t_min)
        if full and not any(full[0] <= c < full[1] for c in out):   # bar full, no calm spot without a loss:
            span = [c for c in cands if full[0] <= c < full[1]]     # activate anyway, without a loss if possible
            out.update([c for c in span if not self._wastes(j, c)] or span)
        if self.robust_s:                                            # the spot ends were added after that filter
            out = {c for c in out if c - self._delta(c) >= t_min - 1e-9}
        return sorted(out)

    def _full_span(self, j: int, t_min: float):
        """(from, to) while the bar is full, before the next phrase completes, or None."""
        need = self._need(j, self.r.max_bar, round(self.r.max_bar / self.r.phrase_fill))
        if need == 0:                       # the start state's bar is full already
            return (t_min, self.pt[j]) if j < len(self.pt) else None
        i = j + need - 1
        if i + 1 >= len(self.pt):
            return None
        return max(t_min, self.pt[i]), self.pt[i + 1]

    def kind_at(self, t: float) -> str:
        for a, b, kind in self.safe or []:
            if a - 1e-6 <= t <= b + 1e-6:
                return kind
        return "full" if self.safe is not None else ""

    # --- press timing errors (robust plan) ---
    def _delta(self, t: float) -> float:
        """robust_s in beats at beat t."""
        return self.robust_s * self.chart.bpm_at(t) / 60.0

    def _shifted(self, j: int, t: float, robust_s: float):
        """(gain, next state) for presses off by -robust_s .. +robust_s around t. A press on a note plays that note
        (verified rule), so the note stays doubled; only the window end moves. Elsewhere the start moves too.
        The gain is a step function of the shift, so the ends and the steps (an event crossing the start or the
        end of the window) cover its minimum."""
        d = robust_s * self.chart.bpm_at(t) / 60.0
        i = bisect_left(self.onsets, t)
        on_note = i < len(self.onsets) and abs(self.onsets[i] - EPS - t) < 1e-7
        end0 = self._window(j, t)[1]
        shifts = {-d, 0.0, d}
        shifts.update(e - end0 for e in self.times[bisect_left(self.times, end0 - d):bisect_right(self.times, end0 + d)])
        if not on_note:
            shifts.update(e - t + 1e-9 for e in self.times[bisect_right(self.times, t - d):bisect_right(self.times, t + d)])
        out = []
        for s in shifts:
            if abs(s) <= d + 1e-12:
                ts = t + s
                bar = self._bar(j, ts)
                if bar < self.r.min_activation - 1e-9:    # pressed before the bar was charged: nothing happens
                    out.append((0.0, j))
                    continue
                end = self._end(ts, bar)
                out.append(((self.r.overdrive_factor - 1.0) * max(0.0, self._range(t if on_note else ts, end)),
                            bisect_left(self.pt, end)))
        return out

    def worst_score(self, res: "Result", robust_s: float) -> float:
        """Score of a plan when every press is off by the worst amount within +-robust_s; a shift that uses up
        another phrase (or one fewer) carries over to the next activation."""
        total, j = res.base_score + res.running_gain, self.j0
        try:
            for i, x in enumerate(res.activations):
                self._start = i == 0 and self.extra > 0.0
                g, j = min(self._shifted(j, x.start, robust_s))
                total += g
        finally:
            self._start = False
        return total

    # --- solvers ---
    def _solve_state(self, j: int, f):
        """(value, choice) of state j; f = values of the later states."""
        t_min = self._t_min(j)
        if t_min is None:
            return 0.0, None
        best, arg = (0.0, 0.0), None
        for t in self._candidates(j, t_min):
            bar, end, gain = self._window(j, t)
            nj = bisect_left(self.pt, end)
            val = gain + f[nj]
            if self.robust_s:                    # worst case; on a tie the higher nominal gain
                val = (min(g + f[k] for g, k in self._shifted(j, t, self.robust_s)), val)
            else:
                val = (val, 0.0)
            if val[0] > best[0] + 1e-9 or (abs(val[0] - best[0]) <= 1e-9 and val[1] > best[1] + 1e-9):
                best, arg = val, (t, bar, end, gain, nj)
        return best[0], arg

    def solve(self) -> Result:
        n = len(self.pt)
        f = [0.0] * (n + 1)
        choice = [None] * (n + 1)
        for j in range(n - 1, self.j0 - 1, -1):
            f[j], choice[j] = self._solve_state(j, f)
        if self.extra > 0.0:                     # the start state holds a bar of its own
            self._start = True
            try:
                c = self._solve_state(self.j0, f)[1]
            finally:
                self._start = False
        else:
            c = choice[self.j0]
        acts = []
        while c is not None:
            t, bar, end, gain, nj = c
            if gain > 0:
                acts.append(Activation(t, end, bar, gain, self.kind_at(t)))
            c = choice[nj]
        # nominal (presses on time)
        return Result(self.base, self.base + self.running + sum(x.gain for x in acts), acts, self.running)
