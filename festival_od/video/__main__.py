import argparse
import json
import sys

from .signals import VideoConfig, detect_events, build_chart, detect_beat_lines, fit_beat_grid
from .midiwriter import write_midi


def _timesig(s):
    a, b = s.split("/")
    return int(a), int(b)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="festival_od.video",
                                 description="Extract a chart (.mid) from a screen recording")
    sub = ap.add_subparsers(dest="cmd", required=True)

    f = sub.add_parser("frame", help="save one frame with a labelled pixel grid (for calibration)")
    f.add_argument("video")
    f.add_argument("--time", type=float, default=30.0, help="seconds into the video")
    f.add_argument("--config", help="also draw the lanes/scan line from this config")
    f.add_argument("--out", default="frame_grid.png")
    f.add_argument("--grid", type=int, default=100)

    e = sub.add_parser("extract", help="video -> .mid")
    e.add_argument("video")
    e.add_argument("--config", required=True, help="video_config.json (scan line, lanes, thresholds)")
    g = e.add_mutually_exclusive_group(required=True)
    g.add_argument("--bpm", help="constant tempo in BPM (beats as the game counts them), or 'auto' to fit "
                                 "it from the beat lines visible in the video")
    g.add_argument("--tempo-map", help='JSON file: [[time_s_in_video, bpm], ...]')
    e.add_argument("--timesig", default="4/4")
    e.add_argument("--start", type=float, default=0.0, help="ignore video before this time (s)")
    e.add_argument("--end", type=float, default=None, help="ignore video after this time (s)")
    e.add_argument("--song-start", type=float, default=None,
                   help="video time (s) of beat 0 (default: the first note)")
    e.add_argument("--out", default="song.mid")
    e.add_argument("--track-name", default="PART GUITAR")
    e.add_argument("--difficulty", default="expert")
    e.add_argument("--dump-signals", help="write per-frame lane signals to this CSV for debugging")
    e.add_argument("--dump-events", help="write every detected note (time, lane, length, whiteness) to CSV")
    e.add_argument("--plot", help="save a PNG plot of the lane signals and detected notes")
    e.add_argument("--plot-start", type=float, default=None, help="plot window start (video seconds)")
    e.add_argument("--plot-len", type=float, default=10.0, help="plot window length (s)")
    k = sub.add_parser("calibrate", help="fit points-per-note / points-per-hold-beat from scores read off the video")
    k.add_argument("events", help="events.csv written by extract --dump-events")
    k.add_argument("samples", help="CSV with lines: video_time_s,score (pause the video between notes)")
    k.add_argument("--bpm", type=float, required=True)
    k.add_argument("--lag", type=float, default=0.2, help="seconds from scan line to the hit line (default 0.2)")
    k.add_argument("--max-multiplier", type=int, default=6)
    a = ap.parse_args(argv)

    if a.cmd == "calibrate":
        from .calibrate import load_events, load_samples, group_notes, fit_score_model
        notes = group_notes(load_events(a.events))
        samples = load_samples(a.samples)
        if len(samples) < 3:
            print("Need at least 3 (time, score) samples; 6+ is better.", file=sys.stderr)
            return 1
        r = fit_score_model(notes, samples, a.bpm, a.lag, a.max_multiplier)
        print(f"Points per note (at 1x):        {r['note_value']:.2f}")
        print(f"Points per beat of hold (at 1x): {r['beat_value']:.2f}")
        print(f"(if holds gave nothing: {r['note_value_if_no_hold_points']:.2f} per note)")
        print(f"Largest relative error of the fit: {r['max_rel_error'] * 100:.1f}%")
        for row in r["rows"]:
            print(f"  t={row['time']:7.2f}s  game {row['score']:>9,.0f}  model {row['predicted']:>9,.0f}  "
                  f"notes played by program: {row['notes_played']}")
        print("A large error means the program misses notes or the streak schedule differs; "
              "put note_points / sustain_points_per_beat from this fit into config.json.")
        return 0

    if a.cmd == "frame":
        from .capture import save_frame
        cfg = VideoConfig.load(a.config) if a.config else None
        w, h = save_frame(a.video, a.out, a.time, cfg, a.grid)
        print(f"Saved {a.out} ({w}x{h}). Grid lines every {a.grid} px, labelled with pixel coordinates.")
        return 0

    from .capture import read_colors
    cfg = VideoConfig.load(a.config)
    print("Reading video ...")
    times, colors, wide = read_colors(a.video, cfg, a.start, a.end)
    fps = 1.0 / max(1e-9, (times[-1] - times[0]) / (len(times) - 1))
    print(f"{len(times)} frames, {fps:.1f} fps")
    if fps < 50:
        print("WARNING: recorded below 50 fps. A note head is on the scan line for only ~0.06 s (1-2 frames at "
              "30 fps), so notes get missed or mistimed. Record at 60 fps.")
    grid0 = fit_beat_grid(detect_beat_lines(times, colors, cfg))
    events, stats = detect_events(times, colors, cfg, wide, grid0)
    for st in stats:
        print("  lane {lane}: {pulses} pulses (+{weak_rejected} weak rejected)  noise {noise_sigma}  "
              "thresholds {hi}/{lo}  peak {peak}  typical note {ref}".format(**st))
    lines = detect_beat_lines(times, colors, cfg)
    grid = fit_beat_grid(lines)
    if grid:
        print(f"Beat grid: {grid['lines']} line candidates, {grid['on_grid'] * 100:.0f}% on the grid, "
              f"period {grid['period']:.4f} s = {grid['bpm']:.2f} BPM (covers {grid['distinct']} different beats)")
    else:
        print("Beat grid: too few beat lines found (they may be too faint at this scan row)")
    if a.plot:
        from .debug import plot_signals
        plot_signals(times, colors, events, stats, cfg, a.plot,
                     a.plot_start if a.plot_start is not None else float(times[0]), a.plot_len)
        print(f"Plot saved: {a.plot}")
    if a.dump_events and events:
        from .debug import dump_events
        dump_events(events, cfg, a.dump_events)
    if not events:
        print("No notes detected. Check the scan line / lane x-ranges with the 'frame' command.",
              file=sys.stderr)
        return 1
    if a.tempo_map:
        with open(a.tempo_map, encoding="utf-8") as fh:
            tempo_map = [tuple(x) for x in json.load(fh)]
    elif str(a.bpm).lower() == "auto":
        if not grid:
            print("--bpm auto needs a beat grid, which could not be found. Pass the BPM explicitly.", file=sys.stderr)
            return 1
        print(f"Using tempo {grid['bpm']:.2f} BPM from the beat lines")
        tempo_map = [(0.0, grid["bpm"])]
    else:
        tempo_map = [(0.0, float(a.bpm))]
    chart = build_chart(events, tempo_map, _timesig(a.timesig), cfg, a.song_start)
    whites = sorted(round(e.white, 2) for e in events)
    n_od = sum(1 for e in events if e.white >= cfg.od_whiteness)
    print(f"Notes: {len(chart.notes)}  holds: {sum(1 for n in chart.notes if n.length > 0)}  "
          f"glowing pulses: {n_od}  phrases: {len(chart.phrases)}")
    import numpy as np
    hist, _ = np.histogram([e.white for e in events], bins=10, range=(0, 1))
    print(f"Whiteness histogram (0.0-1.0 in steps of 0.1; glow threshold {cfg.od_whiteness}): {hist.tolist()}")
    for i, ph in enumerate(getattr(chart, "phrase_info", []), 1):
        m1, s1 = divmod(ph["start_s"], 60)
        m2, s2 = divmod(ph["end_s"], 60)
        print(f"  phrase {i:2d}: video {int(m1)}:{s1:05.2f} - {int(m2)}:{s2:05.2f}  ({ph['notes']} glowing notes)")
    write_midi(chart, a.out, a.track_name, a.difficulty)
    print(f"Wrote {a.out}. Next: python -m festival_od {a.out} --track \"{a.track_name}\"")
    if a.dump_signals:
        import numpy as np
        from .signals import lane_signal
        sig = lane_signal(colors)
        with open(a.dump_signals, "w") as fh:
            fh.write("time," + ",".join(f"lane{i}" for i in range(sig.shape[1])) + "\n")
            for t, row in zip(times, sig):
                fh.write(f"{t:.5f}," + ",".join(f"{v:.2f}" for v in row) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
