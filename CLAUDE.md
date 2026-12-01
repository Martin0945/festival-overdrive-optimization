# CLAUDE.md – festival_od (Fortnite Festival Overdrive optimizer)

Komunikace s uživatelem: česky, stručně, věcně. Nehádej čísla a pravidla hry; ověřená vs. neověřená jsou níže oddělená.
Neposkytuj ani nehledej způsoby, jak vytáhnout noty z šifrovaných herních souborů. Zdroj chartů je buď `.mid`/`.chart`
od uživatele, nebo extrakce z jeho vlastní nahrávky obrazovky (modul `video`).

## Cíl projektu
Program, který pro písničku z Fortnite Festivalu najde, kde přesně aktivovat Overdrive (dvojnásobné body), aby bylo
skóre co nejvyšší. Dvě části:
1. **Optimalizace** (hotová, dynamické programování) – vstup `.mid` / `.chart`.
2. **Extrakce chartu z nahrávky obrazovky** (rozpracovaná, hlavní problém teď) – výstup `.mid` pro část 1.

## Struktura (`festival_od/`, spouštět z nadřazené složky)
- `model.py` – `Rules` (načítá `config.json`), `Note(beat, length, lanes)`, `Chart` (noty, fráze, tempa, takty).
- `parsers.py` – čtení MIDI (vlastní parser, bez závislostí) a `.chart`. Expert = noty 96–100, Overdrive fráze = nota 116.
- `optimizer.py` – DP přes „první nespotřebovanou frázi“; kandidáti na začátek aktivace: těsně před notou, konec okna těsně
  u noty, nejdřívější možný okamžik. Základní skóre předpokládá bezchybné hraní.
- `__main__.py` – CLI: `python3 -m festival_od song.mid --track "PART GUITAR"` (`--list-tracks`, `--difficulty`, `--rules`).
- `config.json` – pravidla hry (viz níže).
- `video/` – extrakce z videa: `signals.py` (detekce, stavba chartu), `capture.py` (OpenCV), `midiwriter.py`, `debug.py`
  (graf signálů, CSV), `calibrate.py` (fit bodů za notu/držení), `__main__.py` (CLI), `video_config.json`.
- `tests/test_all.py` (7 testů, vč. DP vs. brute-force) a `tests/test_video.py` (13 testů, syntetické video). Spuštění:
  `python3 -m unittest festival_od.tests.test_video festival_od.tests.test_all` (celkem 20, všechny prochází).

## Pravidla hry – OVĚŘENO uživatelem (měření ve hře, Tap Vocals)
- Overdrive se měří v **beatech**, ne v sekundách ani taktech. Plný bar = **32 beatů** (25 % = 8 beatů). Ověřeno na 5 písničkách
  s různým tempem (Blink-182 All the Small Things, Timberlake Can't Stop the Feeling, Mustard Ballin, Eilish Bury a Friend,
  Die With a Smile ve 3/4). Intenzita písničky na délku nemá vliv.
- Jedna dokončená fráze (série svítících/bílých not, musí se zahrát **všechny**) = +25 % baru. K aktivaci stačí 25 %.
- Fráze dokončená během aktivace ji prodlouží o dalších 25 % baru.
- Overdrive násobí skóre přesně ×2.
- Aktivace (klávesnice): mezerník s nabitým barem aktivuje OD **a zároveň zahraje notu**, na kterou se trefí. Aktivace je
  tedy vždy na notě a ta nota už je v Overdrive (odpovídá kandidátovi „těsně před notou“).
- Násobič roste po 10 notách (11. nota je první s ×2, 21. s ×3 …), nezávisí na obtížnosti ani tempu. Max 6× pro vokály/bass,
  4× pro lead/drums.
- Držená nota se do streaku počítá jako **jedna nota** bez ohledu na délku; body za držení se do skóre přičítají.
- Pro Perfect/Good se nerozlišuje (zjednodušení na přání uživatele). Všem běžným notám stejná hodnota.

## Pravidla – KALIBROVÁNO (z nahrávky, 8 vzorků skóre; 7 vzorků do 0,4 %, vzorek t=2 s o 41 b.)
- 34.49 bodů za notu (`note_points`), 24.70 bodů za beat držení (`sustain_points_per_beat`), **žádné minimum délky
  držení** (`min_sustain_beats` 0; s limitem 1 beat byla chyba fitu 11 %). Hodnoty z dokumentu (30 / 12 / 1 beat) neplatí.
