# PDF → G-Code für den Stiftplotter (Ender 5 Pro / Marlin)

`pdf2gcode.py` wandelt eine computergenerierte Vektor-PDF (z. B. 200 × 200 mm,
optional mehrfarbig) in G-Code für einen Ender 5 Pro mit Marlin um. Text wird
dabei in Pfade umgewandelt, Kurven werden abgeflacht, und jeder Pfad wird
**genau einmal** gezeichnet. Mehrfarbige PDFs können mit `--color` in eine
G-Code-Datei pro Farbe aufgeteilt werden.
Dünne Füllungen wie Handschrift-Buchstaben werden auf Wunsch als **Mittellinie**
(Skelett) geplottet, damit der Stift nicht außen und innen an jeder Kontur entlangfährt.

```
pdf2gcode.py          Konverter (das eigentliche Werkzeug)
pyproject.toml        Projektdefinition (Abhängigkeiten: PyMuPDF, NumPy)
uv.lock               festgeschriebene Versionen, von uv genutzt
demo/make_demo_pdf.py erzeugt eine 200×200-mm-Testseite
demo/demo.pdf         Beispielseite
demo/demo.gcode       daraus erzeugter G-Code
demo/demo.preview.svg Vorschau der Werkzeugwege
```

![Vorschau der Werkzeugwege: schwarz = zeichnen, rot = verfahren](demo/demo.preview.png)

## Installation (uv + uv.lock)

Das Projekt ist ein uv-Projekt: Python-Version und Abhängigkeiten (PyMuPDF,
NumPy) stehen in `.python-version`/`pyproject.toml` und `uv.lock`. Die Umgebung
wird von uv aus dem Lockfile erstellt – **kein manuelles venv, kein `pip install`**:

```bash
uv sync --locked                       # Umgebung exakt nach uv.lock
uv run --locked pdf2gcode.py demo/demo.pdf -o demo/demo.gcode
```

`--locked` stellt sicher, dass wirklich die Versionen aus `uv.lock` verwendet
werden (uv bricht ab, falls `pyproject.toml` und Lockfile auseinanderlaufen,
statt das Lockfile still zu verändern). Ändern sich Abhängigkeiten, einmal
`uv lock` ausführen und die neue `uv.lock` committen.

Ohne uv läuft das Skript weiterhin, solange PyMuPDF (und für `CENTERLINE`
zusätzlich NumPy) in der aktiven Python-Umgebung installiert sind; reine
SVG-Eingabe ohne Text braucht keine Zusatzpakete.
Das Skript selbst ist ab Python 3.9 lauffähig, das Projekt pinnt Python 3.15.

## Schnellstart

```bash
uv run --locked pdf2gcode.py zeichnung.pdf                # -> zeichnung.gcode
uv run --locked pdf2gcode.py zeichnung.pdf -o plot.gcode --preview
uv run --locked pdf2gcode.py mehrfarbig.pdf --color black --color red -o plot.gcode
uv run --locked pdf2gcode.py demo/demo.pdf -o demo/demo.gcode
```

Die wichtigsten Werte stehen **oben im Skript** im Block `KONFIGURATION` und
lassen sich zusätzlich über Kommandozeilen-Optionen überschreiben.

## Parameter (oben im Skript)

| Parameter | Bedeutung | Standard |
|---|---|---|
| `Z_DRAW` | Z, bei der der Stift das Papier berührt | `-0.10` mm |
| `Z_LIFT` | Z für alle Verfahrwege (Stift oben) | `1.00` mm (empfohlen: 3–5) |
| `Z_PRE_HOME` | Bett vor dem Homen absenken (0 = aus) | `5.00` mm |
| `Z_PARK` | Z am Job-Ende (Stift frei zum Abnehmen) | `50.00` mm |
| `Z_FEED` | Vorschub für Z-Bewegungen | `600` mm/min |
| `F_DRAW` | Zeichengeschwindigkeit | `1800` mm/min (30 mm/s) |
| `F_TRAVEL` | Verfahrgeschwindigkeit | `5000` mm/min (83 mm/s) |
| `PEN_DWELL_MS` | Wartezeit nach Stift-Absenken (0 = aus) | `0` ms |
| `PEN_WIDTH` | physische Strichbreite der Stiftspitze | `0.5` mm |
| `CENTERLINE` | dünne Füllungen als Mittellinie plotten | an |
| `BED_X`, `BED_Y` | Verfahrbereich (Ender 5 Pro) | `220` × `220` mm |
| `HOME_CMD` | Homing-Befehl(e), eine Zeile pro Befehl | `G28 X Y` |
| `CENTER_ON_BED`, `TOP_ALIGN` | X zentrieren, Oberkante hinten ausrichten | an / an |
| `SCALE`, `OFFSET_X/Y` | Skalierung, Offsets (ohne Zentrierung) | 1.0 / 10 mm |
| `ROTATE_DEG`, `MIRROR_X` | Drehen / Spiegeln | 0 / aus |
| `CURVE_TOLERANCE` | max. Abweichung beim Abflachen von Kurven | `0.05` mm |
| `SIMPLIFY` | Punkte-Reduktion (RDP), 0 = aus | `0.01` mm |
| `ORDER` | Pfadreihenfolge: `nearest` oder `source` | `nearest` |
| `DEDUPE` | identische Pfade nur einmal zeichnen | an |
| `HATCH` | Füllungen schraffieren statt nur Umriss | aus |
| `DASHES` | gestrichelte Linien als Striche | aus (durchgezogen) |
| `COLORS` | Farben für je eine G-Code-Datei | `[]` (einfarbig) |
| `COLOR_TOLERANCE` | max. RGB-Abweichung für die Farberkennung | 24 |
| `ALLOW_OUT_OF_BOUNDS` | Koordinaten außerhalb des Betts erlauben | aus |

