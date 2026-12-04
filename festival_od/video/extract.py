"""Screen recording -> Chart (the core of `festival_od.video extract` and of the one-command pipeline)."""
from __future__ import annotations

import json
from typing import Callable, Optional, Tuple

import numpy as np

from .signals import (VideoConfig, detect_events, build_chart, detect_beat_lines, fit_beat_grid, fit_tempo_map,
                      song_states, tempo_drift)


def fmt_video_time(sec: float) -> str:
    m, s = divmod(sec, 60)
    return f"{int(m)}:{s:05.2f}"


def extract_chart(video: str, cfg: VideoConfig, bpm="auto", tempo_map_file: Optional[str] = None,
                  timesig: Tuple[int, int] = (4, 4), start: float = 0.0, end: Optional[float] = None,
                  song_start: Optional[float] = None, log: Callable[[str], None] = print):
    """Returns (chart, events, stats, times, colors). Raises ValueError with a readable message on failure."""
    from .capture import read_colors
    log("Reading video ...")
    times, colors, wide, state = read_colors(video, cfg, start, end)
    fps = 1.0 / max(1e-9, (times[-1] - times[0]) / (len(times) - 1))
    log(f"{len(times)} frames, {fps:.1f} fps")
    if video.lower().endswith(".fcap"):
        # a live capture gets every frame the game draws: 49 fps in game still gave the same chart as the video
        if fps < 40:
            log("WARNING: captured below 40 fps (the game drew fewer frames, or the capture fell behind). Notes "
                "may be missed or mistimed: lower the game's graphics settings or close other programs.")
    elif fps < 50:
        log("WARNING: recorded below 50 fps. A note head is on the scan line for only ~0.06 s (1-2 frames at "
            "30 fps), so notes get missed or mistimed. Record at 60 fps.")
    all_t, bar = times, state[:, 2]
    song = song_states(times, state, cfg)
    if cfg.ring_x and song["segments"]:
        log_states(song, log)
        times, colors, wide = times[song["play"]], colors[song["play"]], wide[song["play"]]
    elif cfg.ring_x:
        log("WARNING: the highway (coloured rings at the hit line) was not found; analysing the whole video. "
            "Check ring_y / ring_x in video_config.json, or trim the video to the song.")
        song = None
    else:
        song = None
    beat_lines = detect_beat_lines(times, colors, cfg)
    grid = fit_beat_grid(beat_lines)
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
        drift = tempo_drift(beat_lines, grid)
        tempo_map = fit_tempo_map(beat_lines, grid) if drift else None
        if tempo_map and len(tempo_map) > 1:
            log("Tempo changes, using a tempo map from the beat lines: " + ", ".join(
                f"{fmt_video_time(t)} {b:.1f} BPM" for t, b in tempo_map))
        else:
            tempo_map = [(0.0, grid["bpm"])]
            log(f"Using tempo {grid['bpm']:.2f} BPM from the beat lines")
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
    info = getattr(chart, "phrase_info", [])
    bar_ok = bool(np.any(bar > 0.05))
    lost = []
    for i, ph in enumerate(info, 1):
        note = ""
        if bar_ok:
            a, b, ok = phrase_bar(all_t, bar, ph["end_s"])
            note = f"  Overdrive bar {a * 100:.0f}% -> {b * 100:.0f}%"
            if ok is False:
                note += "  NOT COMPLETED"
                lost.append(i)
            elif ok is None:
                note += " (full, cannot check)"
        log(f"  phrase {i:2d}: video {fmt_video_time(ph['start_s'])} - {fmt_video_time(ph['end_s'])}  "
            f"({ph['notes']} glowing notes){note}")
    chart.warnings = check_pauses(song, events, cfg, log) if song else []

    def warn(msg):
        chart.warnings.append(msg)
        log(msg)
    if len(tempo_map) > 1:
        chart.tempo_note = ("Tempo map from the beat lines: "
                            + ", ".join(f"{fmt_video_time(t)} {b:.1f} BPM" for t, b in tempo_map))
    elif grid and not tempo_map_file:
        drift = tempo_drift(beat_lines, grid)
        if drift:
            warn(tempo_warning(drift, grid["bpm"]))
    if lost:
        warn(f"WARNING: phrase {', '.join(map(str, lost))} did not fill the Overdrive bar - a glowing note was missed, "
             f"so the phrase is shorter than in the game (or missing). The plan is probably wrong: record the song "
             f"again and complete every phrase.")
    chart.song_states = song
    return chart, events, stats, times, colors