- Základní skóre programu 128 764 vs. hra 128 581 (0,14 %). Optimum 158 496.
- **Akordy: každá nota akordu boduje, drží i počítá do násobiče zvlášť** (`chord_notes_separate` v Rules, výchozí true).
  Ověřeno na Chezile – Beanie (Tap Vocals): 124 nástupů / 14 akordů = 138 not ve hře; flawless s OD 61 981, model 60 942
  (−1,7 %), varianta „akord = 1 nota“ dávala 51 577. Optimum s novým modelem 63 163 (5 aktivací, hlavně v akordových
  pasážích 0:22–0:29 a 1:24–1:31).

## Aktuální `config.json`
max_multiplier 6, streak_per_level 10, overdrive_factor 2.0, note_points 34.49, sustain_points_per_beat 24.70,
sustain_tick_beats 0.25, min_sustain_beats 0.0, phrase_fill 0.25, min_activation 0.25, full_bar_beats 32, max_bar 1.0.
Pro lead/drums nastav max_multiplier na 4 (a bodové hodnoty pro ně zatím nejsou ověřené).

## Nahrávka a data uživatele
- Windows + WSL, složka projektu `festival/`. Python 3 (`python3`), potřebuje `opencv-python-headless numpy`.
- Aktuální záznam: `data/fullsong1.mp4`, 1920×1080, **60 fps** (starší `song1.mp4`), Lady Gaga & Bruno Mars – Die With
  A Smile, **Tap Vocals, Expert**, takt 3/4, tempo z mřížky čar ≈ **158.04 BPM** (uživatelovo měření dává ~156).
- Uživatel počítá ve hře **461 not** a **12 frází**, skóre bez chyby a bez Overdrive **128 581** (dříve 128 401, nebylo čisté).
  Žádný bonus po dohrání nenalezen.
- Spuštění extrakce:
  `python3 -m festival_od.video extract data/fullsong1.mp4 --config festival_od/video/video_config.json --bpm auto --timesig 3/4 --out song.mid --dump-events events.csv [--plot plot.png --plot-start 35 --plot-len 12]`
  Další příkazy: `frame` (snímek s mřížkou), `calibrate events.csv data/samples.csv --bpm 158.04` (lag 0.2 dává nejmenší chybu) (samples = `čas_videa,skóre`).
- `video_config.json`: **scan_y 640** (nad barevnými „paprsky“ držení, které sahají až k y≈720 – na y 760 dělaly
  falešná držení a rozbíjely fráze), pět 10 px proužků drah se středy x = 751, 858, 965, 1072, 1178, prahy hi 50 / lo 20,
  fall_fraction 0.25, **merge_onset_s 0.08**, od_whiteness 0.6, od_whiteness_soft 0.35, min_phrase_notes 2,
  color_half_width 21. Starý config pro y 760 je `video_config_y760_old.json`. Svítící noty jsou bílé; barevné mají
  světlý okraj (hlavně modré v dráze 3: 1 snímek bílého okraje + tmavší tělo). Při nahrávání neaktivovat Overdrive.

## Jak detekce funguje
Úzký pruh dráhy nad hit linií, barevná změna v čase → pulzy (sub-frame interpolace hran). Konec držení = pokles pod
`fall_fraction` × špička (doznívání se nepočítá). Délka hlavy noty = medián krátkých pulzů. Akordy (do 30 ms) se slučují. Pulzy ve stejné dráze začínající < `merge_onset_s` po sobě jsou jedna nota
(světlý okraj + tělo, nebo hlava + držení) a slučují se; bělost se bere
jako minimum přes hlavy všech částí (bílý okraj modré noty jinak vypadá jako svítící nota). MIDI parser bere noty < 1/8 doby jako ťuknutí (exportér
píše ťuknutí jako 1/16 doby).
Čas → beaty přes tempo (`--bpm`, nebo `auto` = fit mřížky čar dob, funguje i když je vidět jen část čar).

