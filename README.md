# PDF → G-Code für den Stiftplotter (Ender 5 Pro / Marlin)

`pdf2gcode.py` wandelt eine computergenerierte Schwarz-Weiß-PDF (z. B. 200 × 200 mm)
in G-Code für einen Ender 5 Pro mit Marlin um. Text wird dabei in Pfade umgewandelt,
Kurven werden abgeflacht, und jeder Pfad wird **genau einmal** gezeichnet.

```
pdf2gcode.py          Konverter (das eigentliche Werkzeug)
demo/make_demo_pdf.py erzeugt eine 200×200-mm-Testseite
demo/demo.pdf         Beispielseite
demo/demo.gcode       daraus erzeugter G-Code
demo/demo.preview.svg Vorschau der Werkzeugwege
```

![Vorschau der Werkzeugwege: schwarz = zeichnen, rot = verfahren](demo/demo.preview.png)

## Installation

PyMuPDF wird nur für PDF-Eingaben benötigt (SVG geht ohne Zusatzpaket). Da
Homebrew-Python keine systemweiten `pip`-Installationen erlaubt (PEP 668),
am besten eine virtuelle Umgebung direkt im Projektordner:

```bash
cd code
python3 -m venv .venv
.venv/bin/python -m pip install pymupdf
.venv/bin/python pdf2gcode.py demo/demo.pdf -o demo/demo.gcode
```

