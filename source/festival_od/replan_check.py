"""Re-planning check: the Python plans for the same song states as FestivalOD.exe --replan-test (app/Replan.cs).

  python -m festival_od.replan_check SONG_FOLDER_OR_OVERLAY_JSON [--states N]     -> one JSON line per plan
  python -m festival_od.replan_check --compare PY.txt CS.txt                      -> the differences

The plans come from the `chart` section of overlay*.json (written since v0.10). The states come from a small LCG that
Replan.cs has too, so both sides plan the same states: now (s on the overlay clock = from the first note), bar,
streak, lost phrases, a running activation."""
import argparse
import json
import math
import os
import sys

from .__main__ import chart_from_section, overlay_activations
from .optimizer import Optimizer, State, _beat_of


class Lcg:
    """x = (x * 1103515245 + 12345) mod 2^31, u = x / 2^31 (Replan.cs: Replan.Lcg)."""
    def __init__(self, seed):
        self.x = seed & 0x7FFFFFFF

    def u(self):
        self.x = (self.x * 1103515245 + 12345) & 0x7FFFFFFF
        return self.x / 2147483648.0


def random_states(n, last_s, phrases, seed=1):
    """[(now s, bar, streak, lost phrase indices, active until s or nan)] - the same as Replan.RandomStates."""
    g, out = Lcg(seed), []
    for _ in range(n):
        now = g.u() * last_s
        u = g.u()
        streak = 0 if u < 0.3 else int(math.floor(u * 200))
        u = g.u()
        bar = 0.0 if u < 0.4 else math.floor((u - 0.4) * 12.5) * 0.25 if u < 0.8 else math.floor(u * 100) / 100
        lost = [p for p in range(phrases) if g.u() < 0.15]
        u, w = g.u(), g.u()
        active = now + w * 10.0 if u < 0.25 else float("nan")
        out.append((now, bar, streak, lost, active))
    return out


def plan_lines(path, n_states, seed=1):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if "chart" not in data:
        return [json.dumps(dict(file=os.path.basename(path), error="no chart section"))]
    sec = data["chart"]
    chart, rules, horizon, safe, robust_s = chart_from_section(sec)
    t0 = sec["t0"]
    name = os.path.basename(path)

    def line(i, st, state):
        opt = Optimizer(chart, rules, horizon, safe, robust_s, state=state)
        res = opt.solve()
        acts = overlay_activations(chart, rules, res, opt, safe)
        return json.dumps(dict(file=name, i=i, state=st, score=res.optimal_score, base=res.base_score,
                               running=res.running_gain, acts=acts))

    out = [line(-1, None, None)]
    flawless = json.loads(out[0])["acts"]
    if flawless != data.get("activations"):
        print(f"NOTE: {name}: the plan from the chart section differs from its activations", file=sys.stderr)
    last_s = chart.seconds_at(chart.notes[-1].beat) - t0
    for i, (now, bar, streak, lost, active) in enumerate(random_states(n_states, last_s, len(chart.phrases), seed)):
        state = State(beat=_beat_of(chart, t0 + now), bar=bar, streak=streak, lost=frozenset(lost),
                      active_until=None if math.isnan(active) else _beat_of(chart, t0 + active))
        out.append(line(i, [now, bar, streak, lost, None if math.isnan(active) else active], state))
    return out


def plan_files(path):
    if os.path.isdir(path):
        return [os.path.join(path, f) for f in ("overlay.json", "overlay_safe.json", "overlay_robust.json")
                if os.path.isfile(os.path.join(path, f))]
    return [path]


def compare(a_path, b_path, ms=1.0, points=1.0):
    """Lines of two outputs side by side: activation times within `ms`, scores within `points`."""
    def load(p):
        with open(p, encoding="utf-8-sig") as f:
            return {(d["file"], d["i"]): d for d in (json.loads(x) for x in f if x.strip().startswith("{"))}
    a, b = load(a_path), load(b_path)
    keys = sorted(set(a) & set(b))
    bad, worst_t, worst_s = 0, 0.0, 0.0
    for k in keys:
        x, y = a[k], b[k]
        if "error" in x or "error" in y:
            continue
        ds = max(abs(x[f] - y[f]) for f in ("score", "base", "running"))
        worst_s = max(worst_s, ds)
        why = [f"score {x['score']:.3f} vs {y['score']:.3f}"] if ds > points else []
        if len(x["acts"]) != len(y["acts"]):
            why.append(f"{len(x['acts'])} vs {len(y['acts'])} activations")
        else:
            for p, q in zip(x["acts"], y["acts"]):
                for f in ("target", "lo", "hi", "end", "spb"):
                    worst_t = max(worst_t, abs(p[f] - q[f]))
                    if abs(p[f] - q[f]) * 1000 > ms:
                        why.append(f"{f} {p[f]} vs {q[f]}")
                for f in ("prev", "next", "last"):
                    if (p[f] is None) != (q[f] is None) or p[f] and (abs(p[f][0] - q[f][0]) * 1000 > ms or p[f][1] != q[f][1]):
                        why.append(f"{f} {p[f]} vs {q[f]}")
                if abs(p["gain"] - q["gain"]) > points or bool(p.get("hold")) != bool(q.get("hold")):
                    why.append(f"gain/hold {p['gain']} {p.get('hold')} vs {q['gain']} {q.get('hold')}")
        if why:
            bad += 1
            print(f"{k[0]} state {k[1]} {x['state']}: " + "; ".join(why[:6]))
    print(f"{len(keys)} plans compared ({len(set(a) ^ set(b))} only on one side), {bad} differ; "
          f"max time difference {worst_t * 1000:.3f} ms, max score difference {worst_s:.4f}")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="festival_od.replan_check", description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="*", help="song folders or overlay*.json files")
    ap.add_argument("--states", type=int, default=20)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"))
    a = ap.parse_args(argv)
    if a.compare:
        return compare(*a.compare)
    for p in a.paths:
        for f in plan_files(p):
            for x in plan_lines(f, a.states, a.seed):
                print(x)
    return 0


if __name__ == "__main__":
    sys.exit(main())
