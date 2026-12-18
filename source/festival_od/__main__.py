import argparse
import json
import os
import sys

from .model import Rules
from .parsers import load_chart, list_midi_tracks
from .optimizer import Optimizer, safe_spots
from .runtime import app_dir, rel_path, resource_dir, setup_output


VIDEO_EXT = (".mp4", ".mkv", ".mov", ".avi", ".webm", ".fcap")      # .fcap = live capture by the overlay


def fmt_time(sec):
    cs = round(sec * 100)
    return f"{cs // 6000}:{(cs % 6000) / 100:05.2f}"


def report(chart, res):
    """Optimizer result as text lines."""
    n_single = sum(max(1, len(n.lanes)) for n in chart.notes)
    chords = sum(len(n.lanes) > 1 for n in chart.notes)
    out = [f"Notes: {n_single} ({len(chart.notes)} onsets, {chords} chords)   "
           f"Overdrive phrases: {len(chart.phrase_completions())}",
           f"Base score (no Overdrive): {res.base_score:,.0f}",
           f"Optimal activation:        {res.optimal_score:,.0f}  (+{res.optimal_score - res.base_score:,.0f})", ""]
    for i, x in enumerate(res.activations, 1):
        m, b = chart.measure_at(x.start)
        m2, b2 = chart.measure_at(x.end)
        s, e = chart.seconds_at(x.start), chart.seconds_at(x.end)
        where = {"hold": "  [during a hold]", "pause": "  [after a pause]",
                 "full": "  [bar full, no calm spot before the next phrase]"}.get(x.kind, "")
        out.append(f"{i}. Activate at measure {m}, beat {b:.2f} ({fmt_time(s)})  -> ends at measure {m2}, "
                   f"beat {b2:.2f} ({fmt_time(e)})  bar {x.bar*100:.0f}%  gain +{x.gain:,.0f}{where}")
    if not res.activations:
        out.append("No activation is worthwhile / possible in this chart.")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="festival_od", description="Optimal Overdrive timing finder. Give a screen recording (.mp4 ...) to run "
        "everything at once (chart extraction, optimization, overlay files), or a .mid/.chart to optimize only.")
    ap.add_argument("chart", help="screen recording (.mp4/.mkv/.mov), or a .mid / .chart file")
    ap.add_argument("--track", help="MIDI track name (see --list-tracks)")
    ap.add_argument("--difficulty", default="expert", choices=["easy", "medium", "hard", "expert"])
    ap.add_argument("--rules", default=os.path.join(resource_dir(), "config.json"))
    ap.add_argument("--list-tracks", action="store_true")
    ap.add_argument("--instrument", help=".mid/.chart: point values of this instrument from config.json (e.g. Lead); "
                                         "a video reads it from the HUD")
    ap.add_argument("--overlay", metavar="JSON", help="also write notes + activation windows for FestivalOD.exe --json")
    ap.add_argument("--horizon", type=float, default=None,
                    help="limit how far ahead (beats) activation start candidates are searched")
    ap.add_argument("--safe", action="store_true",
                    help=".mid/.chart: plan only calm activations (during a hold or on the first note after a pause); "
                         "a video always gets all three plans")
    ap.add_argument("--safe-pause", type=float, default=0.5, metavar="S",
                    help="seconds without notes that count as a pause for the safe plan (default 0.5)")
    ap.add_argument("--robust", action="store_true",
                    help=".mid/.chart: plan for the worst press timing within --robust-ms (a video always gets it)")
    ap.add_argument("--robust-ms", type=float, default=50.0, metavar="MS",
                    help="how far an Overdrive press may be off, either way, for the robust plan (default 50)")
    v = ap.add_argument_group("screen recording input")
    v.add_argument("--name", help="song folder name (default: the video file name)")
    v.add_argument("--out-dir", default=os.path.join(app_dir(), "songs"), help="where song folders are created")
    v.add_argument("--bpm", default="auto", help="constant tempo, or 'auto' = from the beat lines (default)")
    v.add_argument("--tempo-map", help='JSON file: [[time_s_in_video, bpm], ...]')
    v.add_argument("--timesig", default="4/4", help="time signature, only affects measure numbers (default 4/4)")
    v.add_argument("--config", default=os.path.join(resource_dir(), "video", "video_config.json"),
                   help="video_config.json (scan line, lanes, thresholds)")
    v.add_argument("--merge", nargs="*", default=[], metavar="FILE",
                   help="other recordings of the same song: a phrase broken in this one is taken from a recording "
                        "where it is whole (the older overlay --learn captures of the song are merged by themselves)")
    v.add_argument("--debug", action="store_true",
                   help="also write debug files (events.csv, phrases.png) and let the overlay save its key log")
    a = ap.parse_args(argv)
    if a.chart.lower().endswith(VIDEO_EXT):
        if a.overlay or a.list_tracks or a.track:
            print("Note: --overlay / --list-tracks / --track apply to .mid/.chart input only; ignored for a video.")
        return run_song(a)

    if a.list_tracks:
        print("\n".join(list_midi_tracks(a.chart)))
        return 0
    rules = Rules.load(a.rules, a.instrument)
    chart = load_chart(a.chart, track=a.track, difficulty=a.difficulty)
    if not chart.notes:
        print("No notes found. Check --track / --difficulty.", file=sys.stderr)
        return 1
    safe = safe_spots(chart, a.safe_pause) if a.safe else None
    opt = Optimizer(chart, rules, a.horizon, safe, a.robust_ms / 1000.0 if a.robust else 0.0)
    res = opt.solve()
    print("\n".join(report(chart, res)))
    if a.robust:
        print(f"With every press up to {a.robust_ms:g} ms off, at worst: {opt.worst_score(res, a.robust_ms / 1000):,.0f}")
    if a.overlay:
        write_overlay(a.overlay, chart, rules, res, a.horizon, safe=safe,
                      robust_s=a.robust_ms / 1000.0 if a.robust else 0.0)
        print(f"\nWrote {a.overlay} (show it with FestivalOD.exe --json FILE)")
    return 0


