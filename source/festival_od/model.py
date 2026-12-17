"""Data structures: scoring/Overdrive rules and the chart model."""
from __future__ import annotations

import json
from bisect import bisect_left
from dataclasses import dataclass, field, asdict
from typing import List, Tuple

EPS = 1e-6


@dataclass
class Rules:
    """All game rules live here so they can be corrected without touching code.

    NOTE: only max_multiplier (4 lead/drums, 6 bass/vocals) and overdrive_factor (2)
    come from public sources. The rest are PLACEHOLDERS (Rock Band-like defaults) and
    must be verified against in-game scores.
    """
    max_multiplier: int = 6          # 6 for bass/vocals, 4 for lead/drums
    streak_per_level: int = 10       # notes per +1 multiplier (confirmed; independent of difficulty/tempo)
    overdrive_factor: float = 2.0    # Overdrive doubles the multiplier
    note_points: float = 30.0        # base value of one note (from scoring document, unverified)
    sustain_points_per_beat: float = 12.0  # hold tail points per beat (from scoring document, UNVERIFIED); a hold is ONE note for the streak
    sustain_tick_beats: float = 0.25       # resolution used to split sustains
    min_sustain_beats: float = 1.0         # shorter holds give no tail points (from scoring document, unverified)
    phrase_fill: float = 0.25        # bar fraction per completed phrase (confirmed by player)
    min_activation: float = 0.25     # one completed phrase is enough (confirmed by player)
    full_bar_beats: float = 32.0     # full bar = ~32 beats (measured on 4 songs, Tap Vocals)
    max_bar: float = 1.0
    chord_notes_separate: bool = True   # every note of a chord scores and counts for the streak (Beanie: 124 chords+notes = 138 in game)

    @classmethod
    def load(cls, path: str, instrument: str = None) -> "Rules":
        """config.json; its "instruments" section overrides values for one instrument (e.g. "Lead")."""
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        over = (data.get("instruments") or {}).get(instrument or "", {})
        data = {**data, **over}
        return cls(**{k: v for k, v in data.items() if not k.startswith("_") and k != "instruments"})

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2)


@dataclass
class Note:
    beat: float            # onset in quarter-note beats (chords merged into one)
    length: float = 0.0    # sustain length in beats
    lanes: Tuple[int, ...] = ()   # optional lane indices (0-4), kept for MIDI export


@dataclass
class Chart:
    notes: List[Note]
    phrases: List[Tuple[float, float]]            # Overdrive phrases [start, end) in beats
    tempos: List[Tuple[float, float]] = field(default_factory=lambda: [(0.0, 120.0)])
    time_sigs: List[Tuple[float, int, int]] = field(default_factory=lambda: [(0.0, 4, 4)])

    def __post_init__(self):
        self.notes = sorted(self.notes, key=lambda n: n.beat)
        self.phrases = sorted(self.phrases)
        self.tempos = sorted(self.tempos) or [(0.0, 120.0)]
        self.time_sigs = sorted(self.time_sigs) or [(0.0, 4, 4)]

    def phrase_completions(self) -> List[float]:
        """Beat at which each non-empty phrase is completed (its last note)."""
        onsets = [n.beat for n in self.notes]
        out = []
        for s, e in self.phrases:
            lo, hi = bisect_left(onsets, s - EPS), bisect_left(onsets, e - EPS)
            if hi > lo:
                out.append(onsets[hi - 1])
        return out

    def bpm_at(self, beat: float) -> float:
        bpm = self.tempos[0][1]
        for b, x in self.tempos:
            if b <= beat:
                bpm = x
        return bpm

    def seconds_at(self, beat: float) -> float:
        t = 0.0
        for i, (b, bpm) in enumerate(self.tempos):
            if beat <= b:
                break
            nxt = self.tempos[i + 1][0] if i + 1 < len(self.tempos) else float("inf")
            t += (min(beat, nxt) - b) * 60.0 / bpm
        return t

    def measure_at(self, beat: float) -> Tuple[int, float]:
        """(measure number, beat within measure), both 1-based."""
        m = 1
        for i, (b, num, den) in enumerate(self.time_sigs):
            nxt = self.time_sigs[i + 1][0] if i + 1 < len(self.time_sigs) else float("inf")
            blen = num * 4.0 / den
            if beat < nxt - EPS:
                return m + int((beat - b + EPS) // blen), round((beat - b + EPS) % blen - EPS + 1.0, 4)
            m += round((nxt - b) / blen)
        return m, 1.0