## Stav (2026-12-01)
Extrakce z `data/fullsong1.mp4`: **461 not (209 držení), 12 frází** = přesně jako ve hře. Počty svítících not
ve frázích (8, 9, 4, 3, 9, 8, 7, 6, 4, 8, 6, 5) ověřeny vizuálně na „časovém obrazu“ snímací čáry (řádky y 640 pod sebou). Příčiny dřívějších chyb:
(1) barevné paprsky držení křížily snímací čáru na y 760 → falešné noty/držení a rozdělené fráze; (2) modré noty se
rozpadaly na 1snímkový bílý okraj + tělo → dvojité noty a falešně svítící noty; (3) ťuknutí z MIDI se četla jako
držení 1/16 doby. Vše opraveno, 20 testů prochází. Optimalizace doporučuje 12 aktivací (každou při 25 %), +30 174 bodů (předpověď 158 942).
Časy „video“ ve výstupu optimalizátoru jsou od první noty, ne čas videa – řiď se taktem/dobou.

## Overlay pro test ve hře
`python3 -m festival_od song.mid --track "PART GUITAR" --overlay overlay.json` zapíše noty a aktivace (časy od první
noty, interval startů se stejným ziskem – je úzký, 2–80 ms). `overlay.ps1` (Windows PowerShell 5.1, WinForms + C# přes
Add-Type, bez instalace): okno vždy navrchu, prokliknutelné, F8 připravit, F10 zavřít. Synchronizace = první úhoz D/F/J/K/L
po F8, pak medián odchylek úhozů od not. Mini dálnice s cílovou čárou aktivace, po písničce vyhodnocení
a log `overlay_log_*.csv` (časy úhozů, OD klávesa – výchozí Space, `-OdKey`). Test bez hry: `-DemoAt 32 -DemoShot x.png`.
Hra musí běžet v režimu okna na celou obrazovku. Overlay ukazuje „zahraj MEZERNÍKEM <barva> notu“, mezerník se počítá i do
synchronizace. První test (2026-12-01, 1 chyba): skóre 145 194; model s jednou chybou dává 144 081–157 161 podle místa
chyby (145 194 ≈ chyba mezi 2:27 a 2:54), bez chyby by měl dát ≈157 400 (načasování podle logu). Druhý test (2 chyby na konci, 3:53+): skóre 152 399, předpověď modelu 154 100 (−1,1 %; příčina neznámá: Perfect/Good mezi průchody,
nebo body za držení/OD). Ověření: nahrát další průchod s OD a porovnat skóre po každé aktivaci. Uživatel má problém
přeskakovat očima z not na overlay → přidán zvukový odpočet (hluboký tón 4 s předem `-WarnS`, 3 kliky po 2 dobách `-CountClicks`/`-CountEvery`
– kliky na každou dobu byly při 158 BPM moc rychlé – a tón na notě; `-AudioLeadMs`, `-NoSound`)
a `-Compact` (malé okno vpravo od dráhy u hit linie, 3–2–1–TEĎ). Další krok: čistý průchod s `-Compact`.

## Soubory pro písničky
Každá písnička má vlastní `NAZEV.mid`, `events_NAZEV.csv`, `overlay_NAZEV.json`; overlay se spouští s `-Json`.
Bez `-Json` čte `overlay.json` (= Die With A Smile). `song.mid` je teď Beanie. `data/fullsong1.mp4` už ve složce není.

## Další kroky
1. Otestovat doporučené aktivace ve hře (první skutečný test celého řetězce) a porovnat skóre s předpovědí 158 942.
2. (hotovo) 4 chybějící tmavě červené noty našel log overlaye: úhozy F na stejných místech v obou průchodech bez noty
   v chartu. Opraveno `signal_mix` 0.5 + `hi_threshold` 70 (signál = půl průměr, půl maximum přes R,G,B).
3. Později: squeeze (posun aktivace o ms), stack Overdrive v kapele, tempová mapa pro písničky se změnou tempa, test
   písničky s 6/8, ověření bodů pro lead/drums.

## Prostředí
Lokálně (Claude Code na Windows) je video dostupné a OpenCV běží přes `wsl -e python3` – detekci lze ladit přímo
(výřezy snímků, signály). V cloudu bez videa jen syntetická data a výstupy od uživatele.