### Kommandozeile (Auszug)

```
-o/--output DATEI      Ziel-Datei (Default: <input>.gcode)
-p/--page N            Seite der PDF (Default: 1)
--z-draw / --z-lift / --z-park / --z-feed / --pre-home
--f-draw / --f-travel
--scale / --offset-x / --offset-y / --center / --no-center
--top-align / --no-top-align
--rotate 0|90|180|270  --mirror-x
--simplify MM          --order nearest|source --allow-out-of-bounds
--pen-width MM         physische Stiftbreite (Centerline + Vorschau)
--centerline / --no-centerline
--hatch [MM]           Füllungen schraffieren (Abstand in mm)
--color [LABEL=]FARBE  eine G-Code-Datei pro Farbe (mehrfach angeben)
--dashes / --no-dashes
--no-home              kein G28 (Maschine ist bereits gehomed)
--park / --no-park     --motors-off (M84 am Ende)
--preview [DATEI]      Vorschau-SVG der Werkzeugwege
-v/--verbose
```

## Strichbreite und Ein-Linien-Text

Der G-Code selbst kennt **keine Strichbreite**: Eine Bahn ist immer eine Linie.
Wie dick sie auf dem Papier wird, entscheidet allein die **Stiftspitze**. Der
Parameter `PEN_WIDTH` beschreibt genau diese physische Breite:

* Er steuert, ob eine dünne Füllung als Mittellinie gezeichnet wird.
* Er wird als Linienbreite in der Vorschau-SVG verwendet, damit die Vorschau
  realistisch aussieht.

`stroke-width` aus der PDF/SVG wird für den Plotter nicht ausgewertet – eine
breitere Kontur im PDF wird also nicht automatisch breiter geplottet. Wenn der
Stift breiter ist als die gezeichnete Form (typisch bei Handschrift-Schriften),
fährt der Konverter die Form nur **einmal** entlang der Mittellinie ab:

```bash
uv run --locked pdf2gcode.py handschrift.pdf --pen-width 0.6 --preview
```

Das funktioniert für Füllungen, deren Strichdicke (abgeschätzt über
`2·Fläche/Umfang`) höchstens `PEN_WIDTH` beträgt. Breite Füllungen (z. B. ein
fetter Titel oder eine große schwarze Fläche) bleiben als Umriss bzw. werden mit
`--hatch` schraffiert. Mit `--no-centerline` lässt sich das alte Verhalten
(Kontur innen und außen) erzwingen.

Kleine Punkte (i-Punkte, die Pünktchen von ä/ö/ü, Satzzeichen) werden als kurzer
Stich gesetzt und bleiben auch dann erhalten, wenn das Raster-Skelett sie
sonst verlieren würde.

Für den Plot gilt: `PEN_WIDTH` an die tatsächliche Stiftspitze anpassen (z. B.
0,3 mm für einen dünnen Fineliner, 0,8 mm für einen Marker). Die Vorschau zeigt
dann bereits die richtige Strichdicke.

## Mehrfarbige PDFs

Mit `--color` (oder `--colour`) wird für jede angegebene Farbe eine eigene
G-Code-Datei erzeugt. Die Dateien werden nacheinander mit dem jeweiligen Stift
gedruckt; da alle Layer dieselbe Platzierung verwenden, entsteht beim
Übereinanderdrucken wieder das mehrfarbige PDF.

