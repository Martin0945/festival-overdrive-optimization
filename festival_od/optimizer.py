"""Optimal Overdrive activation via dynamic programming.

Assumes a perfect run (no misses), so the streak multiplier of every note is fixed
in advance. A note's gain from Overdrive is then (factor-1) * its normal value, and the
problem reduces to choosing activation windows that cover as much value as possible.

State: j = index of the first Overdrive phrase not yet consumed (bar is empty before j).
Move : wait, collect phrases, activate at time t -> window [t, end) (phrases completed
       inside the window extend it), continue from the first phrase after `end`.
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


@dataclass
class Result:
    base_score: float
    optimal_score: float
    greedy_score: float
    activations: List[Activation]


class Optimizer:
    def __init__(self, chart: Chart, rules: Rules, horizon_beats: Optional[float] = None):
        self.chart, self.r = chart, rules
        self.pt = chart.phrase_completions()
        self.onsets = [n.beat for n in chart.notes]
        self.L = rules.full_bar_beats
        self.horizon = horizon_beats
        self.k = max(1, ceil(rules.min_activation / rules.phrase_fill - 1e-9))
        self._build_events()

    # --- base scoring (perfect play) ---
    def _build_events(self):
        r, ev = self.r, []
        streak = 0
        for n in self.chart.notes:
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
    def _bar(self, j: int, t: float) -> float:
        c = bisect_right(self.pt, t)
        return min(self.r.max_bar, (c - j) * self.r.phrase_fill)

    def _end(self, t: float, bar: float) -> float:
        """End beat of a window started at t with the given bar (with extensions)."""
        L, cap, fill = self.L, self.r.max_bar, self.r.phrase_fill
        end = t + bar * L
        i = bisect_right(self.pt, t)
        while i < len(self.pt) and self.pt[i] < end:
            s = self.pt[i]
            end = s + min(end - s + fill * L, cap * L)
            i += 1
        return end

    def _window(self, j: int, t: float):
        bar = self._bar(j, t)
        end = self._end(t, bar)
        gain = (self.r.overdrive_factor - 1.0) * self._range(t, end)
        return bar, end, gain

    def _t_min(self, j: int) -> Optional[float]:
        idx = j + self.k - 1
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
        return sorted(cands)

    # --- solvers ---
    def solve(self) -> Result:
        n = len(self.pt)
        f = [0.0] * (n + 1)
        choice = [None] * (n + 1)
        for j in range(n - 1, -1, -1):
            t_min = self._t_min(j)
            if t_min is None:
                continue
            best, arg = 0.0, None
            for t in self._candidates(j, t_min):
                bar, end, gain = self._window(j, t)
                nj = bisect_left(self.pt, end)
                val = gain + f[nj]
                if val > best + 1e-12:
                    best, arg = val, (t, bar, end, gain, nj)
            f[j], choice[j] = best, arg
        acts, j = [], 0
        while j < n and choice[j] is not None:
            t, bar, end, gain, nj = choice[j]
            if gain > 0:
                acts.append(Activation(t, end, bar, gain))
            j = nj
        return Result(self.base, self.base + f[0], self._greedy(), acts)

    def _greedy(self) -> float:
        """Baseline: activate as soon as the minimum bar is reached."""
        total, j = 0.0, 0
        while True:
            t_min = self._t_min(j)
            if t_min is None:
                return self.base + total
            _, end, gain = self._window(j, t_min)
            total += gain
            j = bisect_left(self.pt, end)
