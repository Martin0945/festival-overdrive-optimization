# CLAUDE.md – festival_od (Fortnite Festival Overdrive optimizer)

Talk to the user in Czech, briefly and to the point. Do not guess game numbers or rules; verified and unverified ones
are kept apart below. Do not provide or look for ways to extract notes from encrypted game files. Charts come either
from a `.mid`/`.chart` supplied by the user or from extraction of the user's own screen recording (module `video`).

## Goal and usage
Find where to activate Overdrive for the highest score: video → chart → DP optimizer → overlay cues while playing.
- `python3 -m festival_od data/SONG.mp4 [--timesig 3/4] [--name X] [--debug]` → `songs/TITLE_INSTRUMENT/`
  (overlay.json, plan.txt; `--debug` adds chart.mid, events.csv, phrases.png). With a `.mid`/`.chart` it only optimizes.
  A live capture `data/live_*.fcap` (overlay `-Learn`) is analysed the same way. plan.txt lists the song's `-Learn`
  captures (`Learn captures:`); a good take (results screen matches, no WARNING) deletes the older ones
  (`tidy_captures`), a failed take keeps them. Plan-run (`-Log`) and `-CaptureTest` captures are never deleted.
- Two plans per song: `overlay.json` = highest score, `overlay_safe.json` = **safe plan** (`safe_spots` in
  optimizer.py): activations only while a long note is held (≥ 0.2 s from its ends and from other notes) or on the
  first note after a gap of ≥ `--safe-pause` s (default 0.5, any gap between notes, not only breaks) – the
  user's own habit. The safe plan never loses Overdrive (`_wastes`: a phrase completed on a full bar, or during a
  window while the bar is above 75 % – seen in game on Misery Business). If the bar is full and no such calm spot
  comes before the next phrase completes, any spot is allowed ("full"), without a loss if possible. `.mid` input: `--safe`.
- Third plan `overlay_robust.json` (**robust**, `robust_s` in Optimizer, `--robust-ms`, default 50): the DP takes
  the worst case of an Overdrive press up to ±50 ms off. A press on a note still plays that note (verified rule), so
  only the window end moves; off a note the start moves too. An early press must still come after the phrase
  that fills the bar. plan.txt shows all three scores and the worst case of the optimal and the robust plan.
- Overlay: `sh overlay.sh SONG` (WSL) or `.\overlay.cmd SONG` (no name = newest), `-Safe` / `-Robust` = those plans. F8 get
  ready, F10 close (report). A hold activation is cued at its target time ("press SPACE while holding ...");
  activating during a hold is the user's practice, its exact scoring (hold ticks after the press doubled) is assumed.
- Tests: `python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all` (40 tests, all pass).
- Environment: Windows + WSL; OpenCV runs via `wsl -e python3` (`opencv-python-headless numpy`). Videos in `data/`,
  outputs in `songs/` – both git-ignored. Nothing is generated per song; debug files only behind `--debug`.

## Layout (`festival_od/`)
- `model.py` (`Rules` from `config.json`, `Note`, `Chart`), `parsers.py` (MIDI/.chart; notes 96–100, phrase = 116;
  MIDI notes < 1/8 beat are taps), `optimizer.py` (DP over "first unused phrase"; activation candidates: just before a
  note, window end at a note, earliest moment), `__main__.py` (CLI, whole pipeline).
- `video/`: `extract.py` (video → Chart), `signals.py` (detection, song states, lifts, chart building, tempo check),
  `hud.py` + `ocr.ps1` (song name and results screen via Windows OCR), `capture.py`, `midiwriter.py`, `debug.py`,
  `calibrate.py`, `video_config.json`, `source.py` (image source: video or `.fcap`; `press_offset`), `tofcap.py`
  (video → `.fcap` with the live strips, to check the live pipeline without the game).
- `screencap.cs` – live capture for the overlay (v0.6): DXGI Desktop Duplication (GDI BitBlt fallback, ~7 fps, only
  for emergencies), `Recorder` (strips → gzip `.fcap`, keys too), `LiveOnsets` (notes on the scan row for the sync).
  Compiled together with overlay.ps1's C# in one Add-Type (the using lines are merged).
- `overlay.ps1` – Windows overlay (PowerShell 5.1, WinForms, nothing to install). On-screen texts in English.

## Game rules – VERIFIED by the user (Tap Vocals)
- Overdrive is measured in **beats**: full bar = 32 beats; one completed phrase (all glowing notes hit) = +25 %;
  25 % is enough to activate; a phrase completed during an activation extends it by 25 %. Score ×2.