```bash
uv run --locked pdf2gcode.py zeichnung.pdf \
  --color black --color red --color '#00a0ff' \
  -o plot.gcode --preview
```

Das erzeugt `plot_black.gcode`, `plot_red.gcode` und `plot_00a0ff.gcode`
(jeweils mit eigener Vorschau). Zusätzlich schreibt `--preview` eine
**Gesamtvorschau** `plot.preview.svg`: alle gewählten Farben übereinander, ohne
Verfahrwege – so sieht man vor dem Plot, wie das fertige Bild wirkt. Bei eigener
Vorschaudatei (`--preview datei.svg`) ist das die Gesamtvorschau, die
Layer-Vorschauen heißen dann `datei_<label>.svg`. Optional lässt sich der
G-Code-Dateiname mit `LABEL=FARBE` selbst festlegen:

```bash
uv run --locked pdf2gcode.py zeichnung.pdf \
  --color schwarz=#000000 --color rot=#e4002b -o karte.gcode
# -> karte_schwarz.gcode, karte_rot.gcode
```

Alternativ lassen sich die Farben auch oben im Skript setzen:
`COLORS = ["black", "#e4002b"]`.

Farbspezifikation:

* Hex (`#ff0000`, `#f00`), `rgb(...)` und gängige Namen (`black`, `red`,
  `green`, `blue`, `yellow`, ...).
* Die PDF-Farbe wird über ihren RGB-Wert zugeordnet. `COLOR_TOLERANCE` (Standard
  24) ist die maximal erlaubte Abweichung pro Kanal; exakte Hex-Werte sind am
  sichersten.
* Weiß bleibt Papier und wird nicht geplottet. Im Mehrfarben-Modus werden auch
  helle Farben (z. B. Gelb) gezeichnet, wenn sie explizit angegeben sind.
* Nicht gewählte Farben werden ignoriert; das Skript gibt aus, wie viele Pfade
  betroffen waren. Wird keine der gewählten Farben gefunden, listet der Fehler
  die tatsächlich gefundenen Farben auf.

Die Platzierung (inkl. `TOP_ALIGN`) wird aus **allen** Pfaden der Seite
berechnet, nicht nur aus der aktuellen Farbe. Dadurch liegen auch separat
erzeugte Layer exakt übereinander. Jede G-Code-Datei enthält ihren eigenen
Start-/Homing-Ablauf; das Papier muss zwischen den Farben fixiert bleiben, und
der neue Stift muss vor dem Start wieder auf dem Papier stehen (`G92 Z0`).

Ohne `--color` bleibt das bisherige Verhalten erhalten: eine einzige G-Code-
Datei mit allen dunklen Vektoren.

## Platzierung und Ausrichtung auf dem Bett

Standardmäßig wird die Zeichnung **oben ausgerichtet**: Die Oberkante der
gezeichneten Inhalte (Bounding-Box) liegt an der **hinteren Bettkante**
(Y = `BED_Y` = 220 mm), horizontal wird die PDF-Seite zentriert. Das ist wichtig,
weil der Stift **vor der Düse** sitzt: Würde die Zeichnung vorne ausgerichtet,
läge der tiefste Punkt bei Y < 0 und der Stift schriebe neben dem Bett bzw. in
der Luft. Oben ausgerichtet bleibt der Stift-Versatz vorne als Reserve.

```
Bett 220 × 220 (Draufsicht, hinten = oben)
┌──────────────────────────────┐  ← hintere Kante: Oberkante der Zeichnung
│  ┌────────────────────────┐  │
│  │      Zeichnung         │  │
│  └────────────────────────┘  │
│                              │
│         Reserve für          │
│         Stift-Versatz        │
└──────────────────────────────┘  ← vorne
```

Ausgerichtet wird die **Tinte**, nicht das PDF-Seitenrechteck: Eine PDF mit
Rand oben darf oben über das Bett hinausragen, solange die Zeichnung selbst
innerhalb liegt. Beispiel Demo (200 × 200 mm Seite, Tinte 178,2 mm hoch):
Bounding-Box **Y 41,8…220,0 mm**.

X wird weiterhin über die PDF-Seitenbreite zentriert; bei ungleichmäßigen
Rändern ist die Tinte in X entsprechend verschoben. Gespiegelt oder gedreht wird
nichts (`MIRROR_X = False`, `ROTATE_DEG = 0`).

Vertikal zentrieren statt oben ausrichten:

```bash
uv run --locked pdf2gcode.py zeichnung.pdf --no-top-align
```

Ohne automatische Platzierung (explizite Offsets):

