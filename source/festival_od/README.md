# festival_od – technical notes

Optimizer of Overdrive activations plus chart extraction from a screen recording. The optimizer has no external
dependencies (Python 3.8+); video extraction needs OpenCV 4 and NumPy (`requirements.txt`). Run everything in the
folder `source`, in Windows or WSL; `festival_od.spec` packs it as `analyze\festival_od.exe`.

## One command
`python3 -m festival_od VIDEO.mp4 [--timesig 3/4] [--bpm auto|120] [--tempo-map map.json] [--name NAME] [--debug]`
extracts the chart, optimizes and writes `songs/NAME/` (`overlay.json`, `plan.txt`; with `--debug`
also `chart.mid`, `events.csv` and `phrases.png`). Start the overlay with `sh overlay.sh NAME` (WSL) or `.\overlay.cmd NAME`.

## Optimizer
```
python3 -m festival_od song.mid --list-tracks
python3 -m festival_od song.mid --track "PART GUITAR" --difficulty expert
python3 -m festival_od song.chart                      # Clone Hero / YARG format
python3 -m festival_od song.mid --rules my_rules.json
python3 -m festival_od song.mid --track "PART GUITAR" --overlay overlay_song.json   # data for overlay.ps1
```
Output: base score, optimal score and the list of activations
(measure, beat in measure, time from the first note, bar fill, gain).

**Model:** dynamic programming over "the first phrase not used yet". Activation start candidates: just before a note,
window end just at a note, and the earliest possible moment. The base score assumes a perfect run, so the streak
multiplier of every note is known in advance.

**MIDI input:** notes 96–100 (expert; 84/72/60 for lower difficulties), Overdrive phrase = note 116. MIDI notes
shorter than 1/8 beat are taps. Track names in Festival MIDI may differ, hence `--track`.

**Limits:** solo score only (no band Overdrive stacking); no "squeeze" (shifting the activation by milliseconds);
`config.json` is set for vocals/bass (max 6×) – use `max_multiplier` 4 for lead and drums.

## Chart extraction from a screen recording (`festival_od.video`)
**Principle:** the program watches a thin horizontal strip of every lane above the hit line (so that hit effects and
the coloured hold beams do not interfere). When a note passes, the lane colour changes; the start of the change gives
the note time and its length gives the hold length. In the time domain this is exact regardless of the highway
perspective. Glowing (Overdrive phrase) notes are recognised because they are white (ratio of the smallest to the
largest colour channel).

**Recording:** fixed resolution, 60 fps, enough bitrate, no overlays, no window resizing while recording, and no
Overdrive activation. At 30 fps a note head is visible for only 1–2 frames and notes get lost.

**Steps:**
```
# 1) save a frame with a coordinate grid to find the scan row and lane x ranges
python3 -m festival_od.video frame recording.mp4 --time 40 --out frame_grid.png
# 2) edit festival_od/video/video_config.json (scan_y, lanes = narrow strips at the lane centres) and check them
python3 -m festival_od.video frame recording.mp4 --time 40 --config festival_od/video/video_config.json --out check.png
# 3) extract the chart (tempo in quarter-note BPM or auto; time signature only affects measure numbers)
python3 -m festival_od.video extract recording.mp4 --config festival_od/video/video_config.json --bpm auto --timesig 4/4 --out song.mid --dump-events events.csv
# 4) optimize
python3 -m festival_od song.mid --track "PART GUITAR"
```
`--bpm auto` fits a beat grid to the beat lines visible in the recording (it works even if only some lines are
visible). Check the printed "Beat grid" line. When the tempo changes it fits a tempo map instead (printed as
"Tempo changes, using a tempo map"). To set the tempo by hand use `--tempo-map map.json`
(`[[video_time_s, bpm], ...]`). `--song-start` sets the video time of beat 0 (default: the first note). For
debugging: `--dump-signals signals.csv`, `--plot plot.png`.

**Detection details:** pulse edges are interpolated between frames. A hold ends when the signal drops below
`fall_fraction` × its peak (the afterglow is ignored). Pulses in the same lane starting less than `merge_onset_s`
apart are one note split in two (bright rim + darker body, or head + hold). The signal mixes the mean and the
maximum colour change over R, G, B (`signal_mix`), so that dark saturated notes are not missed. Onsets closer than
`chord_tol_s` in different lanes form a chord; every note of a chord scores and counts for the streak.

**Phrases:** a phrase starts with the first glowing note and ends at the first non-glowing note; fewer than
`min_phrase_notes` glowing notes in a row are ignored as false detections.

### Score calibration
Pause the recording of a clean run (no Overdrive) at 6+ places between notes and write the video time and the
in-game score into `samples.csv` (`video_time_s,score`). Then:
```
python3 -m festival_od.video calibrate events.csv samples.csv --bpm 158.04
```
Copy the result (points per note and per beat of hold) into `config.json` (`note_points`, `sustain_points_per_beat`).

## Tests
```
python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all
```
Includes a comparison of the DP against brute force on random charts and synthetic videos.