def run_song(a):
    """Screen recording -> songs/<name>/ with overlay.json and plan.txt (FestivalOD.exe shows it);
    --debug adds chart.mid, events.csv and phrases.png."""
    from .video.signals import VideoConfig
    from .video.extract import chart_of, read_take
    from .video.midiwriter import write_midi
    from .video.source import FCAP_EXT, open_source
    if not os.path.isfile(a.chart):
        print(f"Video not found: {a.chart}", file=sys.stderr)
        return 1
    from .video.hud import label, read_results, read_song_info, slug
    cfg = VideoConfig.load(a.config)
    num, den = (int(x) for x in a.timesig.split("/"))
    video = os.path.basename(a.chart)
    fcap = a.chart.lower().endswith(FCAP_EXT)
    learn = fcap and open_source(a.chart).header.get("mode") == "learn"
    try:
        take = read_take(a.chart, cfg)
    except ValueError as err:
        print(err, file=sys.stderr)
        print_result(folder="", title=video, status="failed", message=str(err))
        return 1
    events = take.events
    # song and instrument from the HUD, read on a few frames while notes are being played
    ts = sorted(e.time for e in events)
    spans = (take.song or {}).get("segments") or [(ts[0], ts[-1])]
    info = read_song_info(a.chart, [ts[int(q * (len(ts) - 1))] for q in (0.2, 0.35, 0.5, 0.65, 0.8)], spans=spans)
    if info:
        print(f"Song: {label(info)}")
    name = (a.name or (info and slug(info["title"]) and f"{slug(info['title'])}_{slug(info['instrument'])}")
            or slug(os.path.splitext(video)[0]) or "song")
    out = os.path.join(a.out_dir, name)
    os.makedirs(out, exist_ok=True)
    plan = os.path.join(out, "plan.txt")
    # the earlier --learn takes of this song: a phrase broken in this take may be whole in one of them
    folder = os.path.dirname(os.path.abspath(a.chart))
    merge = list(a.merge) + [os.path.join(folder, x) for x in listed_captures(plan) * learn
                             if x.lower() != video.lower() and os.path.isfile(os.path.join(folder, x))]
    try:
        chart = chart_of(take, cfg, a.bpm, a.tempo_map, (num, den), merge=merge)
    except ValueError as err:
        print(err, file=sys.stderr)
        print_result(folder=name, title=label(info) if info else name, status="failed", message=str(err))
        return 1
    extracted = chart                                     # keeps phrase_info (video times) for the debug image
    drop_highway(a.chart, take, len(events))
    # round trip through MIDI: the optimizer sees exactly what `python3 -m festival_od chart.mid` would
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        mid = os.path.join(out if a.debug else tmp, "chart.mid")
        write_midi(chart, mid, "PART GUITAR", "expert")
        chart = load_chart(mid, track="PART GUITAR")
    instrument = info["instrument"] if info else None
    rules = Rules.load(a.rules, instrument)
    warnings = list(getattr(extracted, "warnings", []))
    if instrument in ("Drums", "Bass"):
        warnings.append(f"NOTE: {instrument}: the point values were calibrated on Tap Vocals and Lead and are not "
                        f"verified for this instrument.")
    opt = Optimizer(chart, rules, a.horizon)
    res = opt.solve()
    safe = safe_spots(chart, a.safe_pause)
    res_safe = Optimizer(chart, rules, a.horizon, safe).solve()
    rs = a.robust_ms / 1000.0
    res_rob = Optimizer(chart, rules, a.horizon, robust_s=rs).solve()
    lines = report(chart, res)
    k = lines.index("")
    summary = lines[:k]                                   # notes, phrases, scores (the activations are in the overlay)
    kinds = [x.kind for x in res_safe.activations]
    summary.append(f"Safe plan (overlay --safe):  {res_safe.optimal_score:,.0f}  "
                   f"({res_safe.optimal_score - res.optimal_score:+,.0f} vs optimal; {kinds.count('hold')} during a "
                   f"hold, {kinds.count('pause')} after a pause of {a.safe_pause:g} s+"
                   + (f", {kinds.count('full')} with a full bar anywhere" if "full" in kinds else "") + ")")
    summary.append(f"Robust plan (overlay default): {res_rob.optimal_score:,.0f}  "
                   f"({res_rob.optimal_score - res.optimal_score:+,.0f} vs optimal); with every Overdrive press up to "
                   f"{a.robust_ms:g} ms off, at worst {opt.worst_score(res_rob, rs):,.0f} "
                   f"(the optimal plan: {opt.worst_score(res, rs):,.0f})")
    if getattr(extracted, "tempo_note", None):
        summary.append(extracted.tempo_note)
    if extracted.borrowed:
        summary.append(f"Phrases completed from other takes: {', '.join(extracted.borrowed)}")
    # optional check: the note count on the results screen after the song, if the recording shows it
    span = (getattr(extracted, "song_states", None) or {}).get("song")
    stats, why = read_results(a.chart, (span[1] if span else max(e.time for e in events)) + 1.0)
    n_notes = sum(max(1, len(n.lanes)) for n in chart.notes)
    why_not = [f"phrase {', '.join(map(str, extracted.lost))} not completed"] * bool(extracted.lost)
    missing = 0
    if stats:
        missing = notes_missing(stats["total"], n_notes)
        check = f"Results screen: {stats['total']} notes" + (
            f" ({stats['perfect']} Perfect / {stats['good']} Good / {stats['missed']} missed)" if "missed" in stats else "")
        if missing == 0:
            summary.append(check + " - matches the chart")
        elif missing:
            summary.append(f"{check} - the chart has {n_notes}: {missing} not detected, few enough for the plan")
        else:
            summary.append(check)
            warnings.append(f"WARNING: the results screen shows {stats['total']} notes, the chart has {n_notes} "
                            f"({n_notes - stats['total']:+d}): "
                            + ("notes were not detected." if n_notes < stats["total"] else "extra notes were detected."))
            why_not.append(f"the results screen shows {stats['total']} notes, the chart has {n_notes}")
    else:
        summary.append(f"Note count not checked: {why}.")
        # the pause menu opened after the last note seen and no results screen: the song was left half way
        last = max(e.time for e in events)
        if any(p[0] > last for p in (take.song or {}).get("pauses", ())):
            warnings.append("WARNING: the song was left from the pause menu before its end (no results screen): "
                            "the chart holds only the notes up to there.")
            why_not.append("the song was left before its end")
    travel = measure_travel(a, cfg, events, trusted=not any(w.startswith("WARNING") for w in warnings))
    if travel:
        summary.append(travel)
    # ok = the note count matches the results screen (up to MISSING_OK notes may be missing: two notes close together
    # in one lane can make one pulse) and nothing is wrong; unchecked = no results screen in the
    # recording; incomplete = a lost phrase, a wrong note count, a pause next to notes ... (the overlay learns it again)
    bad = sum(w.startswith("WARNING") for w in warnings)
    status = "incomplete" if bad else "ok" if stats else "unchecked"
    if bad > len(why_not):
        why_not.append("see the warnings in plan.txt")
    title = label(info) if info else name
    was, was_missing = plan_status(out), plan_missing(out)
    captures, msg = tidy_captures(a, plan, replaces_captures(was, was_missing, status, missing, extracted.borrowed))
    if fcap and keeps_plan(was, was_missing, status, missing):
        # a live capture never spoils a better plan (a missed phrase, a run played with Overdrive, no results screen)
        print("\n" + "\n".join(summary + [""] * bool(warnings) + warnings))
        print(f"\nThe plan in {rel_path(out)}/ is kept: it is '{was}', this take is "
              + (f"{missing} notes short." if status == was else f"only '{status}'."))
        with open(plan, encoding="utf-8") as f:
            kept = [x.rstrip("\n") for x in f if not x.startswith(CAPTURES)]
        with open(plan, "w", encoding="utf-8") as f:
            f.write("\n".join(kept + [captures] * bool(captures)) + "\n")
        why = "; ".join(why_not) or (f"notes missing: {missing}" if missing else "no results screen")
        old = load_plan(out)
        print_result(folder=name, title=title, status=was, notes=sum(max(1, len(x[1])) for x in old.get("notes", [])),
                     phrases=len(old.get("phrases", [])), kept=True,
                     message=f"this take is {status} ({why}), the earlier plan is kept")
        return 0
    if os.path.isfile(plan) and not learn:                # another recording of the same song?
        with open(plan, encoding="utf-8") as f:
            first = f.readline().rstrip("\n")
        if first != video and not first.endswith(f"[{video}]"):
            print(f"WARNING: songs/{name}/ held the plan from another recording ({first}); it is replaced now. "
                  f"Use --name to keep both.")
    if msg:
        summary.append(msg)
    print("\n" + "\n".join(summary + [""] * bool(warnings) + warnings))      # activations: see the overlay
    head = f"{label(info)}   [{video}]" if info else video
    with open(plan, "w", encoding="utf-8") as f:
        f.write("\n".join([head] + summary + [""] * bool(warnings) + warnings + [captures] * bool(captures)) + "\n")
    meta = dict(info or {}, status=status, lost=extracted.lost, missing=missing)
    write_overlay(os.path.join(out, "overlay.json"), chart, rules, res, a.horizon, meta)
    write_overlay(os.path.join(out, "overlay_safe.json"), chart, rules, res_safe, a.horizon, meta, safe)
    write_overlay(os.path.join(out, "overlay_robust.json"), chart, rules, res_rob, a.horizon, meta, robust_s=rs)
    if a.debug:
        from .video.debug import dump_events, phrase_image
        dump_events(events, cfg, os.path.join(out, "events.csv"))
        print("Debug: rendering phrases.png ...")
        n = phrase_image(a.chart, cfg, extracted, events, os.path.join(out, "phrases.png"))
        print(f"Debug: wrote chart.mid, events.csv and phrases.png ({n} phrases)")
    print(f"\nSaved to {rel_path(out)}/ (overlay.json, overlay_safe.json, overlay_robust.json, plan.txt)")
    print("FestivalOD.exe recognises the song when it starts and shows its plan.")
    print_result(folder=name, title=title, status=status, notes=n_notes, phrases=len(chart.phrases),
                 message="; ".join(why_not) or ("the note count was not checked (no results screen)"
                                                if status == "unchecked" else ""))
    return 0


