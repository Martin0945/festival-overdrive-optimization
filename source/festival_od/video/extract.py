"""Screen recording -> Chart (the core of `festival_od.video extract` and of the one-command pipeline)."""
from __future__ import annotations

import json
import os
from types import SimpleNamespace
from typing import Callable, Optional, Tuple

import numpy as np

from .signals import (VideoConfig, detect_events, build_chart, detect_beat_lines, fit_beat_grid, fit_tempo_map,
                      song_states, tempo_drift)


def fmt_video_time(sec: float) -> str:
    m, s = divmod(sec, 60)
    return f"{int(m)}:{s:05.2f}"


def extract_chart(video: str, cfg: VideoConfig, bpm="auto", tempo_map_file: Optional[str] = None,
                  timesig: Tuple[int, int] = (4, 4), start: float = 0.0, end: Optional[float] = None,
                  song_start: Optional[float] = None, log: Callable[[str], None] = print, merge=()):
    """Returns (chart, events, stats, times, colors). Raises ValueError with a readable message on failure.
    `merge` = other recordings of the same song (see chart_of)."""
    take = read_take(video, cfg, start, end, log)
    chart = chart_of(take, cfg, bpm, tempo_map_file, timesig, song_start, log, merge)
    return chart, take.events, take.stats, take.times, take.colors


def read_take(video: str, cfg: VideoConfig, start: float = 0.0, end: Optional[float] = None,
              log: Callable[[str], None] = print):
    """One recording up to its notes -> namespace(video, times, colors [highway frames only], all_t, bar [every
    frame], song, beat_lines, grid, events, stats, phrases [as this take shows them, see phrases_of]).
    Raises ValueError when no notes are found."""
    from .capture import read_colors
    log("Reading video ...")
    lanes: list = []
    times, colors, wide, state, prof = read_colors(video, cfg, start, end, lanes=lanes)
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
        times, colors, wide, prof = (x[song["play"]] for x in (times, colors, wide, prof))
    elif cfg.ring_x:
        log("WARNING: the highway (coloured rings at the hit line) was not found; analysing the whole video. "
            "Check ring_y / ring_x in video_config.json, or trim the video to the song.")
        song = None
    else:
        song = None
    beat_lines = detect_beat_lines(times, colors, cfg)
    grid = fit_beat_grid(beat_lines)
    events, stats = detect_events(times, colors, cfg, wide, grid, prof)
    for st in stats:
        log("  lane {lane}: {pulses} pulses  noise {noise_sigma}  thresholds {hi}/{lo}  peak {peak}  "
            "typical note {ref}".format(**st))
    added = None                                 # notes the highway added; None = the take has no highway columns
    if lanes and lanes[0] is not None and events:     # the take keeps the whole highway: notes the scan row merged
        from .highway import lane_heads, lane_lifts, add_heads
        heads, speed = lane_heads(*lanes[0], cfg)
        lifts = lane_lifts(*lanes[0], cfg, speed, heads)
        if abs(speed - 1) > 0.05:
            log(f"Highway: track speed {speed:.2f}")
        n = len(events)
        events = add_heads(events, heads, times, lifts=lifts, log=log)
        added = len(events) - n
    if grid:
        log(f"Beat grid: {grid['lines']} line candidates, {grid['on_grid'] * 100:.0f}% on the grid, "
            f"period {grid['period']:.4f} s = {grid['bpm']:.2f} BPM (covers {grid['distinct']} different beats)")
    else:
        log("Beat grid: too few beat lines found (they may be too faint at this scan row)")
    if not events:
        raise ValueError("No notes detected. Check the scan line / lane x-ranges with the 'frame' command.")
    take = SimpleNamespace(video=video, times=times, colors=colors, all_t=all_t, bar=bar, song=song,
                           beat_lines=beat_lines, grid=grid, events=events, stats=stats, highway=bool(lanes),
                           highway_added=added)
    take.phrases = phrases_of(take, cfg)
    return take


def phrases_of(take, cfg: VideoConfig):
    """The phrases the take's notes show (build_chart's phrase_info), each with its Overdrive bar check
    `bar` = (fill before, fill after, ok) from phrase_bar, or None when the bar is not on screen."""
    info = build_chart(take.events, [(0.0, 120.0)], cfg=cfg).phrase_info
    bar_ok = bool(np.any(take.bar > 0.05))
    for ph in info:
        ph["bar"] = phrase_bar(take.all_t, take.bar, ph["end_s"]) if bar_ok else None
    return info


