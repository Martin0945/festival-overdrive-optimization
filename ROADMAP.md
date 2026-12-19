# Roadmap

Every version can be released on its own and verified with one or two runs in the game.

## v0.2.0-beta – cleanup and simpler use *(released)*
- One command `python3 -m festival_od data/VIDEO.mp4` → chart, plan and overlay data in `songs/NAME/`
- Shared launcher `sh overlay.sh NAME` / `.\overlay.cmd NAME` (no name = the newest song)
- Debug files only with `--debug`, overlay key logs only with `-Log`
- Overlay sync matches key presses by lane (fixes a 150 ms drift on dense songs)
- More sensitive detection in noisy lanes (animated background showing through the outer lanes)

## v0.3.0-beta – video without trimming *(done)*
- Detect the highway by the five coloured rings at the hit line
- Four states: **playing / break in the song / player pause (Esc) / end**. Lobby, breaks, pauses and fades
  are left out; a pause close to notes gives a warning (the song keeps running under the menu)
- Lift notes (grey triangle behind a note) are separate notes
- A phrase that did not fill the Overdrive bar (+25 %) is reported as lost. Rebuilding a lost phrase from one run
  is not possible (a phrase can be longer than the visible highway) – that moves to v0.7 (merging runs)
- **Verified:** Basket Case with the lobby at both ends, two breaks and an Esc pause; a run with phrase 2 broken

## v0.4.0-beta – the song is recognised automatically *(done)*
- *(done)* Read artist, title and instrument from the HUD (Windows built-in OCR), long scrolling titles included
- *(done)* Song folders named by title and instrument (`die_with_a_smile_tap_vocals`); lead/drums use 4x
- *(done)* Optional check of the note count against the results screen (STATS panel, if recorded)
- **Verified:** all 6 recordings (5 Tap Vocals, 1 Lead); results screen on Sunflower (Lead) and Basket Case.
  Not seen yet: Bass, Drums, one song on two instruments

## v0.5.0-beta – arbitrary songs *(done)*
- *(done)* Warning when the tempo is not constant (local grid fits on 20 s windows of beat lines)
- *(done)* **Tempo map** from the numbered beat lines when the tempo changes (Basket Case ~170 → 176-179 BPM);
  constant songs keep one tempo
- *(done)* **Safe plan** next to the best one: activations only during a hold or on the first note after a pause
  (`overlay -Safe`), with its score cost shown
- *(done)* **Robust plan:** the best plan when every Overdrive press may be 50 ms off (`overlay -Robust`)
- Tests for everything since v0.2 (pulse merging, `signal_mix`, MIDI taps, chords, pauses, tempo map)
- **Verified (2026-12-03):** Basket Case with the tempo map, Die With A Smile (3/4 or 6/8), Misery Business with
  the safe plan; presses cost ≤ 0.3 %, the game stays 1.6–3 % below the model (Tap Vocals)
- *(done)* Lead calibrated (33.34 per note, 12.10 per hold beat; the Tap Vocals values were 12 % too high);
  per-instrument values in config.json. A single black highway frame made a false note (fixed)

## v0.6.0-beta – live capture instead of video
- *(done)* `overlay -Learn` records thin strips of the highway and the HUD while you play (~40-50 MB, DXGI desktop
  duplication) and runs the analysis in WSL after the song
- *(done)* **Sync from the screen** instead of key presses (notes found live on the scan row); key presses in a
  `-Learn` run measure the note travel to the hit line
- *(done)* Same detection as for videos, only another image source; the 4 recordings converted to strips give the same
  charts (`tofcap`)
- *(done)* In game: `-CaptureTest` 57 fps; Alien Boy with `-Learn` and OBS at once gives the same chart (303 notes)
- *(done)* In game with a plan and `-Log`: screen sync, all 8 activations within ±60 ms (Alien Boy)

## v0.7.0-beta – one program, two modes
- *(done)* Start one program (`overlay.cmd` without a song) and play: an unknown song is **learned** (recorded, then
  analysed in the background), a known song gets **advice**. The song is recognised by the HUD text (title +
  instrument, scrolling titles too); when the text cannot be read, by its first 10–20 notes
- *(done)* A broken take (lost phrase, wrong note count, pause) marks the plan *incomplete*; it still gives advice
  (F8 = learn the song again) and the takes are **merged**: every phrase is taken from a take in which it was completed. A worse take
  never replaces a better plan
