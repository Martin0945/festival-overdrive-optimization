# CLAUDE.md – festival_od (Fortnite Festival Overdrive optimizer)

Talk to the user in Czech, briefly and to the point. Do not guess game numbers or rules; verified and unverified ones
are kept apart below. Do not provide or look for ways to extract notes from encrypted game files. Charts come either
from a `.mid`/`.chart` supplied by the user or from extraction of the user's own screen recording (module `video`).

## Goal
For a Fortnite Festival song, find exactly where to activate Overdrive (double points) for the highest score.
1. **Optimizer** (done, dynamic programming) – input `.mid` / `.chart`.
2. **Chart extraction from a screen recording** (works on two songs) – output `.mid` for part 1.
3. **Overlay** (`overlay.ps1`) – cues the planned activations while playing.

## Layout (`festival_od/`, run from the repository root)
- `model.py` – `Rules` (loads `config.json`), `Note(beat, length, lanes)`, `Chart` (notes, phrases, tempos, time signatures).
- `parsers.py` – MIDI (own parser, no dependencies) and `.chart`. Expert = notes 96–100, Overdrive phrase = note 116.
  MIDI notes shorter than 1/8 beat are taps (the video exporter writes taps as 1/16 beat).
- `optimizer.py` – DP over "the first phrase not used yet"; activation start candidates: just before a note, window end
  just at a note, earliest possible moment. The base score assumes a perfect run.
- `__main__.py` – CLI. `python3 -m festival_od data/SONG.mp4 [--timesig 3/4] [--debug]` = whole pipeline into
  `songs/SONG/` (overlay.json, plan.txt = summary only; `--debug` adds chart.mid, events.csv and phrases.png) and prints the overlay
  command. With a `.mid`/`.chart` it only optimizes (`--track`, `--list-tracks`, `--overlay out.json`).
- `config.json` – game rules (see below).
- `video/` – extraction: `extract.py` (video → Chart, shared by both CLIs), `signals.py` (detection, chart building),
  `capture.py` (OpenCV), `midiwriter.py`, `debug.py` (signal plot, events CSV, phrase time image), `calibrate.py` (fit of points per note/hold), `hud.py` + `ocr.ps1` (artist, title, instrument via Windows OCR), `__main__.py` (CLI), `video_config.json`.
- `tests/test_all.py` (7 tests incl. DP vs. brute force) and `tests/test_video.py` (20 tests, synthetic video):
  `python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all` (27 tests, all pass).
- `overlay.ps1` – Windows overlay (see below).

## Game rules – VERIFIED by the user (in-game measurements, Tap Vocals)
- Overdrive is measured in **beats**, not seconds or measures. Full bar = **32 beats** (25 % = 8 beats). Verified on 5 songs
  with different tempos (Blink-182 All the Small Things, Timberlake Can't Stop the Feeling, Mustard Ballin, Eilish Bury a
  Friend, Die With a Smile in 3/4). Song intensity does not affect the length.
- One completed phrase (a run of glowing/white notes, **all** must be hit) = +25 % bar. 25 % is enough to activate.
- A phrase completed during an activation extends it by another 25 % of the bar.
- Overdrive multiplies the score exactly ×2.
- Activation (keyboard): the Overdrive key with a charged bar activates Overdrive **and plays the note** it lands on.
  An activation is therefore always on a note and that note is already doubled ("just before a note" candidate).
- The multiplier grows every 10 notes (the 11th note is the first at ×2, the 21st at ×3 …), independent of difficulty and
  tempo. Max 6× for vocals/bass, 4× for lead/drums.
- A hold counts as **one note** for the streak regardless of its length; hold points are added to the score.
- **Chords: every note of a chord scores, holds and counts for the streak separately** (`chord_notes_separate` in Rules,
  default true). Verified on Chezile – Beanie (Tap Vocals): 124 onsets / 14 chords = 138 notes in game.
- Perfect/Good is not distinguished (simplification requested by the user). All regular notes have the same value.

## Rules – CALIBRATED (from a recording, 8 score samples; 7 within 0.4 %, the sample at t=2 s off by 41 pts)
- 34.49 points per note (`note_points`), 24.70 points per beat of hold (`sustain_points_per_beat`), **no minimum hold
  length** (`min_sustain_beats` 0; with a 1-beat minimum the fit error was 11 %). The values from the scoring document
  the user had (30 / 12 / 1 beat) are wrong.