- The Overdrive key activates AND plays the note it lands on (that note is already doubled).
- Multiplier +1 every 10 notes (11th note at ×2); max 6× vocals/bass, 4× lead/drums.
- A hold counts as one note for the streak; hold points are added.
- Every note of a chord scores and counts separately (`chord_notes_separate`, verified on Beanie).
- Perfect/Good is not distinguished (user's choice).

## Rules – CALIBRATED (not verified)
`config.json`: note_points 34.49, sustain_points_per_beat 24.70, min_sustain_beats 0 (a 1-beat minimum gave 11 %
error), max_multiplier 6. Its `instruments` section overrides per instrument (`Rules.load(path, instrument)`, the
instrument comes from the HUD; `.mid` input: `--instrument`): **Lead** 4x, 33.34 per note, **12.10 per hold beat**
(half of Tap Vocals) – fit of 61 HUD score samples of the flawless Sunflower run (53 % Perfect), within 0.7 % after
the first samples; base model 48,170 vs game 48,059. Drums: 4x, points not measured; Bass: not measured. The scoring document's 30 / 12 / 1 is wrong.
The model is within about ±2 % of played runs; the cause of the error is unknown (Good < Perfect was tested on Basket
Case and is NOT confirmed). To find it: record a run with Overdrive and compare the score after every activation.
Played runs with the overlay (2026-12-03, `-Log`; "model" = the chart scored with the logged Overdrive presses, so the
press timing is taken out – it cost 0 to 0.3 %): Die With A Smile best plan 155,407 vs model 158,007 (−1.6 %, 54 %
Perfect); Basket Case best plan 64,612 vs 66,592 (−3.0 %, 46 % Perfect; the earlier run with 59 % Perfect was
−0.8 %); Misery Business safe plan 141,160 vs 144,737 (−2.5 %, 57 % Perfect). Tap Vocals: the game is always 1.6–3 %
below the model. Lead with the Tap Vocals values was 12 % too high (Sunflower flawless 48,059 vs 54,861) → Lead
values above; with them the robust-plan run (1 miss, late first press that swallowed phrase 2) is 58,308 vs model
60,880 without the miss (a miss costs ~2,000–2,600 here).

## Detection (`video_config.json`, 1920×1080, 60 fps)
- Scan row **y 640** (hold beams reach y≈720 and caused false holds at y 760); five 10 px lane strips at
  x 751/858/965/1072/1178; thresholds hi 70 / lo 20 raised to 4× lane noise (animated background on 4 Raws);
  signal = half mean, half max of R/G/B change (dark red notes); hold ends below 0.25 × peak.
- Pulses in one lane starting < 80 ms apart are one note (blue notes have a one-frame white rim); whiteness = minimum
  over the parts. Onsets within 30 ms in DIFFERENT lanes form a chord. Notes are timed at rise + head/2.
- The game can draw the highway black for one frame (Die With A Smile 0:18.87 → a false note): runs of ≤ 2 frames
  with all lanes near black are replaced by the previous frame (`drop_black_frames` in capture.py).
- Song states: ≥4 of 5 hit-line rings visible (y 870) = highway; Esc menu detected by the navy top bar + "SONG MENU".
  Only highway frames are analysed; a pause within 1 s of notes is a warning (the image is frozen under the menu).
- **Lift notes** (triangle right behind a note, same lane, counts as a normal note): grey tail (sat. < 0.18); tinted
  tail over blue (sat. < 0.35, ≤ 0.12 s); or a short, pale, bright part merged from a separate pulse
  (`_split_gap_lifts`). Not handled: a lift behind a glowing (white) note.
- Lost phrases: the Overdrive bar (y 903/905) must jump +10 % after a phrase's last note, otherwise a warning.
- Tempo: `--bpm auto` fits one constant grid to the beat lines; `tempo_drift` checks 20 s windows. Only when a
  window deviates, `fit_tempo_map` numbers the beat lines (each counted from its neighbour with the local period,
  off-grid lines dropped, beats across a break rounded) and fits a continuous piecewise-linear beats(t) with a knot
  every 10 s, merging pieces within 1 %. Constant songs keep one tempo (unchanged). Basket Case: 169.6 → 176–179 BPM;
  its beat lines were up to 10.8 beats off the constant grid, 0.18 with the map. The tempo inside a break is a guess.
- HUD (`hud.py`): artist/title/instrument OCR'd from fixed crops (white-text mask; scrolling titles are stitched from
  frames inside the highway runs). Optional results-screen check (STATS panel, value cells read separately at x3
  and x2 – "461" was read only at x2, missed = total − perfect − good) → WARNING when the total differs.