Alternativ mit [uv](https://docs.astral.sh/uv/), ohne venv:

```bash
uv run --with pymupdf pdf2gcode.py demo/demo.pdf -o demo/demo.gcode
```

Getestet mit Python 3.9+ (entwickelt unter 3.15, PyMuPDF 1.28).

## Schnellstart

```bash
python3 pdf2gcode.py zeichnung.pdf                     # -> zeichnung.gcode
python3 pdf2gcode.py zeichnung.pdf -o plot.gcode --preview
python3 pdf2gcode.py demo/demo.pdf -o demo/demo.gcode
```

Die wichtigsten Werte stehen **oben im Skript** im Block `KONFIGURATION` und
lassen sich zusätzlich über Kommandozeilen-Optionen überschreiben.

## Parameter (oben im Skript)

| Parameter | Bedeutung | Standard |
|---|---|---|
| `Z_DRAW` | Z, bei der der Stift das Papier berührt | `0.30` mm |
| `Z_LIFT` | Z für alle Verfahrwege (Stift oben) | `3.00` mm |
| `Z_PARK` | Z am Job-Ende (Stift frei zum Abnehmen) | `10.00` mm |
| `Z_FEED` | Vorschub für Z-Bewegungen | `600` mm/min |
| `F_DRAW` | Zeichengeschwindigkeit | `1800` mm/min (30 mm/s) |
| `F_TRAVEL` | Verfahrgeschwindigkeit | `5000` mm/min (83 mm/s) |
| `PEN_DWELL_MS` | Wartezeit nach Stift-Absenken (0 = aus) | `0` ms |
| `BED_X`, `BED_Y` | Verfahrbereich (Ender 5 Pro) | `220` × `220` mm |
| `HOME_CMD` | Homing-Befehl(e), eine Zeile pro Befehl | `G28` |
| `SCALE`, `OFFSET_X/Y`, `CENTER_ON_BED` | Platzierung auf dem Bett | 1.0 / zentriert |
| `ROTATE_DEG`, `MIRROR_X` | Drehen / Spiegeln | 0 / aus |
| `CURVE_TOLERANCE` | max. Abweichung beim Abflachen von Kurven | `0.05` mm |
| `SIMPLIFY` | Punkte-Reduktion (RDP), 0 = aus | `0.03` mm |
| `ORDER` | Pfadreihenfolge: `nearest` oder `source` | `nearest` |
| `DEDUPE` | identische Pfade nur einmal zeichnen | an |
| `HATCH` | Füllungen schraffieren statt nur Umriss | aus |
| `DASHES` | gestrichelte Linien als Striche | aus (durchgezogen) |
| `ALLOW_OUT_OF_BOUNDS` | Koordinaten außerhalb des Betts erlauben | aus |

### Kommandozeile (Auszug)

```
-o/--output DATEI      Ziel-Datei (Default: <input>.gcode)
-p/--page N            Seite der PDF (Default: 1)
--z-draw / --z-lift / --z-park / --z-feed
--f-draw / --f-travel
--scale / --offset-x / --offset-y / --center / --no-center
--rotate 0|90|180|270  --mirror-x
--simplify MM          --order nearest|source --allow-out-of-bounds
--hatch [MM]           Füllungen schraffieren (Abstand in mm)
--dashes / --no-dashes
--no-home              kein G28 (Maschine ist bereits gehomed)
--park / --no-park     --motors-off (M84 am Ende)
--preview [DATEI]      Vorschau-SVG der Werkzeugwege
-v/--verbose
```

## Sicherheit: Start, Ende, Z-Höhen

Der erzeugte G-Code ist so aufgebaut, dass der Stift **nie abgesenkt verfährt**:

```gcode
G21                ; Millimeter
G90                ; absolute Koordinaten
G94                ; Vorschub in mm/min
G28                ; Homing (über HOME_CMD konfigurierbar)
G0 Z3 F600         ; Stift sofort anheben – vor jeder XY-Bewegung
G0 X30 Y15 F5000   ; mit angehobenem Stift zum Startpunkt
G1 Z0.3 F600       ; Stift absenken
G1 F1800
G1 X… Y…           ; zeichnen
G1 Z3 F600         ; Stift anheben
…
G0 Z10 F600        ; am Ende hoch anheben
M400               ; Bewegungen abwarten
```

Es werden **keine Extrusionsbefehle** erzeugt (`E` bleibt unangetastet) – der
Drucker wird ausschließlich als Plotter mit Stifthalter benutzt.

Zusätzlich prüft das Skript vor dem Schreiben:

* `Z_LIFT` muss **größer als** `Z_DRAW` sein, `Z_PARK` nicht kleiner als `Z_LIFT`.
* Alle Koordinaten müssen im Verfahrbereich liegen (`BED_X`/`BED_Y`) – sonst
  bricht der Konverter mit einer klaren Meldung ab, statt in die Endstops zu fahren.
* Jeder Pfad wird vor dem Verfahren angehoben; nur wenn ein Pfad exakt dort
  beginnt, wo der vorige endet, bleibt der Stift unten (kein Doppelzeichnen, kein
  unnötiges Tippen).

### Wichtig: Z = 0 ist die Papieroberfläche

`G28` fährt auch Z auf den Endstop, d. h. der Stift berührt beim Homing das Papier
(so wie die Düse das Bett). Der Stifthalter muss deshalb so montiert sein, dass die
Stiftspitze etwa auf Düsenhöhe liegt. Danach wird sofort auf `Z_LIFT` angehoben.

Wer Z **nicht** homen will (z. B. weil der Stift länger ist):

1. `HOME_CMD = "G28 X Y\nG92 Z0"` setzen (oder `--no-home`, wenn schon gehomed),
2. Stift manuell auf das Papier absenken, Position als Z = 0 deklarieren (`G92 Z0`),
3. `Z_DRAW` = 0.2–0.4 mm, `Z_LIFT` = 2–5 mm.

`Z_DRAW` am besten empirisch ermitteln: Stift vorsichtig absenken, bis er das Papier
gerade berührt, und die angezeigte Z-Position übernehmen.

## Was konvertiert wird

* **Vektoren** (Linien, Rechtecke, Kreise, Bézierkurven, Pfade) werden zu Polylinien
  in mm; Kreise/Bögen werden mit einstellbarer Toleranz abgeflacht.
* **Text** wird beim PDF-Import über PyMuPDF in Pfade umgewandelt (keine Schrift
  nötig) und als Buchstaben-Kontur gezeichnet.
* **Füllungen** werden standardmäßig als **Umriss** gezeichnet. Mit `--hatch`
  (z. B. `--hatch 0.8`) werden sie zusätzlich schraffiert – richtig auch bei
  Löchern (Even-Odd-Regel). Für Text ist der Umriss meist die bessere Wahl.
* **Weiße Flächen** werden ignoriert (nur dunkle Konturen werden gezeichnet).
* **Duplikate**: identische Pfade (z. B. Fill + Stroke derselben Kontur oder
  doppelt gezeichnete Linien) werden erkannt und nur einmal ausgegeben.
* **Rasterbilder** können nicht geplottet werden – das Skript warnt.

### Grenzen

* Nur Schwarz-Weiß-Vektoren; Graustufen/Halbton werden als „dunkel“ behandelt.
* `clip-path` wird ignoriert (Warnung) – Beschnitt wird also nicht berücksichtigt.
* Gestrichelte Linien werden standardmäßig durchgezogen gezeichnet (`--dashes`
  schaltet echte Striche ein, was viele Stiftbewegungen bedeutet).
* SVG-Eingabe: Text muss in Pfade konvertiert sein; CSS-Klassen (`class=`) werden
  nicht ausgewertet. Für PDFs ist das irrelevant.

## Kontrolle vor dem echten Plot

1. **Vorschau** erzeugen: `--preview` schreibt ein SVG mit Zeichenwegen (schwarz)
   und Verfahrwegen (rot gestrichelt). Das SVG lässt sich im Browser öffnen.
2. **Trockenlauf**: `--z-draw 3 --z-lift 6` – der Stift bleibt deutlich über dem
   Papier, alle Wege werden trotzdem abgefahren.
3. Erst danach mit echtem `Z_DRAW` plotten. Papier mit Klebeband fixieren und
   darauf achten, dass der Stift nicht an Halterungen oder Kabeln hängen bleibt.

## Beispiel

```bash
$ python3 pdf2gcode.py demo/demo.pdf -o demo/demo.gcode --preview
OK  demo.pdf -> demo.gcode
    Seite 200.0 x 200.0 mm | 83 Pfade (83 vor Dedupe) | Zeichenweg 3.44 m
    Bounding-Box: X 18.0..202.0  Y 18.0..196.2 mm (Bett 220x220)
    Vorschau: demo/demo.preview.svg
```

Der Kopf des G-Codes enthält immer Quelle, Datum, Seitenmaß, Pfadanzahl,
Zeichen-/Verfahrweg, geschätzte Zeit und die aktiven Z-/F-Parameter.