- Die With A Smile: base score 128,764 vs. game 128,581 (0.14 %); optimum 158,496.
- Beanie: flawless run with Overdrive (old plan) 61,981 vs. model 60,942 (−1.7 %); "chord = 1 note" gave 51,577.
  New plan (5 activations, mostly in the chord passages 0:22–0:29 and 1:24–1:31) predicted 63,163, played 64,232 (+1.7 %).
- Die With A Smile run with 2 misses at the end: 152,399 vs. model 154,100 (−1.1 %). So the model is within about ±2 %;
  the cause (Perfect/Good, hold or Overdrive scoring) is unknown. To find it: record a run with Overdrive and compare
  the score after every activation.

## Current `config.json`
max_multiplier 6, streak_per_level 10, overdrive_factor 2.0, note_points 34.49, sustain_points_per_beat 24.70,
sustain_tick_beats 0.25, min_sustain_beats 0.0, phrase_fill 0.25, min_activation 0.25, full_bar_beats 32, max_bar 1.0.
For lead/drums set max_multiplier to 4 (their point values are not verified).

## Recordings and user data
- Windows + WSL, project folder `festival/`. Python 3 (`python3`) with `opencv-python-headless numpy`.
- Recordings: 1920×1080, **60 fps**, Tap Vocals, Expert, no Overdrive. Lady Gaga & Bruno Mars – Die With A Smile
  (3/4, ≈158.04 BPM from the beat lines, 461 notes, 12 phrases, clean run without Overdrive 128,581, no end bonus);
  Chezile – Beanie (138.12 BPM, 138 notes incl. 14 chords, 7 phrases); 4 Raws (144 BPM, 546 notes, 7 phrases, note
  count not confirmed in game yet). On 4 Raws the animated background shows through the outer lanes (noise ~16.5 vs ~1),
  which raised the threshold and lost green/orange notes – found again via overlay logs (same D/L presses in two runs
  with no note in the chart). A few dim notes (signal 65–70) may still be missing there.
  Green Day – Basket Case (`data/basket_case.mp4`, UNTRIMMED: OBS window, lobby, two breaks, results screen; the
  first recording with an Esc pause at 2:28 was replaced by a flawless one). 169.97 BPM, 7 phrases, game: 226 notes,
  87 Perfect / 139 Good / 0 missed, HUD score 49,069 (the results card says 47,062 – unexplained). We detect all 226
  (the two grey **lift notes**, green, 0:57.5 and 2:41.2, plus one tinted lift found with Misery Business);
  the optimum moved from 66,160 to 66,574 with it. Fit on 15 HUD samples of the flawless run: **32.91 per note, 24.91 per hold beat**, all
  samples within 0.6 % except t=20 s. Holds match the calibration (24.70); notes are 4.6 % below 34.49. Hypothesis:
  **Good scores less than Perfect** (this run 61 % Good; the earlier run with 64 % Good and one miss was also ~4 %
  below the model). Then a flawless run WITH the planned Overdrive: 66,082 in game (133 Perfect / 93 Good, 226 notes)
  vs predicted optimum 66,160 (−0.1 %), place 31 in the world. Good<Perfect does not explain both runs consistently
  (it would predict about −2 % here), so it is NOT confirmed; the Perfect/Good ratio of the Die With A Smile
  calibration run is unknown (no recording). config.json keeps 34.49.
- Extraction:
  `python3 -m festival_od.video extract data/SONG.mp4 --config festival_od/video/video_config.json --bpm auto --timesig 3/4 --out SONG.mid --dump-events events_SONG.csv [--plot plot.png --plot-start 35 --plot-len 12]`
  Other commands: `frame` (frame with a pixel grid), `calibrate events.csv data/samples.csv --bpm 158.04`
  (lag 0.2 gives the smallest error; samples = `video_time,score`).
