# festival-overdrive-optimization

Finds where to activate Overdrive in Fortnite Festival to get the highest possible score, and cues you while you play.

Three parts:
1. **Chart extraction from a screen recording**: notes, holds, chords, Overdrive phrases and tempo (`festival_od.video`).
2. **Activation optimizer**: dynamic programming over the phrases (`festival_od`).
3. **Windows application** (`FestivalOD.exe`): a small window beside the highway that counts down to every activation,
   a frame on the highway around the note to play with the Overdrive key, a new plan after every missed note, and a main
   window with your songs, their plans and the settings.

The repository contains no game data (no videos, music or charts). You create the chart from your own recording.
This project is not affiliated with or endorsed by Epic Games.

Built as a fun side project using Claude Code.

## Download
**[The latest release](https://github.com/Martin0945/festival-overdrive-optimization/releases/latest)** – download
`FestivalOD-*.zip` (Windows, ~60 MB). Unzip it and start `FestivalOD.exe`, nothing to install; `README.txt` in the zip is a
one-page guide. The program is not signed, so Windows may warn about an unknown publisher.

## Folders
| Folder | What is in it |
|---|---|
| `FestivalOD\` | **the program: start `FestivalOD.exe`** (made by `source\build.cmd`, not in git) |
| `songs\` | the learned songs (not in git) |
| `recordings\` | your videos and the recordings of the screen (not in git) |
| `logs\` | what the program did, only with *Log mode* on (not in git) |
| `source\` | `app\` = the window and the overlay (C#), `festival_od\` = the analysis (Python), `build.cmd`, `overlay.cmd` (starts the program from a terminal) |

## Requirements
Windows 10 2004 or newer; the game in *Windowed Fullscreen* mode at 1920×1080. The packed application needs nothing else.

## The application
Unzip the zip anywhere you may write and start `FestivalOD.exe`. It waits for songs and works as described
in the next section. Closing the main window leaves it in the tray (right click = quit).
- The top line says what is going on (waiting, advice, learning), the list shows your songs with the score of a perfect run.
  The search box above it (Ctrl+F) finds a song by title, artist or instrument; the cross or Esc brings the whole list back.
- A click on a song compares its scores: the three plans and a run without Overdrive.
- `...` on a song: learn it again next time, delete it (Recycle Bin). *Learn again* in the list = a part of the song was
  missed, one more run completes it.
- The gear: which advice to follow, keys, sound, the overlay window, the "new plan" badge, the frame around the Overdrive
  note on the highway, adding a song from a video. Changes are saved by
  themselves in `settings.json` next to the exe; that file also holds the rarely needed ones (count-in, folders, logs).
- **Something does not work?** Switch on *Log mode* in the settings and play the song again. It saves what the program does
  (`logs\`), the keys pressed (`songs\NAME\overlay_log_*.csv`) and the screen strips of the song (`recordings\`, about 50 MB).

**Build it** from the repository with `source\build.cmd --zip`: the exe with the C# compiler of Windows, the analysis with
PyInstaller (`py -3 -m pip install -r source\requirements.txt pyinstaller`). Result: `FestivalOD\` and the zip in `source\build\`.
`build.cmd --no-analyze` builds only the exe; it then runs the analysis with a Windows Python or WSL that has OpenCV.
With options the exe is a command-line program: `FestivalOD.exe --help`.

## Just play (automatic mode)
Start `FestivalOD.exe`; a small window stays up while you play (options such as `--log` start it without the main window):
- **A song it does not know is learned.** Play it without Overdrive, complete every phrase, do not pause, and open
  STATS on the results screen. The overlay records a few strips of the screen (40–80 MB, `recordings/live_*.fcap`) and
  analyses them in the background while you go on playing; the window shows the result.
- **A song it knows gets advice:** the activations of its plan, synced to the notes on the screen, and a gold frame on the
  highway around the note to play with the Overdrive key.
- **A missed note changes the plan.** The multiplier ring empties on a miss; the program then plans the rest of the song
  again from where you are (streak, Overdrive bar read from the screen, lost phrases). An activation that is running or
  due within 1.5 s stays. A small gold "new plan" shows for 3 s, then a dot until the song ends (it can be hidden in the
  settings; the plan changes all the same).
- The song is recognised by the title and instrument in the HUD (Windows built-in OCR, scrolling titles too). When
  the text cannot be read, the first 10–20 notes are compared with the known charts. If the notes on the screen
  do not fit the plan of the named song (another difficulty), there is no advice and the song is learned.
- **A take that went wrong is not lost.** A broken phrase, a note count that differs from the results screen (one or
  two missing notes are accepted) or a pause marks the plan *incomplete*. You still get advice from it (the real Overdrive bar holds at least what the
  plan counts on); press F8 during the song to learn it again instead (the window counts down to the phrases that
  were lost). The takes are merged – every phrase comes from a take in which you completed it. A worse take never
  replaces a better plan.
- F8 = learn this song again (before a song: the next one), F9 = you start the song over: press it before or right after the restart and the
  overlay waits for the song again, F10 = close. The advice follows the robust plan; `--best` / `--safe` choose another,
  `--log` keeps the key log and the screen strips of songs played with advice. A song started over from the pause menu is
  noticed by its notes; F9 is needed only for a restart the program cannot see.
- **Recordings** of learned songs are kept for merging later takes. *Clean up* in the settings shows how much space the
  others take (runs in Log mode, older takes) and moves them to the Recycle Bin.

## A new song from a video, or one song by name
1. Record a run of the song (1920×1080, 60 fps, solo, **do not activate Overdrive**). Complete every phrase and
   do not pause (the song keeps running under the pause menu). No trimming needed: the lobby, breaks and the
   results screen are recognised and left out. If a phrase was not completed (the Overdrive bar did not grow),
   the program says so – record the song again.
2. Add the video in the settings of the application, or run the same from the source (folder `source`, Python 3.8+ in Windows
   or WSL with `pip install -r requirements.txt`):
   ```bash
   python3 -m festival_od ../recordings/recording.mp4
   ```
   It reads the artist, title and instrument from the HUD (Windows built-in OCR), extracts the chart, finds the best
   activations and saves into `songs/TITLE_INSTRUMENT/` (e.g. `songs/beanie_tap_vocals/`): `overlay.json` (for the
   overlay), `overlay_safe.json` and `overlay_robust.json` (two other plans, see below) and `plan.txt` (notes, phrases and the score of
   each plan; the activations themselves are only in the overlay files). The video file name does not
   matter (without OCR, e.g. outside Windows, the folder is named after it). If the recording continues to the
   results screen and you open the details (STATS panel with "Total notes"), the note count is checked
   automatically; otherwise compare the printed number of notes, chords and phrases with the game. Lead and drums use a 4x multiplier; Lead has its own point values (`instruments` in config.json; drums not measured yet). Options: `--timesig 3/4` (measure numbers only), `--bpm 120` (instead of the automatic
   tempo), `--name`, `--debug`, `--safe-pause 1` (gap that counts as a pause for the safe plan, default 0.5 s),
   `--merge ../recordings/other.mp4 ...` (other recordings of the same song: a phrase broken here is taken from one of them).

   **Without a video, one take by hand:** `FestivalOD.exe --learn`, start the song, press F8
   in the lobby or during the countdown, play it as for a recording, open STATS on the results screen, then F10.
   The overlay records only a few strips of the screen (about 40 MB, `recordings/live_*.fcap`) and runs step 2 on them
   (the automatic mode above does the same without F8 and F10).
   Your key presses also measure how long a note takes to the hit line, for the screen sync (`songs/settings.json`).
   Learning a song again keeps the older takes until a new one passes the checks (note count matches the results
   screen, no warning); then the older takes of that song are deleted.
   `FestivalOD.exe --capture-test` records 30 s and prints the capture rate (run it while the game is on screen).
3. The automatic mode knows the song now. To run the plan of one song only, give its folder name:
   `FestivalOD.exe beanie_tap_vocals`. Without a name the automatic mode starts (with `--no-capture`, or
   when the screen cannot be captured, the newest song is used); an unknown name lists the available songs. F8 = get ready (before the song), F10 = close. The overlay syncs to
   the notes it sees on the screen (with `--no-capture`, or when the screen cannot be read, to your key presses on
   D F J K L). By default it follows the **robust plan**: it still works when
   your Overdrive press is up to 50 ms early or late (`--robust-ms` when analysing). `--best` uses the plan with the
   highest score, which may lose a note at the end of a window when a press is off. `--safe` uses the **safe plan**: Overdrive is activated only while you hold a long
   note or on the first note after a pause between notes, never in the middle of a fast passage (unless the bar is
   full and the next phrase would be wasted before a calm moment comes). It usually scores
   a little less; plan.txt shows how much. Other options: `--no-sound`, `--count-every 3`, `--count-clicks`, `--warn-s`,
   `--audio-lead-ms`, `--volume`, `--od-key LShiftKey`, `--x`/`--y`, `--log` (also keeps the screen strips in `recordings/`).
   After F10 the console shows whether every Overdrive activation of the last try was pressed on time.

**Debug files** are written only with `--debug`: `events.csv` (every detected note) and `phrases.png` (a "time image"
of every phrase – count the white notes between the red lines and compare with the game). The overlay saves
`overlay_log_*.csv` (key press times) into the song folder only when started with `--log`.

## Rules and accuracy
The game rules live in `source/festival_od/config.json`. `CLAUDE.md` lists which values were measured in game and how.
Measured from the score in the HUD: a note gives 30 (Good) or 36 (Perfect) × the multiplier, and the points of a long note
grow with its length in beats, not seconds. The model counts the average of a run with ~75 % Perfect, so the game shows
1–3 % less for a usual run; the plans do not depend on it (Overdrive doubles both alike).

Tempo changes are followed by a tempo map fitted to the beat lines.

Limitations: lane positions are set for 1920×1080 solo play; point values are calibrated on
Tap Vocals and Lead (drums and bass not measured). Two difficulties of one
song and instrument share one folder; a song cannot be learned from a run with Overdrive.

## Tests
```bash
cd source
python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all
```

## Roadmap
Planned versions are in [ROADMAP.md](ROADMAP.md).

## License
MIT
