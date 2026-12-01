"""Screen recording -> Chart (the core of `festival_od.video extract` and of the one-command pipeline)."""
from __future__ import annotations

import json
from typing import Callable, Optional, Tuple

import numpy as np

from .signals import VideoConfig, detect_events, build_chart, detect_beat_lines, fit_beat_grid


def fmt_video_time(sec: float) -> str:
    m, s = divmod(sec, 60)
    return f"{int(m)}:{s:05.2f}"


def extract_chart(video: str, cfg: VideoConfig, bpm="auto", tempo_map_file: Optional[str] = None,
                  timesig: Tuple[int, int] = (4, 4), start: float = 0.0, end: Optional[float] = None,
                  song_start: Optional[float] = None, log: Callable[[str], None] = print):
    """Returns (chart, events, stats, times, colors). Raises ValueError with a readable message on failure."""
    from .capture import read_colors
    log("Reading video ...")
    times, colors, wide = read_colors(video, cfg, start, end)
    fps = 1.0 / max(1e-9, (times[-1] - times[0]) / (len(times) - 1))
    log(f"{len(times)} frames, {fps:.1f} fps")
    if fps < 50:
        log("WARNING: recorded below 50 fps. A note head is on the scan line for only ~0.06 s (1-2 frames at "
            "30 fps), so notes get missed or mistimed. Record at 60 fps.")
    grid = fit_beat_grid(detect_beat_lines(times, colors, cfg))
    events, stats = detect_events(times, colors, cfg, wide, grid)
    for st in stats:
        log("  lane {lane}: {pulses} pulses  noise {noise_sigma}  thresholds {hi}/{lo}  peak {peak}  "
            "typical note {ref}".format(**st))
    if grid:
        log(f"Beat grid: {grid['lines']} line candidates, {grid['on_grid'] * 100:.0f}% on the grid, "
            f"period {grid['period']:.4f} s = {grid['bpm']:.2f} BPM (covers {grid['distinct']} different beats)")
    else:
        log("Beat grid: too few beat lines found (they may be too faint at this scan row)")
    if not events:
        raise ValueError("No notes detected. Check the scan line / lane x-ranges with the 'frame' command.")
    if tempo_map_file:
        with open(tempo_map_file, encoding="utf-8") as fh:
            tempo_map = [tuple(x) for x in json.load(fh)]
    elif str(bpm).lower() == "auto":
        if not grid:
            raise ValueError("--bpm auto needs a beat grid, which could not be found. Pass the BPM explicitly.")
        log(f"Using tempo {grid['bpm']:.2f} BPM from the beat lines")
        tempo_map = [(0.0, grid["bpm"])]
    else:
        tempo_map = [(0.0, float(bpm))]
    chart = build_chart(events, tempo_map, timesig, cfg, song_start)
    n_single = sum(max(1, len(n.lanes)) for n in chart.notes)
    chords = sum(len(n.lanes) > 1 for n in chart.notes)
    n_od = sum(1 for e in events if e.white >= cfg.od_whiteness)
    log(f"Notes: {n_single} ({len(chart.notes)} onsets, {chords} chords)  holds: "
        f"{sum(1 for n in chart.notes if n.length > 0)}  glowing pulses: {n_od}  phrases: {len(chart.phrases)}")
    hist, _ = np.histogram([e.white for e in events], bins=10, range=(0, 1))
    log(f"Whiteness histogram (0.0-1.0 in steps of 0.1; glow threshold {cfg.od_whiteness}): {hist.tolist()}")
    for i, ph in enumerate(getattr(chart, "phrase_info", []), 1):
        log(f"  phrase {i:2d}: video {fmt_video_time(ph['start_s'])} - {fmt_video_time(ph['end_s'])}  "
            f"({ph['notes']} glowing notes)")
    return chart, events, stats, times, colors