CAPTURES = "Learn captures: "
RANK = {"incomplete": 0, "unchecked": 1, "ok": 2}
MISSING_OK = 2          # notes the chart may lack against the results screen and still be 'ok'


def print_result(**fields):
    """Last output line of a recording's analysis, read by the overlay's automatic mode: RESULT {json}."""
    print("RESULT " + json.dumps(fields))


def notes_missing(total, notes):
    """Notes the chart lacks against the results screen's total: 0 = exact, up to MISSING_OK = still accepted,
    None = wrong count (more missing, or extra notes)."""
    return total - notes if 0 <= total - notes <= MISSING_OK else None


def keeps_plan(was, was_missing, status, missing):
    """Is the song folder's plan better than a new take? `was` = its status (None = no plan). The missing notes decide
    only between two 'ok' plans: the count behind an incomplete one is not known."""
    if was is None or status != was:
        return was is not None and RANK[status] < RANK[was]
    return status == "ok" and missing > was_missing


def replaces_captures(was, was_missing, status, missing, borrowed):
    """May the older captures of the song go? Only when this take is good by itself (one that needed another take keeps
    them all) and exact, or at least as complete as the 'ok' plan made from them."""
    return status == "ok" and not borrowed and (missing == 0 or (was == "ok" and missing <= was_missing))


