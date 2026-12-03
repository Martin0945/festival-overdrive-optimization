# festival-overdrive-optimization

Finds where to activate Overdrive in Fortnite Festival to get the highest possible score, and cues you while you play.

Three parts:
1. **Chart extraction from a screen recording**: notes, holds, chords, Overdrive phrases and tempo (`festival_od.video`).
2. **Activation optimizer**: dynamic programming over the phrases (`festival_od`).
3. **Windows overlay**: a window on top of the game with an audio count-in that tells you which note to play with
   the Overdrive key (`overlay.ps1`).

The repository contains no game data (no videos, music or charts). You create the chart from your own recording.
This project is not affiliated with or endorsed by Epic Games.

Built as a fun side project using Claude Code.

## Requirements
- Python 3.8+ (Linux/WSL). For video extraction: `pip install opencv-python-headless numpy`
- Overlay: Windows PowerShell 5.1 (ships with Windows). The game must run in *Windowed Fullscreen* mode.

## A new song
1. Record a run of the song (1920×1080, 60 fps, solo, **do not activate Overdrive**). Complete every phrase and
   do not pause (the song keeps running under the pause menu). No trimming needed: the lobby, breaks and the
   results screen are recognised and left out. If a phrase was not completed (the Overdrive bar did not grow),
   the program says so – record the song again.
2. Run everything with one command (from the repository root):
   ```bash
   python3 -m festival_od data/recording.mp4
   ```
   It reads the artist, title and instrument from the HUD (Windows built-in OCR), extracts the chart, finds the best
   activations and saves into `songs/TITLE_INSTRUMENT/` (e.g. `songs/beanie_tap_vocals/`): `overlay.json` (for the
   overlay) and `plan.txt` (notes, phrases and scores; the activations are printed). The video file name does not
   matter (without OCR, e.g. outside Windows, the folder is named after it). If the recording continues to the
   results screen and you open the details (STATS panel with "Total notes"), the note count is checked
   automatically; otherwise compare the printed number of notes, chords and phrases with the game. Lead and drums use a 4x multiplier (their point values are not verified). Options: `--timesig 3/4` (measure numbers only), `--bpm 120` (instead of the automatic
   tempo), `--name`, `--debug`.
3. Start the overlay with the shared launcher and the song name (the exact command is printed at the end of step 2):
   ```bash
   sh overlay.sh beanie_tap_vocals   # from WSL
   ```
   or `.\overlay.cmd beanie_tap_vocals` in Windows. Without a name (or by double-clicking `overlay.cmd`) the newest song is used;
   an unknown name lists the available songs. F8 = get ready (before the song), F10 = close. The overlay syncs to
   your key presses on D F J K L. Options can be appended: `-NoSound`, `-CountEvery 3`, `-CountClicks`, `-WarnS`,
   `-AudioLeadMs`, `-Volume`, `-OdKey LShiftKey`, `-X`/`-Y`, `-Log`.
   After F10 the console shows a short summary of the last try: notes matched to a key press in the right lane
   and whether every Overdrive activation was pressed on time (an estimate; the game score is the truth).

**Debug files** are written only with `--debug`: `events.csv` (every detected note) and `phrases.png` (a "time image"
of every phrase – count the white notes between the red lines and compare with the game). The overlay saves
`overlay_log_*.csv` (key press times) into the song folder only when started with `-Log`.

## Rules and accuracy
The game rules live in `festival_od/config.json`. `CLAUDE.md` lists which values were measured in game and how.
On two songs (Tap Vocals) the predicted score was within about ±2 % of the real one.

Tempo changes are followed by a tempo map fitted to the beat lines.

Limitations: lane positions are set for 1920×1080 solo play; point values are calibrated on
Tap Vocals.

## Tests
```bash
python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all
```

## Roadmap
Planned versions are in [ROADMAP.md](ROADMAP.md).

## License
MIT
