# festival_od – optimalizace Overdrive

Najde, kde přesně aktivovat Overdrive (double points), aby výsledné skóre bylo nejvyšší.
Bez externích knihoven, Python 3.8+.

## Použití
```
python -m festival_od song.mid --list-tracks
python -m festival_od song.mid --track "PART GUITAR" --difficulty expert
python -m festival_od song.chart                 # Clone Hero / YARG formát
python -m festival_od song.mid --rules moje_pravidla.json
```
(spouštěj z nadřazené složky balíčku `festival_od/`)

Výstup: základní skóre, skóre při "hladové" aktivaci (hned jak to jde), skóre při optimální
aktivaci a seznam aktivací (takt, doba v taktu, čas v písničce, délka okna, zisk).

## Co je ověřené a co ne
Z veřejných zdrojů: max. násobič 4× (Lead, bicí) a 6× (bass, vokály); Overdrive násobič
zdvojnásobí; fráze dokončené během aktivace ji prodlužují; chyba násobič vynuluje.

**Změřeno hráčem (Tap Vocals):**
- jedna dokončená fráze = 25 % baru; aktivace je možná už po jedné frázi,
- fráze dokončená během aktivace ji prodlouží o dalších 25 % baru,
- plný bar trvá ~32 beatů (Overdrive se měří v beatech, ne v sekundách; ověřeno na 4 písničkách),
- násobič roste každých 10 not, nezávisí na obtížnosti ani tempu,
- držená nota se do streaku počítá jako jedna nota bez ohledu na délku (body za držení se ale přičítají do skóre).

**Z dodaného popisu skórování (neověřeno, proti tvému měření by se musely přepsat):** základ 30 bodů
za notu, 12 bodů za beat držení, držení kratší než 1 beat nepřidá nic. Poměr 30 : 12 rozhoduje, jak moc
program upřednostní sustainy.

**Z veřejných zdrojů:** max. násobič 6× (bass, vokály) a 4× (Lead, bicí); Overdrive zdvojnásobí násobič.

**Neověřeno:** že Overdrive násobí přesně ×2 (zdroje to uvádějí, neměřeno), a jestli desátá nota
už dostane vyšší násobič, nebo až jedenáctá (model: až jedenáctá). Výsledky jsou tak přesné, jak
přesná jsou tato čísla.

## Model a omezení
- Předpokládá bezchybné hraní (násobič každé noty je předem známý).
- Sólo skóre; efekt spolupráce kapely (stack Overdrive) se nepočítá.
- Squeeze (posun aktivace o pár ms) zatím není; okna se počítají v beatech, ne v ms.
- Vstup MIDI: noty 96–100 (expert; 84/72/60 pro nižší obtížnosti), fráze Overdrive = nota 116.
  Názvy stop ve Festival MIDI nemusí odpovídat, proto `--track`.
- `config.json` je nastavený pro vokály/bass (6×). Pro Lead a bicí dej `max_multiplier` 4.

## Testy
```
python -m unittest festival_od.tests.test_all
```
Včetně porovnání DP s brute-force na náhodných chartech.

## Extrakce chartu z nahrávky obrazovky (`festival_od.video`)

Potřebuješ `pip install opencv-python numpy`.

**Princip:** program sleduje úzký vodorovný pruh dráhy nad hit linií (aby ho nerušily efekty zásahu).
Když tam nota projede, změní se barva dráhy; z okamžiku změny se spočítá čas noty a podle délky
změny i délka držení. Ve vteřinách je to přesné bez ohledu na perspektivu dráhy. Svítící (Overdrive)
noty se poznají podle toho, že jsou bílé (poměr nejmenšího a největšího barevného kanálu).

**Nahrávání:** pevné rozlišení, co nejvyšší fps (60), bez překryvů a bez změny velikosti okna během
nahrávání. Délka přeletu not ani rychlost dráhy nevadí.

**Postup:**
```
# 1) uložit snímek s mřížkou souřadnic, abys našel pruh dráhy a x-rozsahy drah
python -m festival_od.video frame nahravka.mp4 --time 40 --out frame_grid.png

# 2) upravit festival_od/video/video_config.json (scan_y, lanes = úzké pruhy uprostřed drah)
#    a překontrolovat, kam míří (červené obdélníky):
python -m festival_od.video frame nahravka.mp4 --time 40 --config video_config.json --out check.png

# 3) vytáhnout chart (tempo písničky v BPM jako čtvrťové doby; takt např. 3/4)
python -m festival_od.video extract nahravka.mp4 --config video_config.json --bpm 120 --timesig 4/4 --out song.mid

# 4) optimalizace
python -m festival_od song.mid --track "PART GUITAR"
```
`--bpm auto` zkusí tempo odhadnout z čar dob, které jsou v nahrávce vidět (ne vždy jsou vidět všechny; program
hledá mřížku, která sedí na co nejvíc z nich). Vždy zkontroluj výpis "Beat grid" proti známému tempu.
Při změnách tempa v písničce dej `--tempo-map mapa.json` (`[[cas_ve_videu_s, bpm], ...]`).
`--song-start` je čas ve videu, kde je beat 0 (jinak se bere první nota; ovlivní jen čísla taktů ve výpisu,
ne výsledek optimalizace). Pro ladění: `--dump-signals signaly.csv`.

**Známé limity:** nota začínající přesně na konci držení v téže dráze splyne s držením; akordy se
sloučí do jedné noty; hranice dvou frází, které na sebe navazují bez běžné noty mezi nimi, program
nepozná (rozdělení řídí `phrase_gap_beats`). Tempo se zadává ručně.

### Nahrávání: 60 fps
Při 30 fps je hlava noty na pruhu vidět 1–2 snímky, takže se noty ztrácejí a časy jsou méně přesné.
Program při <50 fps varuje. Nahrávej 60 fps s dostatečným bitrate (komprese dělá šum v pruhu).

### Kontrola a ladění skóre
```
python3 -m festival_od.video extract fullsong.mp4 --config festival_od/video/video_config.json --bpm auto --timesig 3/4 --out song.mid --dump-events events.csv
```
Výpis obsahuje seznam frází (čas ve videu a počet svítících not) – porovnej se hrou.

Hodnoty bodů za notu a za držení v `config.json` jsou z neověřeného dokumentu. Změř je z nahrávky: pauzni video
na 6+ místech (v mezeře mezi notami, různě v písničce) a zapiš si čas videa a skóre ze hry do `samples.csv`:
```
60.0,11722
90.0,23480
...
```
```
python3 -m festival_od.video calibrate events.csv samples.csv --bpm 158
```
Výsledek (body za notu a za beat držení) přepiš do `config.json` (`note_points`, `sustain_points_per_beat`).
