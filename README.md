# festival-overdrive

Najde, kde ve Fortnite Festivalu aktivovat Overdrive, aby bylo skóre co nejvyšší, a při hraní tě na aktivace upozorní.

Postup má tři kroky:
1. **Extrakce chartu z nahrávky obrazovky**: noty, držení, akordy, fráze a tempo (`festival_od.video`).
2. **Optimalizace aktivací** dynamickým programováním (`festival_od`).
3. **Overlay pro Windows**: okno nad hrou se zvukovým odpočtem, které ti řekne, kterou notu zahrát mezerníkem (`overlay.ps1`).

Repozitář neobsahuje žádná herní data (videa, hudbu ani charty). Chart si vytvoříš z vlastní nahrávky.
Projekt není nijak spojený s Epic Games.

## Požadavky
- Python 3.8+ (Linux/WSL), pro video `pip install opencv-python-headless numpy`
- Overlay: Windows PowerShell 5.1 (je součástí Windows), hra v režimu „okno na celou obrazovku“

## Nová písnička
1. Nahraj průchod písničkou (1920×1080, 60 fps, sólo, **bez aktivace Overdrive**). Všechny fráze musíš zahrát celé.
2. Extrakce a optimalizace (spouštěj ze složky repozitáře):
   ```bash
   python3 -m festival_od.video extract data/beanie.mp4 --config festival_od/video/video_config.json \
       --bpm auto --timesig 4/4 --out beanie.mid --dump-events events_beanie.csv
   python3 -m festival_od beanie.mid --track "PART GUITAR" --overlay overlay_beanie.json
   ```
   Počet not, akordů a frází ve výpisu porovnej se hrou.
3. Overlay (z WSL nebo z PowerShellu):
   ```bash
   powershell.exe -ExecutionPolicy Bypass -File "$(wslpath -w overlay.ps1)" -Compact -Json "$(wslpath -w overlay_beanie.json)"
   ```
   F8 = připravit (před písničkou), F10 = zavřít. Synchronizuje se podle tvých úhozů do D F J K L. Po písničce
   uloží log `overlay_log_*.csv`. Další volby: `-NoSound`, `-CountEvery`, `-CountClicks`, `-WarnS`, `-AudioLeadMs`,
   `-Volume`, `-OdKey`, `-X`/`-Y`.

## Pravidla a přesnost
Pravidla jsou v `festival_od/config.json`. Ověřené hodnoty a jejich původ popisuje `CLAUDE.md`.
Na dvou písničkách (Tap Vocals) se předpověď od skutečného skóre liší zhruba o ±2 %.

Omezení: jen konstantní tempo, pozice drah jsou nastavené pro 1920×1080 a sólo hru, bodové hodnoty jsou
nakalibrované na Tap Vocals.

## Testy
```bash
python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all
```

## Licence
MIT
