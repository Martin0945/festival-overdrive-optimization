# CLAUDE.md – festival_od (Fortnite Festival Overdrive optimizer)

Talk to the user in Czech, briefly and to the point. Do not guess game numbers or rules; verified and unverified ones
are kept apart below. Do not provide or look for ways to extract notes from encrypted game files. Charts come either
from a `.mid`/`.chart` supplied by the user or from extraction of the user's own screen recording (module `video`).

## Folders (since 2026-12-17)
`FestivalOD\` = the built program (start `FestivalOD.exe`), `songs\` = plans, `recordings\` = videos and captures (was `data`),
all three git-ignored; `source\` = all code: `app\` (C#), `festival_od\` (Python), `build.cmd`, `festival_od.spec`,
`requirements.txt`, `overlay.cmd`; `source\build\` = temporary files and the zip. **Python commands run in `source\`**,
paths below without a folder are relative to it.

## Goal and usage
Find where to activate Overdrive for the highest score: video → chart → DP optimizer → overlay cues while playing.
- `python3 -m festival_od ../recordings/SONG.mp4 [--timesig 3/4] [--name X] [--debug]` → `songs/TITLE_INSTRUMENT/`
  (overlay.json, plan.txt; `--debug` adds chart.mid, events.csv, phrases.png). With a `.mid`/`.chart` it only optimizes.
  A live capture `recordings/live_*.fcap` (overlay `--learn`, or a song learned in the automatic mode: both `mode: learn`)
  is analysed the same way. plan.txt lists the song's learn captures (`Learn captures:`); a good take (no WARNING, no phrase from
  another take, exact note count or no more `missing` than the `ok` plan before it: `replaces_captures`) deletes the older ones
  (`tidy_captures`), a failed take keeps them. Plan-run (`--log`) and `--capture-test` captures are never deleted.
- **Plan status** (v0.7, in every `overlay*.json` with `phrases` [start, end in s] and `lost` [phrase numbers]):
  `ok` = note count matches the results screen (1–2 missing notes accepted since 2026-12-16, user's choice: `MISSING_OK`,
  stored as `missing`; extra notes are not) and no WARNING; `unchecked` = no results screen, no WARNING;
  `incomplete` = any WARNING (lost phrase, wrong count, pause near notes, song left from the pause menu). A JSON
  without `status` counts as incomplete when its plan.txt has a WARNING line, else ok. The last line printed is
  `RESULT {json}` (folder, title, status, notes, phrases, message) – the overlay reads it.
- **Merging takes** (`video/merge.py`, `--merge FILE...`; a `--learn` capture merges the song's listed captures by
  itself): a note glows if it glowed in any take; a phrase is lost only if no take that shows it in that length
  has the bar jump. Takes are paired note by note with a running offset (two recordings of Basket Case differ by
  −59…+45 ms around the best shift and drift ~40 ms in 40 s; 100 ms pairing window); below 90 % paired notes a
  take is not used (another chart). A capture analysis that ranks below the folder's plan (incomplete < unchecked
  < ok; between two `ok` plans more `missing`: `keeps_plan`) keeps the old plan; a merged plan keeps all its captures.
- Two plans per song: `overlay.json` = highest score, `overlay_safe.json` = **safe plan** (`safe_spots` in
  optimizer.py): activations only while a long note is held (≥ 0.2 s from its ends and from other notes) or on the
  first note after a gap of ≥ `--safe-pause` s (default 0.5, any gap between notes, not only breaks) – the
  user's own habit. The safe plan never loses Overdrive (`_wastes`: a phrase completed on a full bar, or during a
  window while the bar is above 75 % – seen in game on Misery Business). If the bar is full and no such calm spot
  comes before the next phrase completes, any spot is allowed ("full"), without a loss if possible. `.mid` input: `--safe`.
- Third plan `overlay_robust.json` (**robust**, the overlay's default since 2026-12-16 – user's choice, `robust_s` in Optimizer, `--robust-ms`, default 50): the DP takes
  the worst case of an Overdrive press up to ±50 ms off. A press on a note still plays that note (verified rule), so
  only the window end moves; off a note the start moves too. An early press must still come after the phrase
  that fills the bar. plan.txt shows all three scores and the worst case of the optimal and the robust plan.
- Overlay: `FestivalOD.exe SONG [options]` (or `source\overlay.cmd`, which only starts it); **no name = automatic mode** (v0.7, section below;
  with `--no-capture` or no screen capture: the newest song). Robust plan by default (the best one where a
  song has no robust plan), `--best` / `--safe` = those plans, `--json FILE` = that file. F8 get
  ready, F10 close (report). A hold activation is cued at its target time ("press SPACE while holding ...");
  activating during a hold is the user's practice, its exact scoring (hold ticks after the press doubled) is assumed.
- Tests: `python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all` (79 tests, all pass, in WSL and with
  the Windows Python). The
  overlay has no unit tests: replay a capture as the screen, `FestivalOD.exe --replay FILE.fcap --fast --no-sound`
  (prints song start / recognition / end; `--no-ocr` = notes only, `--songs-dir DIR` = other plans, without
  `--replay-fast` in real time with the window, `--replay-keep --takes-dir DIR` = the take is kept and analysed).
- Environment: Windows + WSL; OpenCV runs via `wsl -e python3` or the Windows Python 3.13 (`requirements.txt`; **OpenCV
  must stay < 5**: 5.1 converts video frames to RGB differently, notes moved by up to 59 ms). Videos in `recordings/`,
  outputs in `songs/` – both git-ignored. Nothing is generated per song; debug files only behind `--debug`.

## Layout (`festival_od/`)
- `model.py` (`Rules` from `config.json`, `Note`, `Chart`), `replan_check.py` (re-plan check vs C#), `parsers.py` (MIDI/.chart; notes 96–100, phrase = 116;
  MIDI notes < 1/8 beat are taps), `optimizer.py` (DP over "first unused phrase"; activation candidates: just before a
  note, window end at a note, earliest moment), `__main__.py` (CLI, whole pipeline).
- `video/`: `extract.py` (video → Chart: `read_take` = one recording up to its notes and phrases, `chart_of` = chart
  from a take plus the takes to merge), `merge.py` (pairs the notes of two takes), `signals.py` (detection, song states, lifts, chart building, tempo check),
  `highway.py` (notes from the lanes' columns of a learned take), `hud.py` + `ocr.ps1` (song name and results screen via Windows OCR), `capture.py`, `midiwriter.py`, `debug.py`,
  `calibrate.py`, `video_config.json`, `source.py` (image source: video or `.fcap`; `press_offset`), `tofcap.py`
  (video → `.fcap` with the live strips, to check the live pipeline without the game).
- `app/ScreenCap.cs` – live capture for the overlay (v0.6): DXGI Desktop Duplication (GDI BitBlt fallback, ~7 fps, only
  for emergencies), `Recorder` (strips → gzip `.fcap`, keys too; one file per take, the capture thread runs on between
  takes), `LiveOnsets` (notes on the scan row for the sync), `SongWatch` (song start / end), `HudLook` (white-text
  share, pause menu, OCR images), `FcapReplay` (a `.fcap` as the screen, for tests).

## Application (v0.8, first in game 2026-12-17: three songs in a row ended and followed by themselves, Fat Lip learned: 492 notes, then 4/4 activations on time) – `app/*.cs`, `build.cmd`
- The exe runs = it cannot be replaced: never stop the user's program, rename it (`FestivalOD.old.exe`) and build; `FOD_OUT=build\test` builds elsewhere.
- `build.cmd [--no-analyze | --zip]` → `..\FestivalOD\FestivalOD.exe` (the built-in csc.exe: **C# 5 only**, WinRT from the
  `.winmd` files) + `analyze\` (PyInstaller, `festival_od.spec`, entry `frozen.py`) + the zip (`build\`).
- Icon `app\icon.ico` (user's choice: a bolt over the highway, no rounded square; under 40 px the same with bolder notes), for the
  exe, the window and the tray.
- The old scripts `overlay.ps1` / `overlay.sh` were deleted on 2026-12-17 (in git up to v0.8.0-beta); their option names
  (`--no-sound`) still work. `*.cmd` files have CRLF line ends.
- Files: `Program` (modes), `Options` (defaults + command line, `--help`), `Settings` (`settings.json` next to the exe),
  `MainForm` + `Controls` (no argument or `--window`; dark look, song list, settings, tray, the silent `Toast`), `AutoMode` (start / stop of the automatic
  mode), `Capture`, `Ocr`, `Analyses` (runner: packed exe → Windows Python with OpenCV → WSL), `AppPaths`, `Log` (every
  line to the terminal); `SongPlan`, `SongMatch`, `OdOverlay`, `LearnForm`, `CapTestForm` = the overlay itself. On-screen texts in English.
- **The window is for everyday use (user's choice, 2026-12-17): little information** – no note counts, dates, activation times,
  log or status words; only title, artist, instrument, score, "Learn again" for an incomplete plan. A
  click on a song = its page (scores of the three plans and without Overdrive, number of activations). A search box above the list
  (Ctrl+F; the cross or Esc clears it and brings back the selection and scroll from before; title, artist, instrument, case and accents ignored). Setting "Show new plan" (`plan_badge`, `--no-plan-badge`,
  default on, user 2026-12-18) hides only the badge, the plan changes all the same. **Debugging = Log mode**
  (setting `keep_log`, the same as `--log`): `logs\log_*.txt` with every line of the program and every OCR reading, the key log
  (`songs\NAME\overlay_log_*.csv`) and the strips of advised songs (`recordings\`, replay them with `--replay`); else `plan.txt`. No notification sound (Windows balloons have one: own `Toast`).
  On screen: robust = "Balanced", best = "Highest score", safe = "Calm moments only". Count-in, audio lead, warning, logs
  and folders are only in `settings.json` / on the command line.
- Folders: next to the exe when a `songs\` folder is there, else the project it sits in, else next to the exe. **An (empty)
  `FestivalOD\songs` would switch the development build away from the project's songs.**
- Settings are saved 0.6 s after a change and apply after the song (the overlay restarts in Waiting). "Learn again next time" = folder names in
  `learn_again`; the song is recognised, then learned as with F8, and the mark goes when its take is done.
- Tests: `--replay FILE --fast` = the automatic mode on a capture, as text;
  `--settings FILE --songs DIR --takes DIR [--replay FILE [--keep]] [--shot BASE]` = the main window on test folders, a
  picture of both pages (with `--fast` the window never ends). The sizes follow the Windows scaling by hand (`Px`): the process is DPI aware for the capture.
- Windows vs WSL vs packed exe (4 recordings, 2 captures): identical `overlay*.json`. Video frame times are rounded to
  1e-9 s: OpenCV versions differ in the last bits and the 0.15 s beat-line limit is exactly 9 frames.
- Package outside the repo, PATH = System32 only: Alien Boy learned (303 notes, results match) and recognised, no WSL used.

## Game rules – VERIFIED by the user (Tap Vocals)
- Overdrive is measured in **beats**: full bar = 32 beats; one completed phrase (all glowing notes hit) = +25 %;
  25 % is enough to activate; a phrase completed during an activation extends it by 25 %. Score ×2.
- The Overdrive key activates AND plays the note it lands on (that note is already doubled).
- Multiplier +1 every 10 notes (11th note at ×2); max 6× vocals/bass, 4× lead/drums.
- A hold counts as one note for the streak; hold points are added.
- Every note of a chord scores and counts separately (`chord_notes_separate`, verified on Beanie).
- Perfect/Good is not distinguished (user's choice).
- A lift note (triangle) is played by pressing OR by releasing its lane key (user, 2026-12-18).

## Rules – CALIBRATED (not verified)
`config.json`: note_points 34.49, sustain_points_per_beat 24.70, min_sustain_beats 0 (a 1-beat minimum gave 11 %
error), max_multiplier 6. Its `instruments` section overrides per instrument (`Rules.load(path, instrument)`, the
instrument comes from the HUD; `.mid` input: `--instrument`): **Lead** 4x, 33.34 per note, **12.10 per hold beat**
(half of Tap Vocals) – fit of 61 HUD score samples of the flawless Sunflower run (53 % Perfect), within 0.7 % after
the first samples; base model 48,170 vs game 48,059. Drums: 4x, points not measured; Bass: not measured. The scoring document's 30 / 12 / 1 is wrong.
**A note gives exactly 30 (Good) or 36 (Perfect) x the multiplier** (Tap Vocals, measured 2026-12-18 from the HUD score around
84 single taps on Misery Business and Basket Case: every one 30.0 or 36.0 x mult, nothing else; the same as a Reddit table
of r/FortniteFestival). So the fitted 34.49 a note is the mean of a ~75 % Perfect run; at the usual 46-59 % Perfect the notes are
worth 32.8-33.5, which explains most of the game being 1.6-3 % below the model (Basket Case 46 % Perfect -3.0 %, 59 % -0.8 %).
Not changed in config.json yet (the user's earlier choice: Perfect/Good not distinguished).
**Hold points are per beat, not per second** (checked 2026-12-18 on the videos: HUD score read by digit templates just before
and after every hold with no other hold in it, taps inside subtracted, Overdrive windows left out): Tap Vocals on 5 songs at
130-173 BPM, 72 holds, the tail gives 24.3-27.8 per beat (one line: 26.6 x beats - 4), per second it would be 53-78 and grow with
the tempo; Sunflower (Lead, 90 BPM, 9 holds) 13.0 per beat (config 12.10). 4 Raws left out (5 short holds at 1x, too noisy).
The model is within about ±2 % of played runs; the error comes mostly from Perfect (36) vs Good (30), see above (an earlier test on Basket
Case had not shown it).
Played runs with the overlay (2026-12-03, `--log`; "model" = the chart scored with the logged Overdrive presses, so the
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
- A short pulse on a beat with two other lanes lit is a beat line, unless it is as strong as a typical note (≥ 0.85 of
  the median peak of the lane's pulses off the beat, of all lanes' when it has < 5: beat lines must not set it): three real notes were lost on Bling at 0.97–1.07, the false ones on 4 Raws reach 0.74.
- Pulses in one lane starting < 80 ms apart are one note (blue notes have a one-frame white rim); whiteness = minimum
  over the parts. Onsets within 30 ms in DIFFERENT lanes form a chord. Notes are timed at rise + head/2.
- The game can draw the highway black for one frame (Die With A Smile 0:18.87 → a false note): runs of ≤ 2 frames
  with all lanes near black are replaced by the previous frame (`drop_black_frames` in capture.py).
- Song states: ≥4 of 5 hit-line rings visible (y 870) = highway (hit flashes hid two rings for 0.33 s on Bling: a
  dropout under 1 s in which ≥ 2 rings stay is no break; it cost ~15 notes); Esc menu detected by the navy top bar + "SONG MENU".
  Only highway frames are analysed; a pause within 1 s of notes is a warning (the image is frozen under the menu).
- **Lift notes** (triangle right behind a note, same lane, counts as a normal note): grey tail (sat. < 0.18); tinted
  tail over blue (sat. < 0.35, ≤ 0.12 s); or a short, pale, bright part merged from a separate pulse
  (`_split_gap_lifts`); or by **shape** (`_narrow_tail`, any colour, glowing notes too): a note fills the lane, the
  triangle only its middle (±26 px), so the sides (`sample_profile`, ten 10 px columns per lane) go dark ≥ 40 ms
  before the centre, with a flat base. Sparks under a hit glowing note are thin streaks of ≤ 33 ms; pulses over
  0.2 s are holds. Found 10 lifts missed on Bling-Bang-Bang-Born (4 behind glowing notes), nothing false on the
  other 9 recordings.
- Lost phrases: the Overdrive bar (y 903/905) must jump +10 % after a phrase's last note, otherwise a warning.
- **A phrase can be one chord** (Lead, Waka Waka 2026-12-19): a lone glowing 2-note chord made the bar jump +25 %; the phrase minimum
  (`min_phrase_notes` 2) counted chords as one note and dropped four such phrases (5 of 9 found). The plan then counted on less
  Overdrive: three needless "new plans" when the screen bar was higher, and a phrase completed on a full bar. Now the notes of a chord
  count, except a lone pale chord <= 0.15 s behind a chord in the same lanes (its lifts: Imperial March had four). All other takes and
  videos: no change. The misses the ring read during Waka Waka's second Overdrive were real (presses 105-130 ms off the chart).
- Tempo: `--bpm auto` fits one constant grid to the beat lines; `tempo_drift` checks 20 s windows. Only when a
  window deviates, `fit_tempo_map` numbers the beat lines (each counted from its neighbour with the local period,
  off-grid lines dropped, beats across a break rounded) and fits a continuous piecewise-linear beats(t) with a knot
  every 10 s, merging pieces within 1 %. Constant songs keep one tempo (unchanged). Basket Case: 169.6 → 176–179 BPM;
  its beat lines were up to 10.8 beats off the constant grid, 0.18 with the map. The tempo inside a break is a guess.
- HUD (`hud.py`): artist/title/instrument OCR'd from fixed crops (white-text mask; scrolling titles are stitched from
  frames inside the highway runs; a text still in 95 % of the frames is averaged, not stitched: white bits of the
  stage made "Sum 41 cnnucn"). Optional results-screen check (STATS panel, value cells read separately at x3
  and x2 – "461" was read only at x2, missed = total − perfect − good) → WARNING when the total differs. The total
  is checked against the other cells (`results_from_votes`): a reading equal to Perfect + Good + Missed wins, else it
  must be at least the longest streak (itself misread once, "616" for 516) (Congratulations: "591" read once as "691" out-voted the right one; Missed "0 (0%)"
  is never read). Checked on all six results screens.

## Recordings (`recordings/`, all match the game's note count)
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
  (`<u16 vk><u8 down>`), id 254 = note (`<u16 length>` + JSON merged into the header: the automatic mode knows the
  `mode` of a take only at its end). Strips and rates in `video_config.json` `capture_regions` (scan row every frame, rings 10 fps,
  HUD title 5 fps for 80 s of highway, results 0.5 fps after the song) – ~40–50 MB per song. Frames are a 1920×1080
  canvas with the latest strip of every region pasted in (rows repeated over `step`), so detection is unchanged.
- Checked on the 4 recordings via `tofcap`: same notes (times within 1 ms), phrases, HUD name, results check; scores
  within 25 points; play/break edges ±0.2 s (rings at 10 fps, every 4th row).
- `travel_s` (scan row → hit line): ~0.40 s from the rings (±20 ms, too noisy), the same on 173 and 90 BPM songs
  (note speed constant). The real value comes from key presses in a `--learn` capture (`press_offset`, ≥ 30 presses)
  → `songs/settings.json` (only from a `mode: learn` capture; plan runs only print it), which the overlay prefers over `video_config.json`. In game (Alien Boy `--learn`, 297
  presses): **0.294 s** – the ring estimate was 0.1 s too high (presses include the player's own timing).
  `songs/settings.json` now holds 0.3175 s (785 presses, `live_20261204_202848.fcap`).
- **Highway speed** is a setting of the game; players keep one speed (user, 2026-12-17), so `travel_s` is measured while learning
  and stays. `press_offset` tries every travel from 0.1 to 1.2 s; the app uses a new value from the next song on
  (`NewTravelS`), before it needed a restart. The tempo and the plans do not depend on the speed.
  The user plays at track speed 1 (head on the scan row ~0.077 s, travel 0.309 s). Checked at speed 2 (Alien Boy, 2026-12-17,
  `live_20261217_201514.fcap`): travel 0.153 s, heads ~0.042 s = 2-3 frames; 8 of 303 notes were lost (dark outer lanes, peaks
  47-88). `detect_events` now sees the short heads (< 0.75 x `head_ref_s`) and runs again with the times scaled and a lower
  start threshold per lane (0.4 x its typical peak): 303 of 303, no false note, same phrases. The 0.4 is narrow (0.35: two
  false notes from the fading highway, 0.45: one lost) and comes from this one song. Eight recordings at speed 1 give the same plans as before. NOT checked: lifts at speed 2, speeds
  over 2 or under 1 (made-up data only: heads under `head_min_s` are recognised, a lane with < 5 strong notes takes the other
  lanes' typical peak). `spark_max_s` keeps the lift-by-shape limit at 0.034 s at any speed (a guess: sparks are an effect, not part
  of the highway; Alien Boy at speed 2 showed none), so lifts behind notes may be missed there.
- The travel is saved only when at least half of the lane presses match (`min_share`): real takes 98 %, random presses 6-16 %.
- `LiveOnsets` vs Python on 3 captures: no false notes, 86–94 % of notes (chords of 3+ lanes and lifts dropped),
  +4 ms. DXGI on the desktop: 0.5 ms per frame.
- In game (2026-12-04): `--capture-test` 57 fps. Alien Boy `--learn` 49 fps = the game's own frame rate (even ~20 ms
  frame steps), with a ~70 ms stall every ~5.05 s (not from our code: the last CaptureTest had none). Stalls split
  holds into two notes (309 vs 303) → `detect_pulses` treats only gaps ≥ 0.25 s as cuts. Then the capture equals the
  OBS video: 303 notes, same holds/phrases/glowing notes, onsets ±13 ms (IQR), hold ends ±20 ms, base score −0.3 %.
- First plan run with screen sync (Alien Boy, `--log`, 99.5 fps): the sync locked (first note missed, fixed by
  `Resync`), but the overlay was 0.68 s late – the window had its own stopwatch, started after the capture's. Now
  one clock (`OdOverlay.Clock`) for window, key hook and capture. Re-test (best plan, 101.6 fps, 1 miss): all 8
  activations on time (+19 to +60 ms, one −19 ms), presses vs screen notes median −10 ms over 269 presses.

## Automatic mode (v0.7) – in the game since 2026-12-16
- In game (2026-12-16, three songs in one run, `--log`): Congratulations and Alien Boy recognised from the text in
  4–5 s, Bling-Bang-Bang-Born from its notes in 4 s; Alien Boy 8/8 activations on time, Congratulations 6/8 (the
  other two were pressed one and two notes early by the player, the cue was right); F8 re-learning, a song given
  up after 20 s and started again, the analysis in the background. Bling: 851 of 878 notes → 876 after the lift and
  ring fixes; its phrase 3 was broken in both takes. The next take (F8)
  completed it and was merged with the listed one: 877 notes, no lost phrase, one note short (now `ok`: two
  glowing notes ~110 ms apart in one lane are one pulse; a pulse that long can also be one note).
- States (`OdOverlay`): Waiting → Listening (highway on, a take is open) → Advice (known song, any status: an
  incomplete plan is still safe to follow, the real bar holds at least the Overdrive it counts on – the user did
  not want to replay a song until it is perfect; the window says "plan incomplete, F8 = learn again") or Learning
  (unknown song, F8, or notes that do not fit the plan; F8 during advice of a plan with lost phrases keeps it for
  the countdown to them) → After
  (the take stays open for the results screen: closed after 3 OCR readings with "total notes" 2 s apart, at the next song,
  after 240 s, on F8 or F10) → Waiting. F8 in Waiting = the next song is learned again.
  **F9 = start over** (user, 2026-12-17): the take is dropped, back to Waiting; `SongWatch.Restart`: the next song starts when the highway comes back
  after >= 0.6 s, or at once when it appeared < 8 s ago (F9 pressed after the restart). Test: `--restart-at S`.
- `SongWatch`: start = ≥ 4 rings; end = highway gone ≥ 3 s AND no white text in the HUD title strip for ≥ 2 s
  (the title stays on during breaks) AND no pause menu (a pause freezes both timers). A song without a note is
  dropped; under 20 notes is no song. In game 2026-12-17 a bright stage after Alien Boy passed for the title's white text:
  the song never ended and the next one ran under "Done". So `EndCheck` (OdOverlay) sets `Recorder.SongOver` without the
  highway when the plan's last note is 2 s old, or 5 readings in a row show neither the artist nor the title read before
  (songs being learned), or after 60 s. Checked on 5 videos and 4 captures: no break ends a song (Basket Case: 28 s).
- Recognition (`SongMatch`), text first: the HUD is OCR'd once a second for the first 40 s (artist y 700–728, title
  728–762, instrument strip). The instrument must be the plan's and the title must be a known title, or a piece
  (6+ characters) of exactly one (the artist decides between several); two readings in a row must agree. A
  scrolling title is cut mid-letter and misread at the ends (Sunflower: "Inflower - Spider-Man: Into the"), so a
  piece of 16+ characters may have 3 wrong characters at each end, 4 in all. Notes as the fallback: at 10 / 15 /
  20 / 30 screen notes every chart is fitted (same lane within 60 ms, shift −2…+30 s); a chart wins with ≥ 80 %
  and the next one ≥ 25 points lower; at 20 notes several charts ≥ 80 % are one song in several folders (a
  titled folder, then the newest); undecided at 20 notes = unknown → Learning (the text may still name it).
  A song named by the text whose first 20+ screen notes never lock → "notes do not match the plan", learned.
- Only a learned song waits in After for its results; a known one ends at once, its take too (user, 2026-12-17; before, with `--log` it
  recorded up to 240 s more, so plan-run takes from now on hold no results screen).
- Takes: one `.fcap` per song, opened at the song start. Learning → `mode: learn`, analysed in the background
  (`Analyses`, one at a time), the RESULT line is shown and the plans are reloaded. Advice → kept (`mode: play`)
  only with `--log`, else deleted. F10 during a song drops its take (a part of a song is no chart).
- Replay of the six recordings (`tofcap` with the HUD strips recorded all the time, plans of 12 song folders):
  song start equal to Python's highway start in all six; the end comes 3–10 s after the highway (HUD fades);
  Basket Case's 28 s break does not end the song; first note within 4 ms of Python's. Text recognition after
  4.5 / 4.5 / 4.4 / 1.2 / 1.1 s (Alien Boy, Basket Case, Sunflower with its scrolling title, Misery Business, Die
  With A Smile); notes alone after 6.3 / 10.7 / 14.4 / 3.1 / 14.8 s. Without the song's own plan the best other
  chart fits 30–50 % of 20 notes → unknown; no song was taken for another. A plan named Alien Boy holding the
  Misery Business chart → "notes do not match" 12.7 s after the song start.
- End to end in real time (`--replay ... --replay-keep`, test folders): Alien Boy without a plan → take of 37 MB →
  analysed in the background → 303 notes, 8 phrases, results screen matches, 96,135 (video: 96,134) → "learned";
  replayed again → advice, first note within 4 ms, sync offset −15 ms. Basket Case against the plan of the broken
  take (76 notes, phrase 2 lost, left from the pause menu) → "its plan is incomplete, learning it again", window
  counts down to phrase 2 → new take merged with the old one (99 % of the notes paired) → 226 notes, 7 phrases,
  66,593 (video: 66,592), status unchecked only because that video shows STATS for under 2 s at its very end.
- **Only the game's window is read** (`GameWindow`, user's choice 2026-12-17: after a song the log and the take held pieces of the
  desktop): the window under the highway when the rings appear is the game; a text strip with another window over one of 3 points is black
  for the OCR and not recorded, after the song nothing is recorded then (0.3 s after the return it goes on). Replays have no window check.
- While analysing, the overlay and the main window show **percent** (user, 2026-12-18): `read_colors` prints "i/N frames" every 150
  frames, `Analyses.Percent` maps them to 3-82 % and the later log lines to 83/92/99 % (Cheap Thrills: 121 s with Python, 88 s packed;
  the frames are 80-85 % of it and grow evenly). Several merged takes read one file after another: it stays at 82 % for the others.
- The results strip is recorded every 2 s: STATS must stay open for a few seconds (the window says "reading the
  results ..." and goes back to Waiting when it has them).
- Captures made before v0.7 hold the HUD text only while the highway is on: replayed, their song "ends" at the
  first break. That is the old file, not the watch.
- First song learned in game (Congratulations, 2026-12-14, 102 fps): 590 notes, the game 591. The missing one:
  two notes in one lane ~70 ms apart (lane 4, 99.1 s) overlap on the scan row and make one pulse; the player's
  two presses hit both. Not fixed (1 note in 591).
- **Dense lifts (Imperial March, Lead, 2026-12-18): 964 of 1033 notes.** Groups of 4-6 notes in one lane within ~0.4 s, which the player
  played with 2 presses (min. 131 ms apart, the keys are polled every ms): most likely note, lift, note, lift, the lifts released. The scan
  row sees ~3 of them per group; 60 presses had no note in their lane (most at 2:00-2:20 and the last 20 s). Only 39 lifts were found.
  Key releases are recorded since then: a release (or press) with no note in its lane marks a missed lift. A second take (F8) had
  925 notes and paired with the first one only 86 %: the scan row is not enough there (note and lift ~0.1 s apart merge into one
  ragged pulse). So learned takes (`auto` / `learn`) keep the **lanes' columns** since 2026-12-18 (`Highway.Saved`, region `lanes`,
  while the highway is on): per row y 450, 452 ... 792 and lane the mean of the tracker's 3 px column and of 3 px at the lane's centre
  (a lift's triangle is only there), ~30-40 MB more per song. Python skips the region in the picture (`FcapSource.screen`), a replay
  puts it back for the tracker. The note travel is no longer saved from a take with a WARNING (these two moved it 316 -> 334 ms).
- **Notes from the whole highway** (`video/highway.py`, 2026-12-18): a note's bottom rim (B+G+R > 380) with its shadow under it
  (next row < 0.4 x the rim; a note's inner edges stay above ~0.65), rows y 470-720, mapped through the perspective to the time it
  crosses the scan row: one note gives the same time within ~7 ms in its ~70 frames (clusters split at 12 ms, >= 30 frames, a weaker
  one within 50 ms after another is a part of it). The track speed is fitted (sharpest times; Imperial March 0.96, made-up data at
  2 found). Every scan-row event takes the nearest free head of its lane within 80 ms (after the median shift, +32..+39 ms); a
  free head is added, unless the event next to it is a single short pulse (<= 60 ms: its own note, glowing notes in lane 4 come
  ~50 ms late on the scan row) or no event is within 1 s before and after it (flashes in Basket Case's break). Their glow comes from the
  colour 6-12 px above the rim where the head is at y >= 620 (min/max >= 0.68: glowing 0.71-0.98, others <= 0.10, the red lane
  0.64). **Lifts lying on a note** (`lane_lifts`): a run bright at the lane's centre only (centre - side > 150, 0.8-2 note
  heights tall) with a note's body right under it, >= 30 frames, not at a head; added only inside one long scan-row pulse of its
  lane (note + lift merged there; else the scan row saw the lift itself), glowing like that note. A "hold" with an added note
  inside it was two notes (its length is dropped: the MIDI round trip lost the note inside, 1024 -> 1012).
  Imperial March, the two takes with the columns: **1032 and 1034 of 1033** notes, 8 phrases each (the scan row alone: 959 and
  943; 9 lifts found in both takes were exactly the 9 notes missing). Basket Case and Misery Business through `tofcap --lanes`:
  nothing added, plans unchanged. A take with the columns is not merged with takes without them (their glow made
  false 2-note phrases: 14 phrases, 6 lost).
- The highway is saved only while a song is learned (`Recorder.LanesNow`: the automatic mode's state Learning, from the
  recognition on - the first 4-20 s of an unknown song are missing; `--learn` always), and the analysis drops it from the take
  when it added fewer than max(3, 0.5 %) notes (`drop_highway`, `source.drop_region`; the header keeps `highway_added`, so the
  take still counts as read with the highway).
- Not handled: learning from a run with Overdrive. Measured on the Alien Boy plan run against the video: 13 of
  the 14 missing notes are inside Overdrive windows, all in the outer lanes; glowing notes are paler there
  (whiteness 0.78 → 0.42, 4 read as not glowing); the bar check is void because the bar drains. Also not
  handled: two difficulties of one song and instrument (one folder).
- **Restart from the pause menu** (2026-12-18, NOT tried in game): in Advice the pause menu is watched (`WatchPause`); after it the first
  10 screen notes on the highway (more, up to 30, while undecided) are fitted to the song going on (the clock moved by the pause) and to
  the song's start (+-3 s). The start wins with 70 % of the notes and 3 more than going on: the advice starts over with the flawless
  plan, as after F9; going on moves the clock when needed. Test: `tofcap` pieces spliced (basket_case_failed paused at 55 s, then
  the song from its start: "started over", the misses at the same song times as the first time; basket_case with that pause put in
  at 60 s: "the clock is moved +1.24 s", song end 1.3 s later); 5 game takes and Misery Business: nothing.
  In game 2026-12-19 a restart while learning (No Scrubs) went unseen: the watch ran only with advice. Now also while a song is
  recognised or learned: the notes after the pause are fitted to the take's own first notes (`songStart`), 70 % = started over.
  The take gets a note record `{"start_from": t}` (`Recorder.StartFrom`, the pause's end) and `FcapSource` drops every record
  before it, keys too, so the analysis sees only the last try (spliced Basket Case: the same 173 notes and 5 phrases as the
  take alone, no pause warning; that old capture ends its song at the 28 s break).
- **Clean up** (settings, Recordings): the size of `recordings\` and of the `live_*.fcap` no song lists in its plan.txt
  ("Learn captures"), older than 30 min; the button moves those to the Recycle Bin (asks first, not during an analysis). Videos and
  other files stay. On 2026-12-18: 3.3 GB, 1.2 GB (28 takes) not needed.

## Frame on the highway (v0.9; measured 2026-12-17 on the 1080p videos, track speed 1)
- Perspective: a note crossing the scan row (y 640) at time 0 is at `y = -26 + 1018.46 / (1.5292 - t)`; fit of rows 450-780 on
  Alien Boy and Misery Business, 1-2 ms rms, the same camera on 4 Raws, Die With A Smile and Sunflower (Lead). Visible from
  y ~450 (t -0.61 s) to the rings (y 870, t +0.39 s); rows under 800 are spoiled by hit effects. Lane centres: y 640
  748/857/965.5/1073.5/1181, y 870 676/822/967/1112/1258, straight lines between. At another speed t is divided by the speed (an
  assumption, only the scan row was recorded at speed 2).
- Presses come at t 0.309, when the note is drawn at y ~808: the ring must use the screen time of the notes, not `travel_s`.
- **The highway stutters** (all notes together up to ~40 ms late, then they catch up), in the videos of the game; not checked in a
  live capture. So `NoteTracker` (`app/Highway.cs`) reads one thin column per lane every frame and looks for the real notes: the
  lateness of all visible notes (+-92 ms), then the target note's own (+-48 ms). It also learns the highway speed (first guess
  0.309 / `travel_s`; started at 0.84 or 1.24 of the right one it ended at 0.99-1.00 on Alien Boy).
- User's choice: only a rounded gold frame with the Overdrive key's name above it, no lane tint, **no line at the end of the Overdrive** (tried in
  game, useless). The frame goes when Overdrive is pressed; a hold activation has none.
- First run in game (2026-12-17, Alien Boy): the frame shook and was a little behind the note. Causes and fixes: (1) the capture gave
  67 pictures/s but only 59 new ones of the game - our own window makes extra ones, the old highway then looked late -> `Look` skips a
  picture with unchanged columns; (2) the raw lateness jumps (4 ms steps, single frames 16 ms) -> `Smooth`: median of 3, then 0.15
  per picture (15 x less shaking, the same distance from the note); (3) a guessed drawing delay -> `MarkPainter.Behind` finds our frame in the
  captured picture next to the note and `Lead` follows it. With a test screen 33 ms late it found 33-35 ms; on the real screen
  without the game 18 ms, rest +-4 ms. The report of a song says "The frame vs the note on the screen: ...".
- `MarkPainter`: own thread, one layered window, `DwmFlush`. The capture sees our windows, so the frame has gaps at the scan-row
  strips and the columns and fades out above the rings.
- Off: the setting "On the highway", `--no-marks`. Test: `tofcap --lanes` captures, `--replay FILE --fast --mark-log CSV` (the frame is painted
  into the replayed screen two pictures late). Alien Boy and 4 Raws (14 activations): frame vs note median 2.5-3 px, 99 % under 13 px.
- In game (2026-12-17, Alien Boy and Fat Lip): median 0 ms off the note, 10-90 % within -12..+17 ms, drawn 21-24 ms ahead; the user is content.
- Other frame rates (2026-12-18; the game ran at 99-104 fps in some earlier runs on the 60 Hz monitor, the frame was only tried at ~60):
  `Smooth`, the fading of `Late` and the target's own part count in time, not pictures (tuned at 60/s). The columns are read every 2nd
  row (`Region.Step` 2, was 4): with every 4th row both frame edges were seen in a third of the pictures, at 30/s never. `Behind`
  looks up to ~90 ms behind and ~60 ms ahead, in a column at 0.054 x (y - horizon) beside the note (clear of the text). Test: the
  videos' captures halved to 30/s (test screen 33 ms late): lead 65-67 ms (right: 66), 5-6 px off the note (was 10); at 60/s
  unchanged (2.5-3 px). Real screen without the game: seen in 124 pictures of 4 s (was 46), rest +-2 ms. Following the notes costs
  0.11-0.19 ms per picture, at most ~7 ms (the report: "Following the notes: ..."). NOT tried: a game above 60 fps with the frame.
- NOT checked: the game's fps with the frame, speed 2 from a real picture.

## Re-planning after a miss (v0.10, 2026-12-18; in game since 2026-12-18)
- **Multiplier ring** (`video/ring.py`, `app/Ring.cs`, region `mult` id 10 = 269 packed samples, 807 B a frame, ~3.7 MB a take):
  arc = ellipse centre (967.5, 949.5), half axes 50 x 40.5, from ~5 deg left of the top clockwise in tenths, one step per hit note
  (chord notes separately); the 10th note empties it and lights one more segment under the ring (5 on Tap Vocals, 3 on Lead, found
  by itself). Disc inside orange while the run has no miss yet, purple after the first. A miss empties arc and segments in one
  frame, ~0.49 s (0.485-0.51) after the missed note crossed the scan row; it counts only if the highway stays 0.4 s (the HUD fades
  0.1-0.3 s before the rings at breaks and the end) or the pause menu comes within 0.8 s. Not visible: a miss with the arc already
  empty at 1x. Checked: missery / basket_case / Sunflower 0 misses, Die With A Smile 1 (= results), basket_case_failed 3; Python
  and C# to the frame. **During Overdrive** the arc and the segments are gold, and flash white when it ends: read as lit too
  (the first game run, Cheap Thrills 2026-12-18, had 4 false misses, one 0.03-0.07 s after every Overdrive press; then 9 misses,
  2 inside an Overdrive). The ring then counts on from its level (6x stays full; a lower level climbs in gold). NOT checked:
  other resolutions, Drums/Bass.
- **Optimizer from a state** (`optimizer.State(beat, bar, streak, lost, active_until)`, `app/Replan.cs` = the same DP in C#, from the
  `chart` section every `overlay*.json` now has; `--replan-test` / `python -m festival_od.replan_check` compare them: 13 songs, 1,989
  plans, 0 differences, 1-28 ms a plan in C#). The 12 song folders got the section added (notes and activations were identical);
  4 Raws has none (older detection, re-analyse it).
- Overlay (`OdOverlay.OnMiss`, `NewPlan`, `PlanBadge`: a gold "new plan" at the bottom right for 3 s, then a gold dot for the rest of
  the song; `--replay ... --shot BASE` pictures both after every new plan): song time of the missed note = ring time - (0.49 - travel); streak = notes after it; a
  phrase spanning it is lost; the bar = the last bar read from the screen + 25 % per phrase completed (not lost) after it, from 0
  after a pressed activation ended. **The bar on the screen** (`Capture.OdBar`, region od_bar, 10/s, as `od_fill`) is checked ~5
  times a second outside an Overdrive, only on the highway (>= 4 rings, not paused, 1 s after it came back: at a break the HUD
  fades and the strip shows the stage - Imperial March read 0 % there, two needless new plans) and not within 1 s after a
  phrase's end (it fills a few tenths late): steady (+-0.02) for
  0.6 s on a whole quarter and different from the model -> it becomes the base and a new plan is made. Bling-Bang-Bang-Born
  (2026-12-18): a miss 0.2 s before phrase 2's end marked it lost, the screen showed it added; the plan then waited with a bar it
  thought 3/4 and phrase 7 fell on a full bar; with the screen the replay advises Overdrive at 98.4 s, before phrase 7. Replays
  feed the take's own key presses (`ReplayKeys`); videos have none, so there the screen corrects the bar after every Overdrive.
  Activations passed without a press are dropped from the state, one running or due within 1.5 s
  is kept. Replays: basket_case_failed 3 misses -> 3 new plans (phrase 2 lost), Die With A Smile 1.

## Overlay
Sync from the screen (default when DXGI works and the screen is 1920×1080): the first live note sets the clock
(+ `travel_s`), later notes go through the same lane matching as key presses (±2 s until 8 notes match, then ±0.5 s;
with 12+ notes and no fit, up to 30 s later in the chart for a false first onset, 3/4 of the notes must fit). A song that
repeats itself fits a shifted clock too (Cheap Thrills 2026-12-18 in game: the clock locked 5.3 s = 2 bars off, the advice was
for other notes and the song "ended" early; 2 bars later fit half of its notes, half a bar 15 of the first 24): with 8+ screen
notes the best offset within +-8 s (10 ms steps) is taken, the lock needs it 4 notes better than any offset 0.3 s away, and a
locked clock moves when another offset fits 4 notes better for 3 notes in a row ("the clock is moved"). Not reproduced in the
replay of that take (it synced right there); the replays of 4 game takes and 4 videos give the same misses as before;
presses are only logged and the report shows their offset against the screen clock. Until the screen shows a note,
presses run the clock (game on another monitor ...); the first screen note takes over. Replayed on the Alien Boy plan
run (false onset 3/8/25 s early, screen notes only after 10 s, keys only): song start within 4 ms in every case. `--no-capture` or no capture → key
sync: first D/F/J/K/L press after F8, then the clock offset (±0.5 s) where most of the last 24 presses hit a note in
the same lane (60 ms). Overlay windows stay off the captured strips (hiding them from the capture with `SetWindowDisplayAffinity` cut the
capture to 5 fps in game). DXGI raises the GPU scheduling priority like OBS (in-game capture was 17-30 fps without). `--compact`, `--log` (press log next to the JSON, its last line names the plan file), `--replay-log` (uses that plan; a log without it = best), `--demo-at/--demo-shot` (test
without the game), audio count-in options. The game must run in Windowed Fullscreen. Key releases are recorded in the takes
(since 2026-12-18; `--learn` always did), the overlay's own press log has presses only.
