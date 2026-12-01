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
1. Record a run of the song (1920×1080, 60 fps, solo, **do not activate Overdrive**). Complete every phrase.
2. Extract the chart and optimize (run from the repository root):
   ```bash
   python3 -m festival_od.video extract data/beanie.mp4 --config festival_od/video/video_config.json \
       --bpm auto --timesig 4/4 --out beanie.mid --dump-events events_beanie.csv
   python3 -m festival_od beanie.mid --track "PART GUITAR" --overlay overlay_beanie.json
   ```
   Compare the printed number of notes, chords and phrases with the game.
3. Start the overlay (from WSL or PowerShell):
   ```bash
   powershell.exe -ExecutionPolicy Bypass -File "$(wslpath -w overlay.ps1)" -Compact -Json "$(wslpath -w overlay_beanie.json)"
   ```
   F8 = get ready (before the song), F10 = close. The overlay syncs to your key presses on D F J K L and saves
   `overlay_log_*.csv` after the song. Other options: `-NoSound`, `-CountEvery`, `-CountClicks`, `-WarnS`,
   `-AudioLeadMs`, `-Volume`, `-OdKey`, `-X`/`-Y`.

## Rules and accuracy
The game rules live in `festival_od/config.json`. `CLAUDE.md` lists which values were measured in game and how.
On two songs (Tap Vocals) the predicted score was within about ±2 % of the real one.

Limitations: constant tempo only; lane positions are set for 1920×1080 solo play; point values are calibrated on
Tap Vocals.

## Tests
```bash
python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all
```

## License
MIT
