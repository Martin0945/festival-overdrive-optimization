import argparse
import os
import sys

from .model import Rules
from .parsers import load_chart, list_midi_tracks
from .optimizer import Optimizer


def fmt_time(sec):
    cs = round(sec * 100)
    return f"{cs // 6000}:{(cs % 6000) / 100:05.2f}"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="festival_od", description="Optimal Overdrive timing finder")
    ap.add_argument("chart", help=".mid or .chart file")
    ap.add_argument("--track", help="MIDI track name (see --list-tracks)")
    ap.add_argument("--difficulty", default="expert", choices=["easy", "medium", "hard", "expert"])
    ap.add_argument("--rules", default=os.path.join(os.path.dirname(__file__), "config.json"))
    ap.add_argument("--list-tracks", action="store_true")
    ap.add_argument("--overlay", metavar="JSON", help="also write notes + activation windows for overlay.ps1")
    ap.add_argument("--horizon", type=float, default=None,
                    help="limit how far ahead (beats) activation start candidates are searched")
    a = ap.parse_args(argv)

    if a.list_tracks:
        print("\n".join(list_midi_tracks(a.chart)))
        return 0
    rules = Rules.load(a.rules)
    chart = load_chart(a.chart, track=a.track, difficulty=a.difficulty)
    if not chart.notes:
        print("No notes found. Check --track / --difficulty.", file=sys.stderr)
        return 1
    res = Optimizer(chart, rules, a.horizon).solve()

    n_single = sum(max(1, len(n.lanes)) for n in chart.notes)
    chords = sum(len(n.lanes) > 1 for n in chart.notes)
    print(f"Notes: {n_single} ({len(chart.notes)} onsets, {chords} chords)   Overdrive phrases: {len(chart.phrase_completions())}")
    print(f"Base score (no Overdrive): {res.base_score:,.0f}")
    print(f"Greedy activation:         {res.greedy_score:,.0f}")
    print(f"Optimal activation:        {res.optimal_score:,.0f}  "
          f"(+{res.optimal_score - res.base_score:,.0f}, "
          f"+{res.optimal_score - res.greedy_score:,.0f} vs greedy)\n")
    for i, x in enumerate(res.activations, 1):
        m, b = chart.measure_at(x.start)
        m2, b2 = chart.measure_at(x.end)
        s, e = chart.seconds_at(x.start), chart.seconds_at(x.end)
        print(f"{i}. Activate at measure {m}, beat {b:.2f} ({fmt_time(s)})  "
              f"-> ends at measure {m2}, beat {b2:.2f} ({fmt_time(e)})  "
              f"bar {x.bar*100:.0f}%  gain +{x.gain:,.0f}")
    if not res.activations:
        print("No activation is worthwhile / possible in this chart.")
    if a.overlay:
        write_overlay(a.overlay, chart, rules, res, a.horizon)
        print(f"\nWrote {a.overlay} (for overlay.ps1)")
    return 0


def write_overlay(path, chart, rules, res, horizon=None):
    """Times in seconds from the FIRST NOTE. For every activation the interval of start times that give
    the same gain (the overlay aims at its middle, so a reaction error does not cost notes)."""
    import json
    opt = Optimizer(chart, rules, horizon)
    t0 = chart.seconds_at(chart.notes[0].beat)
    sec = lambda b: round(chart.seconds_at(b) - t0, 4)
    beats = [n.beat for n in chart.notes]
    acts = []
    for x in res.activations:
        i = max(k for k, b in enumerate(beats) if b <= x.start + 1e-6)   # last note at/before the start
        nxt = i + 1 if beats[i] < x.start - 1e-6 else i                   # first note inside the window
        prv = nxt - 1
        lo_b = beats[prv] + 1e-3 if prv >= 0 else x.start
        hi_b = beats[nxt] - 1e-3 if nxt < len(beats) else x.start
        ok = []
        steps = 200
        for k in range(steps + 1):
            t = lo_b + (hi_b - lo_b) * k / steps
            gain = (rules.overdrive_factor - 1.0) * opt._range(t, opt._end(t, x.bar))
            if gain >= x.gain - 1.0:
                ok.append(t)
        lo, hi = (min(ok), max(ok)) if ok else (x.start, x.start)
        last = max(k for k, b in enumerate(beats) if b < x.end)
        acts.append(dict(target=sec((lo + hi) / 2), lo=sec(lo), hi=sec(hi), gain=round(x.gain),
                         prev=[sec(beats[prv]), list(chart.notes[prv].lanes)] if prv >= 0 else None,
                         next=[sec(beats[nxt]), list(chart.notes[nxt].lanes)] if nxt < len(beats) else None,
                         last=[sec(beats[last]), list(chart.notes[last].lanes)], end=sec(x.end),
                         spb=round(chart.seconds_at(beats[nxt] if nxt < len(beats) else x.start)
                                   - chart.seconds_at((beats[nxt] if nxt < len(beats) else x.start) - 1.0), 5)))
    data = dict(notes=[[sec(n.beat), list(n.lanes)] for n in chart.notes], activations=acts,
                score_base=round(res.base_score), score_optimal=round(res.optimal_score))
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


if __name__ == "__main__":
    sys.exit(main())
