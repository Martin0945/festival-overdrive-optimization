"""Diagnostics: signal plot and event table."""
from __future__ import annotations

import numpy as np

from .signals import VideoConfig, lane_signal


def plot_signals(times, colors, events, stats, cfg: VideoConfig, path: str,
                 t0: float, length: float = 10.0) -> None:
    import cv2
    sig = lane_signal(colors)
    t = np.asarray(times)
    n_lanes = sig.shape[1]
    W, rowh = 1800, 140
    img = np.full((rowh * n_lanes + 30, W, 3), 25, np.uint8)
    ymax = max(60.0, float(np.percentile(sig, 99.8)))
    x_of = lambda tt: int(50 + (tt - t0) / length * (W - 70))
    for l in range(n_lanes):
        base = 30 + rowh * (l + 1) - 10
        yv = lambda v: int(base - min(v, ymax) / ymax * (rowh - 25))
        cv2.putText(img, f"lane {l}", (2, base - 60), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1)
        st = stats[l]
        for thr, col in ((st["hi"], (0, 200, 255)), (st["lo"], (120, 120, 120))):
            cv2.line(img, (50, yv(thr)), (W - 20, yv(thr)), col, 1)
        m = (t >= t0) & (t <= t0 + length)
        pts = np.array([[x_of(a), yv(b)] for a, b in zip(t[m], sig[m, l])], np.int32)
        if len(pts) > 1:
            cv2.polylines(img, [pts], False, (255, 255, 255), 1)
        for e in events:
            if e.lane == l and t0 <= e.time <= t0 + length:
                col = (0, 255, 255) if e.white >= cfg.od_whiteness else (0, 200, 0)
                x1, x2 = x_of(e.time), x_of(e.time + max(e.length_s, 0.02))
                cv2.rectangle(img, (x1, base - rowh + 30), (max(x2, x1 + 2), base - rowh + 38), col, -1)
                cv2.putText(img, f"{e.white:.2f}", (x1, base - rowh + 52), cv2.FONT_HERSHEY_SIMPLEX, 0.38, col, 1)
    for k in range(int(length) + 1):
        x = x_of(t0 + k)
        cv2.putText(img, f"{t0 + k:.0f}s", (x, img.shape[0] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (180, 180, 180), 1)
    cv2.imwrite(path, img)


def dump_events(events, cfg: VideoConfig, path: str) -> None:
    with open(path, "w") as f:
        f.write("time_s,lane,length_s,whiteness,glow,pulse_s,peak,lift\n")
        for e in events:
            f.write(f"{e.time:.3f},{e.lane},{e.length_s:.3f},{e.white:.2f},{int(e.white >= cfg.od_whiteness)},"
                    f"{e.fall - e.time:.3f},{e.peak:.0f},{int(e.lift)}\n")


def phrase_image(video: str, cfg: VideoConfig, chart, events, path: str, margin_s: float = 1.2,
                 px_per_frame: int = 4) -> int:
    """'Time image' of every Overdrive phrase: the scan row of each frame stacked over time (time runs UP, like the
    highway), with a dot per detected note (white = glowing, grey = normal) and red lines at the phrase ends.
    Count the white notes between the red lines and compare with the game. Returns the number of panels."""
    import cv2
    info = getattr(chart, "phrase_info", [])
    if not info:
        return 0
    wins = [(p["start_s"] - margin_s, p["end_s"] + margin_s) for p in info]
    x0 = max(0, cfg.lanes[0][0] - 60)
    x1 = cfg.lanes[-1][1] + 60
    y0 = max(0, cfg.scan_y - cfg.scan_thickness // 2)
    cap = cv2.VideoCapture(video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 60.0
    rows = {}                       # video time (same clock as capture.read_colors) -> scan row
    while True:
        ok = cap.grab()
        if not ok:
            break
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        if any(a <= t <= b for a, b in wins):
            ok, f = cap.retrieve()
            if ok:
                rows[t] = f[y0:y0 + cfg.scan_thickness, x0:x1].mean(axis=0).astype(np.uint8)
    cap.release()
    panels = []
    for n, ((a, b), p) in enumerate(zip(wins, info), 1):
        ks = [k for k in sorted(rows) if a <= k <= b]
        if not ks:
            continue
        img = np.stack([rows[k] for k in ks])[::-1]
        h = len(ks) * px_per_frame
        img = cv2.resize(img, (img.shape[1], h), interpolation=cv2.INTER_NEAREST)
        img = np.hstack([np.zeros((h, 40, 3), np.uint8), img])
        y_of = lambda t: int(h - (t - ks[0]) * fps * px_per_frame)
        for e in events:
            if a <= e.time <= b:
                cv2.circle(img, (20, y_of(e.time)), 6,
                           (255, 255, 255) if e.white >= cfg.od_whiteness else (90, 90, 90), -1)
        for t in (p["start_s"], p["end_s"]):
            cv2.line(img, (0, y_of(t)), (img.shape[1], y_of(t)), (0, 0, 255), 1)
        cv2.putText(img, f"{n}: {p['notes']}", (4, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        panels.append(img)
    if not panels:
        return 0
    hmax = max(p.shape[0] for p in panels)
    w = panels[0].shape[1]
    cols = [np.vstack([np.zeros((hmax - p.shape[0], w, 3), np.uint8), p]) for p in panels]
    sep = np.full((hmax, 6, 3), 80, np.uint8)
    per_row = 6
    rows_img = []
    for k in range(0, len(cols), per_row):
        chunk = cols[k:k + per_row]
        chunk += [np.zeros_like(cols[0])] * (per_row - len(chunk))
        rows_img.append(np.hstack([x for c in chunk for x in (c, sep)]))
    cv2.imwrite(path, np.vstack([x for r in rows_img for x in (r, np.full((10, r.shape[1], 3), 80, np.uint8))]))
    return len(panels)