```bash
uv run --locked pdf2gcode.py zeichnung.pdf --no-center --offset-x 10 --offset-y 10
```

`OFFSET_X`/`OFFSET_Y` sind dann der Abstand der **linken unteren Seitenecke**
vom Bett-Ursprung (vorn links); `TOP_ALIGN` ist dabei aus.

## Sicherheit: Start, Ende, Z-Höhen

Der erzeugte G-Code ist so aufgebaut, dass der Stift **nie abgesenkt verfährt**:

```gcode
G21                ; Millimeter
G90                ; absolute Koordinaten
G94                ; Vorschub in mm/min
G92 Z0             ; Startposition (Stift auf Papier) = Z 0
G0 Z5 F600         ; Bett absenken (Z_PRE_HOME), Stift frei
G28 X Y            ; Homing, ohne dass der Stift schleift
G0 Z1 F600         ; Reisehöhe Z_LIFT
G0 X30 Y200 F5000   ; mit angehobenem Stift zum Startpunkt
G1 Z0 F600         ; Stift absenken
G1 F1800
G1 X… Y…           ; zeichnen
G1 Z1 F600         ; Stift anheben
…
G0 Z50 F600        ; am Ende hoch anheben
M400               ; Bewegungen abwarten
```

Es werden **keine Extrusionsbefehle** erzeugt (`E` bleibt unangetastet) – der
Drucker wird ausschließlich als Plotter mit Stifthalter benutzt.

Zusätzlich prüft das Skript vor dem Schreiben:

* `Z_LIFT` muss **größer als** `Z_DRAW` sein, `Z_PARK` nicht kleiner als `Z_LIFT`.
  Bei aktivem `Z_PRE_HOME` muss auch dieser Wert über `Z_DRAW` liegen.
* Alle Koordinaten müssen im Verfahrbereich liegen (`BED_X`/`BED_Y`) – sonst
  bricht der Konverter mit einer klaren Meldung ab, statt in die Endstops zu fahren.
* Jeder Pfad wird vor dem Verfahren angehoben; nur wenn ein Pfad exakt dort
  beginnt, wo der vorige endet, bleibt der Stift unten (kein Doppelzeichnen, kein
  unnötiges Tippen).

### Wichtig: Z = 0 und der Startzustand

Der G-Code benutzt **absolute Z-Koordinaten**. `G92` bewegt nichts, es sagt nur
„die aktuelle Position ist jetzt Z = 0“. Entscheidend ist deshalb, **wo der
Stift steht, wenn der Job startet**.

Mit der aktuellen Konfiguration

```python
Z_DRAW = 0.00
Z_LIFT = 1.00
Z_PRE_HOME = 5.00
HOME_CMD = "G28 X Y"
```

sieht der Anfang des G-Codes so aus:

```
G92 Z0     ; Startposition (Stift auf Papier) = Z 0
G0 Z5      ; Bett 5 mm absenken, Stift ist frei
G28 X Y    ; X/Y homen, ohne dass der Stift schleift
G0 Z1      ; auf Reisehöhe Z_LIFT
G0 X… Y…   ; zum Startpunkt fahren
G1 Z0      ; Stift absenken (Papier)
```

**Der Job muss mit dem Stift auf dem Papier gestartet werden.** `G92 Z0` setzt
die aktuelle Position auf 0 – das ist die Papieroberfläche. Danach senkt
`Z_PRE_HOME` das Bett ab, **bevor** gehomed wird; der Stift schleift beim Homing
also nicht über das Papier. Startest du dagegen mit angehobenem Stift, ist die
Bezugshöhe falsch und `G1 Z0` drückt den Stift ins Papier.

Wichtig: `Z_PRE_HOME` funktioniert nur, wenn `HOME_CMD` **nur X/Y** homed (also
`G28 X Y`) und kein eigenes `G92` enthält. Das Skript bricht mit einer Meldung
ab, wenn `HOME_CMD` Z homed oder `G92` enthält. `Z_PRE_HOME = 0` schaltet die
Absenkung aus.

`Z_LIFT` ist die Höhe für alle Verfahrwege **nach** dem Homing. `1` mm ist sehr
knapp; welliges Papier, Klebeband oder Klammern können den Stift erfassen –
3–5 mm sind sicherer (z. B. `--z-lift 4`).

**Variante mit vollständigem Homing:** `Z_PRE_HOME = 0` setzen und
`HOME_CMD = "G28"` (alle Achsen). Dann fährt auch Z auf den Endstop, und
`Z_DRAW` ist die Z-Position, bei der der Stift das Papier berührt (z. B. `1.0`
mm, wenn die Spitze 1 mm unter der Düse liegt). Voraussetzung: Der Stifthalter
ist so montiert, dass der Stift beim Homing nicht ins Bett gedrückt wird.