- `video_config.json`: **scan_y 640** (above the coloured hold beams, which reach up to y≈720 – at y 760 they produced
  false holds and split phrases), five 10 px lane strips centred at x = 751, 858, 965, 1072, 1178, thresholds hi 70 / lo 20,
  **noise_sigmas 4** (thresholds rise to 4 × lane noise; 5 was too strict on 4 Raws), **signal_mix 0.5**, fall_fraction 0.25, **merge_onset_s 0.08**, od_whiteness 0.6, od_whiteness_soft 0.35,
  min_phrase_notes 2, color_half_width 21. Glowing notes are white; coloured notes have a pale rim (especially blue
  notes in lane 3: one frame of white rim + darker body).
- Per-song files live in `songs/SONG/` (git-ignored, game data). `songs/die_with_a_smile/` has only overlay.json,
  events.csv and logs (its video is gone, so no chart.mid). Videos in `data/` (git-ignored).

## Song states (v0.3, `frame_state` / `song_states` in signals.py)
Every frame: number of visible hit-line rings (5 saturated rings at y 870, x 700/822/967/1112/1255, OpenCV hues
58/176/25/95/12; ≥4 = highway on screen) and the pause flag (Esc menu: uniform dark navy bar y 10–55 at the top plus the
yellow-underlined "SONG MENU" tab at y 60–68). Highway runs shorter than 2 s are ignored (lobby flashes), dropouts
under 0.25 s are closed (hit flashes), 0.3 s at every on/off edge is dropped (fades). Song = first to last highway run
(the end needs no HUD: offline we see the whole video). Gaps without a pause = breaks (highway hidden, no notes).
Only highway frames are analysed; `detect_pulses` never joins or interpolates across cut-out frames.
Pause: the image under the menu is FROZEN while the song keeps running, so notes there cannot be seen; a pause with notes
within 1 s is reported as a warning (re-record). Live mode (later) will need to tell a break from the end while
playing: the HUD timeline bottom left shows the remaining play sections as thick dark blocks.
Without `ring_x` in the config (synthetic tests) the whole video is analysed.

## Song name from the HUD (v0.4, `video/hud.py`)
Windows built-in OCR (`ocr.ps1`, Windows.Media.Ocr via WinRT from PowerShell 5.1, called from WSL with `wslpath -w`).
Lines cropped separately at 1920x1080: artist y 700–728, title y 728–762 (x 20–560), instrument y 995–1035 (x 20–260,
"TAP VOCALS SCORE"). Artist/title: keep only white pixels (min channel > 150, spread < 60) as black on white – on
the raw colour crop the animated background made OCR drop the "4" of "4 Raws". A title too long for its box
**scrolls** (marquee: ~10 s cycle, pause at both ends, jump back; seen on Sunflower – Spider-Man: Into the
Spider-Verse, Lead), so artist and title are stitched (`stitch`): 20 s of frames at 5 fps from two starting points,
only frames inside the highway runs (the results screen shows the score where the title is), window edges = columns
with text in ≥ 10 % of frames (a stray background pixel does not widen it), each frame placed at the offset where it matches the line built so far (1x masks, frames that overlap too little wait
for a later pass), composed from x3 cubic-upscaled masks and padded 90 px left/right (40 px lost the "4"). Two
readings, most frequent wins, on a tie the longer. ~20 s per video.
Instrument: colour crop x2 on black; mapped by keyword VOCAL/BASS/LEAD/DRUM → Tap Vocals/Bass/Lead/Drums. Five frames
at 20–80 % of the notes, majority vote; crops go to a temp folder next to the video (must be visible to Windows).
ocr.ps1 prints UTF-8 (diacritics).
Folder = `slug(title)_slug(instrument)`; `--name` overrides; no OCR / unreadable → video file name. Lead/Drums set
max_multiplier 4 and add a note. overlay.json gets artist/title/instrument; plan.txt starts with them.
A plan from another recording in the same folder is replaced with a warning. Verified on all 6 recordings: 5 Tap
Vocals and `data/noname_song_lead.mp4` (Post Malone w/ Swae Lee – Sunflower, Lead; Bass/Drums not seen yet).