def tempo_warning(drift, bpm: float) -> str:
    """Deviating windows from tempo_drift -> one warning with merged video time ranges and their local BPM."""
    spans = []
    for a, b, local, _ in drift:
        if spans and a <= spans[-1][1]:
            a0, b0, lo, hi = spans[-1]
            spans[-1] = (a0, max(b0, b), min(lo, local), max(hi, local))
        else:
            spans.append((a, b, local, local))
    where = ", ".join(f"{fmt_video_time(a)}-{fmt_video_time(b)} ({lo:.0f}"
                      + (f"-{hi:.0f}" if round(hi) != round(lo) else "") + " BPM)" for a, b, lo, hi in spans)
    return (f"WARNING: the tempo is not constant: {bpm:.1f} BPM overall, but the beat lines in video {where} follow "
            f"another tempo. Overdrive lasts 32 beats, so its length in seconds is off there and the plan may be "
            f"inaccurate (--bpm auto fits a tempo map instead).")


def phrase_bar(t, bar, end_s, before_s=0.4, after_s=(0.2, 1.5)):
    """Overdrive bar fill just before the last glowing note reaches the scan line and the highest fill shortly
    after it is played. -> (before, after, ok): ok False = no +25 % jump (phrase lost), None = bar was full."""
    pre = bar[(t >= end_s - before_s - 0.2) & (t <= end_s - before_s) & (bar >= 0)]
    post = bar[(t >= end_s + after_s[0]) & (t <= end_s + after_s[1]) & (bar >= 0)]
    if not len(pre) or not len(post):
        return 0.0, 0.0, None
    a, b = float(np.median(pre)), float(post.max())
    if a >= 0.9:
        return a, b, None
    return a, b, b - a >= 0.1


def log_states(st, log):
    s0, s1 = st["song"]
    log(f"Song on screen: video {fmt_video_time(s0)} - {fmt_video_time(s1)} (lobby, intro and results are ignored)")
    for a, b in st["breaks"]:
        log(f"  break in the song: {fmt_video_time(a)} - {fmt_video_time(b)} ({b - a:.1f} s, highway hidden)")
    for a, b in st["pauses"]:
        log(f"  player pause (Esc): {fmt_video_time(a)} - {fmt_video_time(b)} ({b - a:.1f} s)")


def check_pauses(st, events, cfg, log, near_s: float = 1.0):
    """The song keeps running under the pause menu, so notes there cannot be seen and the player cannot hit them
    (a phrase there would be lost). A pause with no notes close to it is harmless. -> list of warnings."""
    out = []
    ts = np.array([e.time for e in events])
    for a, b in st["pauses"]:
        before = ts[ts < a]
        after = ts[ts > b]
        gap_b = a - before[-1] if len(before) else 1e9
        gap_a = after[0] - b if len(after) else 1e9
        if not len(after):
            log(f"  pause at {fmt_video_time(a)}: no notes after it (the song was left or the recording ends) - OK")
        elif min(gap_b, gap_a) < near_s:
            msg = (f"WARNING: player pause at {fmt_video_time(a)} ({b - a:.1f} s) with notes {gap_b:.1f} s before / "
                   f"{gap_a:.1f} s after it. The song keeps running under the menu, so notes there may be missing "
                   f"and a phrase may have been lost. Record the song again without pausing.")
            out.append(msg)
            log(msg)
        else:
            log(f"  pause at {fmt_video_time(a)}: no notes within {near_s:.0f} s ({gap_b:.1f} s before, "
                f"{gap_a:.1f} s after) - OK")
    return out
