import argparse
import sys

from ..runtime import setup_output
from .signals import VideoConfig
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

    from .extract import extract_chart
    cfg = VideoConfig.load(a.config)
    try:
        chart, events, stats, times, colors = extract_chart(a.video, cfg, a.bpm, a.tempo_map, _timesig(a.timesig),
                                                            a.start, a.end, a.song_start)
    except ValueError as err:
        print(err, file=sys.stderr)
        return 1
    if a.plot:
        from .debug import plot_signals
        plot_signals(times, colors, events, stats, cfg, a.plot,
                     a.plot_start if a.plot_start is not None else float(times[0]), a.plot_len)
        print(f"Plot saved: {a.plot}")
    if a.dump_events:
        from .debug import dump_events
        dump_events(events, cfg, a.dump_events)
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
    setup_output()
    sys.exit(main())