## Note count from the results screen (optional, `read_results` in hud.py)
After the song (1 s steps from the end of the last highway run, up to 120 s) the STATS panel (x 560–880, y 480–840,
shown when the player opens the details) is found by OCR of the whole panel ("Total notes"). Read as a whole the
rows come out in the wrong order, so the value cells (x 738–878, rows y 545 Total / 582 Perfect / 619 Good, ±17 px,
white-text mask x3) are OCR'd separately on the last 3 panel frames and voted. "0 (0%)" of Missed is not read by
the OCR, so missed = total − perfect − good. A cell must START with a clean number (`339`, `1,234`; a misread letter such as `l80` is
rejected), anything after it may be the percentage in any OCR shape (`(440/0)`) or the panel edge (`|`); a breakdown that does not add up is left out. Total ≠ chart note count → WARNING in plan.txt; no panel → "Note
count not checked: <reason>". Verified: Sunflower Lead 339 (180/159/0), Basket Case 226 (87/139/0), Misery Business 516 (286/230/0) – all
match the chart since the tinted lifts are found.

## Tempo check (`tempo_drift` in signals.py)
The chart uses one constant tempo (the beat-grid fit). Every 20 s window of beat lines (step 10 s, ≥ 8 lines) gets
its own grid fit (period within ±10 % of the global one); a window counts when its fit is clear (strength ≥ 0.5)
and deviates when its tempo differs by > 2 %, or its lines sit > 0.25 beat off the global grid while still lining up
with it (strength ≥ 0.3). Deviating windows → one WARNING with the video time ranges and local BPM (plan.txt).
Measured: Sunflower, 4 Raws, Beanie, Die With A Smile within 1 % / 0.1 beat (no warning). **Basket Case speeds up**:
170 BPM until ~1:05, then 176–177 BPM (1:05–2:05) and 178–179 BPM (2:22–2:45) – video timestamps are a clean 60 fps,
so it is the song (punk, no click track), not dropped frames. Beat-line gaps alone are too coarse (frame-quantised).
The played Overdrive run still matched the plan (−0.1 %). A tempo map from these local fits is the next step (v0.5).

## Lost phrases (Overdrive bar)
`od_fill` measures the Overdrive bar under the hit line (rows y 903/905, x 630–1303, orange pixels; 25 % per phrase,
verified 25/49/73/98 %). For every phrase: bar 0.4–0.6 s before the last glowing note reaches the scan line vs the
highest fill 0.2–1.5 s after it; no +10 % jump = phrase NOT COMPLETED (warning), bar ≥ 90 % = cannot check. A lost
phrase cannot be rebuilt from one run (it can be longer than the visible highway); v0.7 will merge runs. Verified on
`data/basket_case_failed.mp4` (phrase 2 broken on purpose: 3 of 6 glowing notes seen, bar stayed at 25 %; the
recording was stopped with Esc – a pause with no notes after it is treated as leaving the song, not a warning).