## Recordings (`data/`, all match the game's note count)
| Video | Song | Notes |
|---|---|---|
| missery.mp4 | Paramore – Misery Business, Tap Vocals, 172.97 BPM | 516 (results screen) |
| noname_song_lead.mp4 | Post Malone – Sunflower, Lead, 89.99 BPM | 339 (results screen) |
| basket_case.mp4 | Green Day – Basket Case, Tap Vocals, 170 BPM (tempo drift) | 226 (results screen) |
| die_with_a_smile.mp4 | Lady Gaga, Bruno Mars – Die With A Smile, Tap Vocals, 3/4 (or 6/8, sheet music differs), ~158 BPM beat lines | 461 (results screen, 1 missed) |
| basket_case_failed.mp4 | phrase 2 broken on purpose (lost-phrase test) | – |
Also measured earlier: Beanie (138.12 BPM, 138 notes incl. 14 chords), 4 Raws (144 BPM, 546 notes). When testing,
use the four recordings with a results screen. Die With A Smile: Overdrive = 32 beat lines (verified earlier), so if the
song is 6/8, the game counts the eighth-note lines (an inference, not checked otherwise); the time signature only
changes measure numbers.

## Live capture (v0.6)
- `.fcap` = gzip: JSON header line (regions, `mode` learn/play/test, `lane_vk`, `od_vk`), records `<u8 id><f64 t>` + BGR bytes, id 255 = key
  (`<u16 vk><u8 down>`). Strips and rates in `video_config.json` `capture_regions` (scan row every frame, rings 10 fps,
  HUD title 5 fps for 80 s of highway, results 0.5 fps after the song) – ~40–50 MB per song. Frames are a 1920×1080
  canvas with the latest strip of every region pasted in (rows repeated over `step`), so detection is unchanged.
- Checked on the 4 recordings via `tofcap`: same notes (times within 1 ms), phrases, HUD name, results check; scores
  within 25 points; play/break edges ±0.2 s (rings at 10 fps, every 4th row).
- `travel_s` (scan row → hit line): ~0.40 s from the rings (±20 ms, too noisy), the same on 173 and 90 BPM songs
  (note speed constant). The real value comes from key presses in a `-Learn` capture (`press_offset`, ≥ 30 presses)
  → `songs/settings.json` (only from a `mode: learn` capture; plan runs only print it), which the overlay prefers over `video_config.json`. In game (Alien Boy `-Learn`, 297
  presses): **0.294 s** – the ring estimate was 0.1 s too high (presses include the player's own timing).
- `LiveOnsets` vs Python on 3 captures: no false notes, 86–94 % of notes (chords of 3+ lanes and lifts dropped),
  +4 ms. DXGI on the desktop: 0.5 ms per frame.
- In game (2026-12-04): `-CaptureTest` 57 fps. Alien Boy `-Learn` 49 fps = the game's own frame rate (even ~20 ms
  frame steps), with a ~70 ms stall every ~5.05 s (not from our code: the last CaptureTest had none). Stalls split
  holds into two notes (309 vs 303) → `detect_pulses` treats only gaps ≥ 0.25 s as cuts. Then the capture equals the
  OBS video: 303 notes, same holds/phrases/glowing notes, onsets ±13 ms (IQR), hold ends ±20 ms, base score −0.3 %.
- First plan run with screen sync (Alien Boy, `-Log`, 99.5 fps): the sync locked (first note missed, fixed by
  `Resync`), but the overlay was 0.68 s late – the window had its own stopwatch, started after the capture's. Now
  one clock (`OdOverlay.Clock`) for window, key hook and capture. Re-test (best plan, 101.6 fps, 1 miss): all 8
  activations on time (+19 to +60 ms, one −19 ms), presses vs screen notes median −10 ms over 269 presses.

## Overlay
Sync from the screen (default when DXGI works and the screen is 1920×1080): the first live note sets the clock
(+ `travel_s`), later notes go through the same lane matching as key presses (±2 s until 8 notes match, then ±0.5 s;
with 12+ notes and no fit, up to 30 s later in the chart for a false first onset, 3/4 of the notes must fit);
presses are only logged and the report shows their offset against the screen clock. Until the screen shows a note,
presses run the clock (game on another monitor ...); the first screen note takes over. Replayed on the Alien Boy plan
run (false onset 3/8/25 s early, screen notes only after 10 s, keys only): song start within 4 ms in every case. `-NoCapture` or no capture → key
sync: first D/F/J/K/L press after F8, then the clock offset (±0.5 s) where most of the last 24 presses hit a note in
the same lane (60 ms). Overlay windows stay off the captured strips (hiding them from the capture with `SetWindowDisplayAffinity` cut the
capture to 5 fps in game). DXGI raises the GPU scheduling priority like OBS (in-game capture was 17-30 fps without). `-Compact`, `-Log` (press log next to the JSON), `-ReplayLog`, `-DemoAt/-DemoShot` (test
without the game), audio count-in options. The game must run in Windowed Fullscreen. Lifts played by releasing a key
are not logged.
