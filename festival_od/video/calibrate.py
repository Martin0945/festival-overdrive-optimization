"""Fit the scoring model (points per note, points per beat of hold) from scores read off the video.

You pause the recording at several moments (between notes), note the video time and the score
shown in the game; this solves  score(T) = a * sum(mult_i) + b * sum(mult_i * hold_beats_i)
over all notes already played at time T, by least squares.
"""
from __future__ import annotations

import csv
from typing import List, Tuple

import numpy as np


def load_events(path: str):
    with open(path, newline="") as f:
        return [(float(r["time_s"]), int(r["lane"]), float(r["length_s"])) for r in csv.DictReader(f)]


def load_samples(path: str) -> List[Tuple[float, float]]:
    out = []
    with open(path, newline="") as f:
        for row in csv.reader(f):
            try:
                out.append((float(row[0]), float(str(row[1]).replace(",", "").replace(" ", ""))))
            except (ValueError, IndexError):
                continue                                   # header or blank line
    return sorted(out)


def group_notes(events, chord_tol: float = 0.03):
    ev = sorted(events)
    notes, cur = [], [ev[0]]
    for e in ev[1:]:
        if e[0] - cur[0][0] <= chord_tol:
            cur.append(e)
        else:
            notes.append((cur[0][0], max(x[2] for x in cur), len({x[1] for x in cur})))
            cur = [e]
    notes.append((cur[0][0], max(x[2] for x in cur), len({x[1] for x in cur})))
    return notes


def fit_score_model(notes, samples, bpm: float, lag: float = 0.2, max_mult: int = 6, streak: int = 10):
    rows = []
    for T, S in samples:
        a = b = 0.0
        n = 0
        played = 0
        for t, length, *rest in notes:
            if t + lag > T:
                break
            size = rest[0] if rest else 1          # chord: every note scores and counts for the streak
            m = min(max_mult, 1 + played // streak)
            played += size
            a += m * size
            b += m * size * min(length, max(0.0, T - lag - t)) * bpm / 60.0
            n += size
        rows.append((a, b, S, n))
    X = np.array([[r[0], r[1]] for r in rows])
    y = np.array([r[2] for r in rows])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    only_a = float((X[:, 0] @ y) / (X[:, 0] @ X[:, 0]))
    pred = X @ coef
    return dict(note_value=float(coef[0]), beat_value=float(coef[1]), note_value_if_no_hold_points=only_a,
                rows=[dict(time=s[0], score=s[1], predicted=float(p), notes_played=r[3])
                      for s, r, p in zip(samples, rows, pred)],
                max_rel_error=float(np.max(np.abs(pred - y) / y)))