## Lift notes (grey triangle)
A lift (played by pressing or releasing the key, counts as a normal note) sits right behind a note in the same lane
and crosses the scan line in the same pulse: coloured body, then GREY (raw channels nearly equal, e.g. 164/185/166).
`_split_lifts` splits a pulse after ≥2 saturated frames (saturation > 0.3) followed by ≥2 grey frames
(saturation < 0.18, brightness ≥ 120, signal ≥ hi). Brighter tints of the note colour (pink highlight 235/103/109,
yellow hold beam 146/129/78, the lit beam of a held note) are not grey. The lift inherits the glow of the note in front.
Three more shapes, all from Paramore – Misery Business (`data/missery.mp4`, untrimmed, one break, results screen
516 notes; we had 512, now 516): (1) **tinted, glued**: over the blue lane the grey triangle reads as sat. 0.18–0.33,
so a pale tail (sat. < 0.35, at least one of the 2 frames bright ≥ 120 – the first is a darker blend) after a
clearly coloured note (> 0.6) is split too when the tail is ≤ 0.12 s (a hold beam is tinted but long);
(2) **behind a gap** (`_split_gap_lifts`): the triangle is its own pulse but starts < `merge_onset_s` after the note
and was merged into it; it is tinted by the lane (pink over red, sat. 0.2–0.5), so a merged part that is short,
bright, as strong as a note and paler (median sat. < 0.5) than the coloured note before it (≥ 0.6) is a lift
(glowing notes split by a glint, a blue note's pale rim and hold beams stay merged); (3) a triangle further behind
(gap > 80 ms) is already a separate note, but its pale colour marks it as glowing (harmless: a phrase needs ≥ 2
notes). Every lift is timed like a note head (rise + head/2), like every note; chord grouping
(`chord_tol_s`) never joins two events in the SAME lane (a lift right behind its note used to vanish into it). Not handled: a lift behind a glowing (white) note – both parts are pale.
events.csv has a `lift` column.

## How detection works
A thin strip of each lane above the hit line; colour change over time → pulses (sub-frame edge interpolation). A hold
ends when the signal drops below `fall_fraction` × peak (afterglow ignored). Note head length = median of short pulses.
Onsets within 30 ms form a chord. Pulses in the same lane starting less than `merge_onset_s` apart are one note
(pale rim + body, or head + hold) and are merged; whiteness is the minimum over the heads of all parts (otherwise the
white rim of a blue note looks like a glowing note). The signal is half mean, half maximum colour change over R, G, B
(`signal_mix`), otherwise dark red notes (signal ~40) fall below the threshold.
Time → beats via the tempo (`--bpm`, or `auto` = fit of the beat-line grid; works when only some lines are visible).

## History of the extraction fixes (Die With A Smile)
(1) The coloured hold beams crossed the scan row at y 760 → false notes/holds and split phrases; (2) blue notes split
into a one-frame white rim + body → double notes and false glowing notes; (3) MIDI taps were read as 1/16-beat holds;
(4) four dark red notes were below the threshold – found by the overlay log (F presses at the same places in two runs
with no note in the chart). Phrase note counts (8, 9, 4, 3, 9, 8, 7, 6, 4, 8, 6, 5) were verified visually on a
"time image" of the scan row (rows at y 640 stacked over time).

## Overlay
`songs/SONG/overlay.json` holds notes and activations (times from the first note); start it with
the shared launchers in the repo root: `sh overlay.sh SONG` (WSL) or `.\overlay.cmd SONG` (no name = newest
song; overlay.ps1 `-Song NAME` / `-Json path`). Nothing is generated per song. `overlay.ps1` (Windows PowerShell 5.1, WinForms + C# via Add-Type, nothing to install):
always on top, click-through, F8 get ready, F10 close. Sync = first press of D/F/J/K/L after F8, then a search over clock offsets
(±0.5 s) for the one where most of the last 24 presses hit a note in the SAME lane (60 ms), refined by the median
residual (the Overdrive key counts as any lane). The older nearest-note fit drifted by 150 ms on dense 4 Raws. Shows "play the <colour> note with SPACE",
a mini highway or (`-Compact`) a small window right of the highway with 3–2–1–NOW. Audio count-in: low tone 4 s before
(`-WarnS`), 3 clicks every 2 beats (`-CountClicks`/`-CountEvery`; clicks on every beat were too fast at 158 BPM) and a
high tone on the note; `-AudioLeadMs`, `-NoSound`. With `-Log` it saves `overlay_log_*.csv` (press times) next to the JSON. After F10 it prints a console report
(notes matched to a press in the right lane within 100 ms, counted only up to the last press; every activation
+/- ms OK/early/late/not pressed; planned score). Lifts played by releasing a key are not logged, so they count as
unmatched. `-ReplayLog overlay_log_X.csv` prints that report for a saved log without the game. Test without
the game: `-DemoAt 32 -DemoShot x.png`. The game must run in Windowed Fullscreen. The on-screen texts are in English.

## Next steps (ideas)
1. Tempo map for songs with tempo changes (Basket Case drifts 170 → 179 BPM; the warning exists).
2. Robust plans: prefer plans whose windows do not end within a few ms of a note.
3. Overlay settings file; automatic lane detection for other resolutions or band mode.
4. Tests for the newer features (merge, signal_mix, MIDI taps, chords, overlay export).
5. Later: squeeze, band Overdrive stacking, a 6/8 song, point values for lead/drums.

## Environment
Locally (Claude Code on Windows) the video is available and OpenCV runs via `wsl -e python3`, so detection can be
debugged directly (frame crops, signals). In the cloud there is no video – only synthetic data and outputs from the user.