- *(done)* Without the game: the six recordings replayed as the screen (`overlay -Replay`) – song start as in the
  analysis, breaks do not end the song, every song recognised from the text within 5 s and from the notes alone,
  no song mistaken for another; Basket Case with phrase 2 broken + the full run → phrase 2 restored
- Left out: learning from a run with Overdrive (the highway looks different during an activation: notes in the
  outer lanes are missed, glowing notes are paler) and restoring a broken phrase from a single take
- *(done)* In game: a new song learned, then advice for it and for another known song without manual steps, F8 to
  learn again. It showed missed lifts (triangles glued to the note, also glowing ones) and false breaks – fixed
- *(done)* In game: a phrase lost in one take, completed in the next → merged (Bling-Bang-Bang-Born)

## v0.8.0-beta – a Windows application
- *(done)* **Windows only, no WSL, no terminal:** `FestivalOD.exe` (C# WinForms, built with the compiler that comes with
  Windows); the song analysis packed next to it (`analyze\festival_od.exe`, Python + OpenCV via PyInstaller).
  A zip to unpack anywhere and double-click
- *(done)* The C# of `overlay.ps1` moved into `source\app\*.cs`, the PowerShell parts are ported (Windows OCR called from
  C#); the test switches are on the exe's command line (`--replay`, `--fast`, `--keep` ...)
- *(done, after the release)* `overlay.ps1` and `overlay.sh` are gone, `overlay.cmd` only starts the exe
- *(done)* **Main window** for everyday use (closing it hides it to the tray; F8/F10 as before): what is going on, the songs
  with their scores, learn again, delete, the settings; everything detailed stays in the terminal and in `plan.txt`
- The small overlay window while playing stays as it is
- *(done)* The analysis on Windows gives the same charts and scores as in WSL (four recordings with a results
  screen + two live captures); the replay tests give the same output from the exe as from `overlay.ps1`; the
  packed folder works outside the repo without WSL
- *(done)* In game: three songs in a row without a manual step, a new one learned (Fat Lip, 492 notes) and played with its
  plan (4/4 activations on time), the settings

## v0.9.0-beta – target note marked on the highway
- A frame follows the target note from the top of the highway to the hit line (done; in game 2026-12-17: median 0 ms off the note on two songs, the user is content)
- No line at the end of the Overdrive: tried in game, the user found it useless
- Highway speed measured by itself while playing (done); the perspective is fixed for 1920x1080
- **Verify:** the ring stays on the note for the whole song, including dense passages

## v0.10.0-beta – re-planning after a mistake
- *(done)* Mistakes from the **multiplier ring** (its arc fills with every note and empties on a miss, 1x included), not from key
  presses: Python and C# find the same misses on 5 videos (Die With A Smile 1 = the results screen, Basket Case broken on
  purpose 3, the flawless ones 0)
- *(done)* The optimizer starts from any state (time, bar, streak, lost phrases, a running activation); the C# port in the
  overlay gives the same plans as Python on 13 songs (1,989 plans, 0 differences), 1-28 ms a plan
- *(done)* An activation running or due within 1.5 s is kept, the rest is re-planned; the overlay shows "plan changed"; the
  report lists the misses and the plan changes
- *(done)* In game: the ring during Overdrive (gold, read as lit), misses on purpose, the bar read from the screen as a check
  (it corrected Bling-Bang-Bang-Born and, before the one-chord phrase fix, Waka Waka)
- *(dropped, user 2026-12-18)* Live prediction of the final score: the model is ~2 % high because of Perfect (36) vs
  Good (30) points; this does not change which activation is best

## v1.0.0 – stable
- *(done)* Tested on 17 songs (90-179 BPM, 3/4, tempo changes, breaks, chords, dense lifts; Tap Vocals and Lead)
- *(done)* The cause of the ~2 % score gap found: a note gives 30 (Good) or 36 (Perfect) x the multiplier
- *(done)* Restart from the pause menu seen by itself (advice and learning); recordings clean up in the settings
- *(done)* Documentation for new users (README, README.txt in the zip)

## After v1.0 (ideas)
- Risk-aware plans based on the player's frequent mistakes
- Drums and bass (point values not measured), band play (Overdrive stacking)
- Two difficulties of one song and instrument (one folder now); learning from a run with Overdrive
- Other resolutions and automatic lane detection
- Squeeze (shifting an activation by milliseconds)