def chart_of(take, cfg: VideoConfig, bpm="auto", tempo_map_file: Optional[str] = None,
             timesig: Tuple[int, int] = (4, 4), song_start: Optional[float] = None,
             log: Callable[[str], None] = print, merge=()):
    """Take (read_take) -> Chart with `warnings`, `song_states`, `lost` (numbers of the phrases not completed) and
    `borrowed` (names of the other takes a phrase was taken from).

    `merge` = other takes of the same song, as recordings (paths) or read takes: a phrase broken in this take is
    taken from a take where it is whole (merge.py). A phrase counts as lost only when the Overdrive bar failed to
    jump after it in every take that shows it in this length."""
    from .merge import merge_glow
    ids = lambda ph: frozenset(id(e) for e in ph["events"])
    events, grid, beat_lines, song = take.events, take.grid, take.beat_lines, take.song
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
    own = [(ids(p), p) for p in take.phrases]             # the phrases as this take alone shows them
    others = []                                           # (name, [(the phrase as a set of this take's notes, phrase)])
    for m in merge:
        name = os.path.basename(m if isinstance(m, str) else m.video)
        if getattr(take, "highway", False) and isinstance(m, str) and m.lower().endswith(".fcap"):
            from .source import has_highway
            if not has_highway(m):          # known from its header: not read at all (~1.5 min a take)
                log(f"Other take {name}: not used, it has no highway columns (this take has)")
                continue
        try:
            other = read_take(m, cfg, log=lambda msg: None) if isinstance(m, str) else m
        except (OSError, ValueError) as err:
            log(f"Other take {name}: not used ({err})")
            continue
        if getattr(take, "highway", False) and not getattr(other, "highway", False):
            # read from the scan row alone it merged close notes, its glow made false phrases (Imperial March: 14
            # phrases, 6 lost, against 8 whole ones from the highway take)
            log(f"Other take {name}: not used, it has no highway columns (this take has)")
            continue
        spans, fit = merge_glow(events, other.events, other.phrases)
        if spans is None:
            log(f"Other take {name}: not used, only {fit * 100:.0f}% of the notes fit (another song or difficulty?)")
        else:
            log(f"Other take {name}: {fit * 100:.0f}% of the notes fit, {len(other.phrases)} phrases")
            others.append((name, list(zip(spans, other.phrases))))
    chart = build_chart(events, tempo_map, timesig, cfg, song_start)
    n_single = sum(max(1, len(n.lanes)) for n in chart.notes)
    chords = sum(len(n.lanes) > 1 for n in chart.notes)
    n_od = sum(1 for e in events if e.white >= cfg.od_whiteness)
    log(f"Notes: {n_single} ({len(chart.notes)} onsets, {chords} chords)  holds: "
        f"{sum(1 for n in chart.notes if n.length > 0)}  glowing pulses: {n_od}  phrases: {len(chart.phrases)}")
    hist, _ = np.histogram([e.white for e in events], bins=10, range=(0, 1))
    log(f"Whiteness histogram (0.0-1.0 in steps of 0.1; glow threshold {cfg.od_whiteness}): {hist.tolist()}")
    lost, borrowed = [], []
    for i, ph in enumerate(chart.phrase_info, 1):
        # every take that shows the phrase in this length, this take first
        span = ids(ph)
        shown = [("", p) for s, p in own if s == span]
        shown += [(name, p) for name, phrases in others for s, p in phrases if s == span]
        note = ""
        if shown:
            name, p = next((x for x in shown if x[1]["bar"] and x[1]["bar"][2]), shown[0])
            if name:
                here = sum(q["notes"] for s, q in own if s <= span)
                note += (f"  completed in {name}" if shown[0][0] == "" else
                         f"  taken from {name} (this take had {here} glowing notes)")
                if name not in borrowed:
                    borrowed.append(name)
            if p["bar"]:
                a, b, ok = p["bar"]
                note += f"  Overdrive bar {a * 100:.0f}% -> {b * 100:.0f}%"
                if ok is None:
                    note += " (full, cannot check)"
            if all(q["bar"] and q["bar"][2] is False for _, q in shown):
                note += "  NOT COMPLETED"
                lost.append(i)
        else:                                             # pieced together from takes that all broke it
            note = "  NOT COMPLETED in any take"
            lost.append(i)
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
        warn(f"WARNING: phrase {', '.join(map(str, lost))} did not fill the Overdrive bar"
             f"{' in any take' if others else ''} - a glowing note was missed, so the phrase is shorter than in the "
             f"game (or missing). The plan is probably wrong: record the song again and complete every phrase.")
    chart.song_states, chart.lost, chart.borrowed = song, lost, borrowed
    return chart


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