`Z_DRAW` ggf. leicht negativ wählen (z. B. `-0.1`), wenn der Stift bei Z = 0
aufliegt und der Halter etwas Andruck braucht; der Konverter erlaubt Werte bis
`-0.5`. Bei einem federnden Stifthalter sind kleine negative Werte meist
besser als positive.

## Was konvertiert wird

* **Vektoren** (Linien, Rechtecke, Kreise, Bézierkurven, Pfade) werden zu Polylinien
  in mm; Kreise/Bögen werden mit einstellbarer Toleranz abgeflacht.
* **Text** wird beim PDF-Import über PyMuPDF in Pfade umgewandelt (keine Schrift
  nötig). Dünne Buchstaben-Striche (z. B. Handschrift-Schriften) werden als
  **Mittellinie** gezeichnet; dicke/bold Konturen bleiben als Umriss.
* **Füllungen** werden standardmäßig als **Umriss** gezeichnet. Dünne Füllungen
  (Strichdicke ≤ `PEN_WIDTH`) werden zur Mittellinie reduziert. Mit `--hatch`
  (z. B. `--hatch 0.8`) werden breite Füllungen zusätzlich schraffiert – richtig
  auch bei Löchern (Even-Odd-Regel).
* **Weiße Flächen** werden ignoriert. Ohne `--color` werden nur dunkle Konturen
  gezeichnet; mit `--color` werden die explizit gewählten Farben geplottet
  (auch helle wie Gelb).
* **Mehrfarbige Vektoren**: mit `--color` entsteht pro Farbe eine eigene
  G-Code-Datei (siehe Abschnitt „Mehrfarbige PDFs“).
* **Duplikate**: identische Pfade (z. B. Fill + Stroke derselben Kontur oder
  doppelt gezeichnete Linien) werden erkannt und nur einmal ausgegeben.
* **Rasterbilder** können nicht geplottet werden – das Skript warnt.

### Grenzen

* Ohne `--color` nur Schwarz-Weiß-Vektoren; Graustufen/Halbton werden als
  „dunkel“ behandelt. Mehrfarbige Rasterbilder werden weiterhin nicht geplottet.
* Die Mittellinien-Erkennung arbeitet mit einem Raster-Skelett; sehr feine
  Details können dadurch leicht geglättet werden. Für exakte Konturen
  `--no-centerline` verwenden.
* `clip-path` wird ignoriert (Warnung) – Beschnitt wird also nicht berücksichtigt.
* Gestrichelte Linien werden standardmäßig durchgezogen gezeichnet (`--dashes`
  schaltet echte Striche ein, was viele Stiftbewegungen bedeutet).
* SVG-Eingabe: Text muss in Pfade konvertiert sein. Inline-Styles (`style=`,
  z. B. von Inkscape) werden ausgewertet; CSS-Klassen (`class=`) und externe
  Stylesheets nicht. Für PDFs ist das irrelevant.

## Kontrolle vor dem echten Plot

1. **Vorschau** erzeugen: `--preview` schreibt ein SVG mit Zeichenwegen (in der
   jeweiligen Farbe, einfarbig schwarz) und Verfahrwegen (rot gestrichelt). Das
   SVG lässt sich im Browser öffnen. Bei mehreren Farben kommt zusätzlich eine
   Gesamtvorschau ohne Verfahrwege dazu (siehe „Mehrfarbige PDFs“).
2. **Trockenlauf**: `--z-draw 3 --z-lift 6` – der Stift bleibt deutlich über dem
   Papier, alle Wege werden trotzdem abgefahren.
3. Erst danach mit echtem `Z_DRAW` plotten. Papier mit Klebeband fixieren und
   darauf achten, dass der Stift nicht an Halterungen oder Kabeln hängen bleibt.

## Beispiel

```bash
$ uv run --locked pdf2gcode.py demo/demo.pdf -o demo/demo.gcode --preview
OK  demo.pdf -> demo.gcode
    Seite 200.0 x 200.0 mm | 109 Pfade (109 vor Dedupe) | Zeichenweg 3.28 m
    Bounding-Box: X 18.0..202.0  Y 41.8..220.0 mm (Bett 220x220)
    Vorschau: demo/demo.preview.svg
```

Der Kopf des G-Codes enthält immer Quelle, Datum, Seitenmaß, Pfadanzahl,
Zeichen-/Verfahrweg, geschätzte Zeit und die aktiven Z-/F-Parameter.