def load_plan(out):
    """overlay.json of a song folder, {} without a readable one."""
    try:
        with open(os.path.join(out, "overlay.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def plan_status(out):
    """Status of the plan a song folder holds (see run_song), or None without a plan. A plan from before the status
    was stored is 'ok' unless its plan.txt has a warning."""
    data = load_plan(out)
    if not data:
        return None
    status = data.get("status")
    if status in RANK:
        return status
    try:
        with open(os.path.join(out, "plan.txt"), encoding="utf-8") as f:
            return "incomplete" if any(line.startswith("WARNING") for line in f) else "ok"
    except OSError:
        return "ok"


def plan_missing(out):
    """Notes an 'ok' plan in a song folder lacks (0 in plans from before this was stored: they were exact)."""
    return int(load_plan(out).get("missing") or 0)


def listed_captures(plan):
    """Names of the overlay --learn captures listed in a song's plan.txt."""
    if os.path.isfile(plan):
        with open(plan, encoding="utf-8") as f:
            for line in f:
                if line.startswith(CAPTURES):
                    return [x.strip() for x in line[len(CAPTURES):].split(",") if x.strip()]
    return []


def tidy_captures(a, plan, good):
    """The overlay --learn captures (.fcap, ~40-50 MB each) behind a song folder, listed in its plan.txt. After a good
    analysis of a --learn capture (see replaces_captures) the
    older ones of this song are deleted; otherwise they are kept (an earlier take may be the better one, or holds a
    phrase this one broke). -> (line for plan.txt or None, message or None)"""
    from .video.source import FCAP_EXT, open_source
    old = listed_captures(plan)
    me = os.path.basename(a.chart)
    learn = a.chart.lower().endswith(FCAP_EXT) and open_source(a.chart).header.get("mode") == "learn"
    keep, msg = [x for x in old if x.lower() != me.lower()], None     # Windows: typed in another case = the same file
    if learn and keep:
        if good:
            folder = os.path.dirname(os.path.abspath(a.chart))
            gone, held = [], []
            for x in keep:
                if x.lower().endswith(FCAP_EXT) and os.path.isfile(os.path.join(folder, x)):
                    try:
                        os.remove(os.path.join(folder, x))
                        gone.append(x)
                    except OSError:                     # Windows: open in another program; the next good take tries again
                        held.append(x)
            keep = held
            if gone:
                msg = f"Deleted the older captures of this song: {', '.join(gone)}"
        else:
            msg = (f"Older captures of this song kept (this take was not checked, lacks notes, has a warning or needed "
                   f"another take): {', '.join(keep)}")
    names = keep + [me] * learn
    return (CAPTURES + ", ".join(names) if names else None), msg


def drop_highway(path, take, notes):
    """A learned take keeps the whole highway (~35 MB) only where it added notes the scan row missed (dense parts).
    The header keeps how many it added: the take still counts as read with the highway (merging)."""
    added = getattr(take, "highway_added", None)
    if added is None or added >= max(3, 0.005 * notes):
        return
    from .video.source import drop_region
    saved = drop_region(path, "lanes", highway_added=added)
    print(f"Highway: added {added} notes - its columns are removed from the capture ({saved / 1e6:.0f} MB less).")


def measure_travel(a, cfg, events, min_presses=30, min_share=0.5, trusted=True):
    """Live capture with key presses: the note travel scan row -> hit line for the overlay's screen sync, saved to
    songs/settings.json (the overlay reads it there). At least min_share of the presses must match: presses without any
    relation to the notes still match 6-16 % at some travel. -> a summary line, or None."""
    from .video.source import FCAP_EXT, open_source, press_offset
    if not a.chart.lower().endswith(FCAP_EXT):
        return None
    src = open_source(a.chart)
    lane_vk = src.header.get("lane_vk")
    if not lane_vk or not src.keys:
        return None
    off, n = press_offset(events, src.keys, lane_vk, cfg.travel_s)
    total = sum(1 for _, vk, down in src.keys if down and vk in lane_vk)
    if off is None or n < max(min_presses, min_share * total):
        return f"Key presses: only {n} of {total} matched the notes, the note travel for the screen sync is not measured."
    if not trusted:      # notes missing or a phrase lost: presses pair with the wrong notes (Imperial March: 316 -> 334 ms)
        return (f"Key presses: {n} matched; a note is pressed {off * 1000:.0f} ms after it crosses the scan row "
                f"(not saved: the take has warnings)")
    if src.header.get("mode") != "learn":
        # a run with a plan (overlay --log) follows the overlay's cues; captures before v0.6's shared clock even had
        # the keys on another clock. Only a --learn take sets the travel every song uses.
        return (f"Key presses: {n} matched; a note is pressed {off * 1000:.0f} ms after it crosses the scan row "
                f"(not saved: only an overlay --learn capture sets the note travel)")
    path = os.path.join(a.out_dir, "settings.json")
    try:
        with open(path, encoding="utf-8") as f:
            settings = json.load(f)
    except (OSError, ValueError):
        settings = {}
    old = settings.get("travel_s", cfg.travel_s)
    settings.update(travel_s=round(off, 4), travel_from=os.path.basename(a.chart), travel_presses=n)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
    return (f"Key presses: {n} matched; a note is pressed {off * 1000:.0f} ms after it crosses the scan row "
            f"(was {old * 1000:.0f} ms) - saved for the screen sync in {rel_path(path)}")


def write_overlay(path, chart, rules, res, horizon=None, info=None, safe=None, robust_s=0.0):
    """Times in seconds from the FIRST NOTE (see overlay_activations). The `chart` section holds everything the overlay
    needs to plan again from the state of a song (app/Replan.cs, festival_od.replan_check)."""
    import json
    data = dict(notes=[[sec_of(chart)(n.beat), list(n.lanes)] for n in chart.notes],
                activations=overlay_activations(chart, rules, res, Optimizer(chart, rules, horizon), safe),
                phrases=[[sec_of(chart)(a), sec_of(chart)(b)] for a, b in chart.phrases],
                score_base=round(res.base_score), score_optimal=round(res.optimal_score), **(info or {}))
    data["chart"] = chart_section(chart, rules, horizon, safe, robust_s)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


def sec_of(chart):
    """beat -> seconds from the first note, rounded as in the overlay files."""
    t0 = chart.seconds_at(chart.notes[0].beat)
    return lambda b: round(chart.seconds_at(b) - t0, 4)


def chart_section(chart, rules, horizon=None, safe=None, robust_s=0.0):
    """The chart and the optimizer settings of one plan, at full precision: notes [beat, length, lanes], phrases
    [start, end] in beats, tempos [beat, bpm], t0 = seconds of the first note (the overlay's clock starts there),
    rules, horizon (beats or null), variant best / safe (+ safe spots [start, end, kind]) / robust (+ robust_s)."""
    from dataclasses import asdict
    out = dict(t0=chart.seconds_at(chart.notes[0].beat), tempos=[list(x) for x in chart.tempos],
               notes=[[n.beat, n.length, list(n.lanes)] for n in chart.notes],
               phrases=[list(x) for x in chart.phrases], rules=asdict(rules), horizon=horizon,
               variant="safe" if safe is not None else "robust" if robust_s else "best")
    if safe is not None:
        out["safe"] = [list(x) for x in safe]
    if robust_s:
        out["robust_s"] = robust_s
    return out


def chart_from_section(sec):
    """(Chart, Rules, horizon, safe spots or None, robust_s) from a `chart` section of an overlay file."""
    from .model import Chart, Note
    chart = Chart([Note(b, ln, tuple(lanes)) for b, ln, lanes in sec["notes"]], [tuple(x) for x in sec["phrases"]],
                  [tuple(x) for x in sec["tempos"]])
    safe = [tuple(x) for x in sec["safe"]] if "safe" in sec else None
    return chart, Rules(**sec["rules"]), sec.get("horizon"), safe, sec.get("robust_s", 0.0)


def overlay_activations(chart, rules, res, opt, safe=None):
    """The overlay's activations: for every one the interval of start times that give the same gain (the overlay aims
    at its middle, so a reaction error does not cost notes). An activation during a hold (safe plan) stays inside that
    hold and is cued at its target time instead of on a note (hold=true). opt = the Optimizer scoring the windows
    (its start state, if any). Times in seconds from the first note."""
    sec = sec_of(chart)
    beats = [n.beat for n in chart.notes]
    acts = []
    for x in res.activations:
        i = max((k for k, b in enumerate(beats) if b <= x.start + 1e-6), default=-1)   # last note at/before the start
        nxt = i + 1 if i < 0 or beats[i] < x.start - 1e-6 else i                       # first note inside the window
        prv = nxt - 1
        lo_b = beats[prv] + 1e-3 if prv >= 0 else x.start
        hi_b = beats[nxt] - 1e-3 if nxt < len(beats) else x.start
        hold = x.kind == "hold"
        if hold:          # stay inside the held note named on screen (the latest hold that contains the start)
            held = next(n for n in reversed(chart.notes) if n.length > 0 and n.beat < x.start <= n.beat + n.length)
            lo_b, hi_b = next((a, b) for a, b, kind in safe if kind == "hold" and a - 1e-6 <= x.start <= b + 1e-6)
            lo_b, hi_b = max(lo_b, held.beat), min(hi_b, held.beat + held.length)
        ok = []
        steps = 200
        for k in range(steps + 1):
            t = lo_b + (hi_b - lo_b) * k / steps
            gain = (rules.overdrive_factor - 1.0) * opt._range(t, opt._end(t, x.bar))
            if gain >= x.gain - 1.0:
                ok.append(t)
        lo, hi = (min(ok), max(ok)) if ok else (x.start, x.start)
        last = max(k for k, b in enumerate(beats) if b < x.end)
        target = (lo + hi) / 2
        cue = target if hold else (beats[nxt] if nxt < len(beats) else x.start)
        acts.append(dict(target=sec(target), lo=sec(lo), hi=sec(hi), gain=round(x.gain),
                         prev=[sec(beats[prv]), list(chart.notes[prv].lanes)] if prv >= 0 else None,
                         next=([sec(target), list(held.lanes)] if hold else
                               [sec(beats[nxt]), list(chart.notes[nxt].lanes)] if nxt < len(beats) else None),
                         last=[sec(beats[last]), list(chart.notes[last].lanes)], end=sec(x.end),
                         spb=round(chart.seconds_at(cue) - chart.seconds_at(cue - 1.0), 5),
                         **({"hold": True} if hold else {})))
    return acts

if __name__ == "__main__":
    setup_output()
    sys.exit(main())
