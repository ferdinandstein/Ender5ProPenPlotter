#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pdf2gcode.py — PDF/SVG -> G-Code fuer Stiftplotter (Marlin, Ender 5 Pro)

Eingabe : computergenerierte Vektor-PDF (typ. 200 x 200 mm, optional mehrfarbig)
          optional auch SVG (Pfade; Text muss in Pfade konvertiert sein)
Ausgabe : G-Code (G21 = mm, G90 = absolut), Stift wird pro Pfad genau einmal gezeichnet

Abhaengigkeiten:         PyMuPDF (PDF) und NumPy (CENTERLINE), beide in uv.lock
    uv sync --locked            # Umgebung exakt nach uv.lock anlegen/aktualisieren
    uv run --locked pdf2gcode.py zeichnung.pdf
(SVG-Eingabe ohne Text funktioniert ohne Zusatzpakete.)

Beispiele:
    uv run --locked pdf2gcode.py zeichnung.pdf
    uv run --locked pdf2gcode.py zeichnung.pdf -o plot.gcode --preview
    uv run --locked pdf2gcode.py zeichnung.pdf --z-draw 0.2 --z-lift 2.5 --f-draw 1500
    uv run --locked pdf2gcode.py zeichnung.svg --hatch 0.8  # Flaechen schraffieren
    uv run --locked pdf2gcode.py farbig.pdf --color black --color red -o plot.gcode
"""

from __future__ import annotations

import argparse
import datetime as _dt
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

# =============================================================================
#  KONFIGURATION  —  hier die Werte fuer den eigenen Plotter anpassen
#  Alle Laengen in mm, alle Vorschuebe in mm/min (Marlin-Standard)
# =============================================================================

# --- Stift / Z-Achse ---------------------------------------------------------
Z_DRAW = -0.10  # Stift auf dem Papier (Z beim Zeichnen)
Z_LIFT = 1.00  # Stift angehoben (Z fuer alle Verfahrwege)
Z_PARK = 50.00  # Stift am Job-Ende anheben (Freigabe zum Abnehmen)
Z_FEED = 600  # Vorschub fuer Z-Bewegungen (mm/min) -> 10 mm/s
PEN_DWELL_MS = 0  # optionales Warten nach Stift-Absenken/-Anheben (ms)
# Bett direkt beim Start absenken, damit der Stift beim Homen nicht schleift.
# Der Stift steht beim Start auf dem Papier; diese Position wird als Z=0
# gesetzt, dann das Bett um Z_PRE_HOME mm abgesenkt. 0 = aus.
Z_PRE_HOME = 5.0

# --- Geschwindigkeiten -------------------------------------------------------
F_DRAW = 1800  # Zeichengeschwindigkeit (mm/min)  -> 30 mm/s
F_TRAVEL = 5000  # Verfahrgeschwindigkeit (mm/min)  -> 83 mm/s

# --- Maschine (Ender 5 Pro) --------------------------------------------------
BED_X = 220.0  # nutzbarer Verfahrbereich X (mm)
BED_Y = 220.0  # nutzbarer Verfahrbereich Y (mm)
HOME_CMD = "G28 X Y"  # Homing-Befehl(e), pro Zeile ein Befehl (";" = Kommentar).
# "G28 X Y" homed nur X/Y; Z bleibt stehen. Mit Z_PRE_HOME > 0 setzt der Job
# vorher die Startposition (Stift auf Papier) als Z=0 und senkt das Bett ab.
# Deshalb darf HOME_CMD Z NICHT homen (kein blankes "G28", kein "G28 Z") und
# kein eigenes "G92 Z..." enthalten. Wer Z homen will: Z_PRE_HOME = 0 setzen
# und "G28" verwenden; dann gilt Z_DRAW relativ zum Z-Endstop.
START_X = None  # Startpunkt vor dem ersten Pfad (None = erster Pfadpunkt)
START_Y = None
PARK = False  # Nach dem Zeichnen zu PARK_X/PARK_Y fahren?
PARK_X = 0.0
PARK_Y = 0.0
MOTORS_OFF = False  # am Ende M84 (Motoren aus)? Standard: aus, Position halten

# --- Seitenplatzierung -------------------------------------------------------
SCALE = 1.0  # Skalierung der Zeichnung (1.0 = 1:1)
CENTER_ON_BED = True  # X mittig aufs Bett; Y je nach TOP_ALIGN
TOP_ALIGN = True  # Oberkante der Zeichnung an die hintere Bettkante legen
# Der Stift sitzt vor der Duese. Oben ausgerichtet bleibt vorne Platz, damit
# der Stift nicht neben dem Papier landet.
OFFSET_X = 10.0  # linker Rand in mm (nur wenn CENTER_ON_BED = False)
OFFSET_Y = 10.0  # vorderer Rand in mm (nur wenn CENTER_ON_BED = False)
MIRROR_X = False  # horizontal spiegeln (fuer von hinten bedruckte Folien)
ROTATE_DEG = 0  # 0 / 90 / 180 / 270 Grad drehen

# --- Stiftbreite / Ein-Linien-Text -------------------------------------------
PEN_WIDTH = 0.5  # physische Strichbreite der Stiftspitze (mm)
CENTERLINE = True  # duenne Fuellungen (Buchstaben) als Mittellinie plotten
# Der G-Code kennt keine Strichbreite: eine Bahn ist immer so breit wie die
# Stiftspitze. PEN_WIDTH steuert die Vorschau und die Centerline-Erkennung.
# Bei CENTERLINE wird eine gefuellte Form, deren Strichducke (2*Flaeche/Umfang)
# hoechstens PEN_WIDTH betraegt, als Skelett/Mittellinie gezeichnet. Dadurch
# faehrt der Stift bei Handschrift-Buchstaben nur EINMAL entlang des Strichs
# statt aussen und innen an der Kontur entlang. Breite Fuellungen bleiben Umriss.

# --- Pfadaufbereitung --------------------------------------------------------
CURVE_TOLERANCE = 0.05  # max. Abweichung beim Abflachen von Kurven (mm)
SIMPLIFY = 0.01  # Punkte-Reduktion (Ramer-Douglas-Peucker, mm); 0 = aus
MIN_SEGMENT = 0.01  # kuerzere Teilstuecke verwerfen (mm)
ORDER = "nearest"  # "nearest" = kurze Wege, "source" = PDF-Reihenfolge
DEDUPE = True  # identische Pfade nur einmal zeichnen
DASHES = False  # gestrichelte Linien als Striche zeichnen (sonst durchgezogen)
HATCH = False  # gefuellte Flaechen schraffieren (statt nur Umriss)
HATCH_SPACING = 0.8  # Schraffurabstand (mm)
HATCH_ANGLE = 45.0  # Schraffurwinkel (Grad)

# --- Mehrfarben-Druck --------------------------------------------------------
COLORS: list[str] = []  # z. B. ["black", "#e4002b"]; leer = eine G-Code-Datei

# --- Sicherheit --------------------------------------------------------------
ALLOW_OUT_OF_BOUNDS = False  # True = Koordinaten ausserhalb des Betts zulassen
WHITE_THRESHOLD = 0.75  # Farben heller als das gelten als "Weiss" -> ignorieren
COLOR_TOLERANCE = 24  # max. RGB-Abweichung pro Kanal fuer Farberkennung

# =============================================================================


# -----------------------------------------------------------------------------
#  Datenstrukturen
# -----------------------------------------------------------------------------
@dataclass
class Polyline:
    """Ein zu zeichnender Pfad in Plotter-Koordinaten (mm, Ursprung vorn links)."""

    pts: list[tuple[float, float]]
    closed: bool = False
    dash: tuple[float, ...] | None = None  # Strichmuster (mm), None = durchgezogen
    color: tuple[int, int, int] | None = None  # RGB, nur fuer Mehrfarben-Modus

    @property
    def length(self) -> float:
        total = sum(math.dist(a, b) for a, b in zip(self.pts, self.pts[1:]))
        if self.closed and len(self.pts) > 2:
            total += math.dist(self.pts[-1], self.pts[0])
        return total


@dataclass
class PageInfo:
    width_mm: float = 200.0
    height_mm: float = 200.0
    warnings: list[str] = field(default_factory=list)


@dataclass
class ColorSpec:
    label: str
    rgb: tuple[int, int, int]
    raw: str


# -----------------------------------------------------------------------------
#  2D-Affinmatrix (SVG-Reihenfolge: x' = a*x + c*y + e ; y' = b*x + d*y + f)
# -----------------------------------------------------------------------------
Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def mat_mul(m: Matrix, n: Matrix) -> Matrix:
    a1, b1, c1, d1, e1, f1 = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def mat_apply(m: Matrix, p: tuple[float, float]) -> tuple[float, float]:
    a, b, c, d, e, f = m
    x, y = p
    return (a * x + c * y + e, b * x + d * y + f)


def mat_scale(m: Matrix) -> float:
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0


_NUM_RE = re.compile(r"[+-]?(?:\d*\.\d+|\d+\.?)(?:[eE][+-]?\d+)?")


class _Scanner:
    """Kleiner Tokenizer fuer SVG-Pfaddaten ('d'-Attribut)."""

    def __init__(self, text: str):
        self.s = text
        self.i = 0
        self.n = len(text)

    def skip(self) -> None:
        while self.i < self.n and self.s[self.i] in " \t\r\n,":
            self.i += 1

    def end(self) -> bool:
        self.skip()
        return self.i >= self.n

    def peek(self) -> str:
        self.skip()
        return self.s[self.i] if self.i < self.n else ""

    def number(self) -> float:
        self.skip()
        m = _NUM_RE.match(self.s, self.i)
        if not m:
            raise ValueError(
                f"Zahl erwartet an Position {self.i}: {self.s[self.i:self.i + 20]!r}"
            )
        self.i = m.end()
        return float(m.group())

    def flag(self) -> int:
        self.skip()
        if self.i < self.n and self.s[self.i] in "01":
            v = int(self.s[self.i])
            self.i += 1
            return v
        return 1 if self.number() else 0


def _dist_point_line(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 <= 1e-18:
        return math.dist(p, a)
    t = ((px - ax) * dx + (py - ay) * dy) / L2
    if t < 0.0:
        return math.dist(p, a)
    if t > 1.0:
        return math.dist(p, b)
    cx, cy = ax + t * dx, ay + t * dy
    return math.dist(p, (cx, cy))


def _flatten_cubic(p0, p1, p2, p3, tol, out, depth=0) -> None:
    if depth >= 24 or (
        _dist_point_line(p1, p0, p3) <= tol and _dist_point_line(p2, p0, p3) <= tol
    ):
        out.append(p3)
        return
    p01 = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)
    p12 = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)
    p23 = ((p2[0] + p3[0]) / 2, (p2[1] + p3[1]) / 2)
    p012 = ((p01[0] + p12[0]) / 2, (p01[1] + p12[1]) / 2)
    p123 = ((p12[0] + p23[0]) / 2, (p12[1] + p23[1]) / 2)
    mid = ((p012[0] + p123[0]) / 2, (p012[1] + p123[1]) / 2)
    _flatten_cubic(p0, p01, p012, mid, tol, out, depth + 1)
    _flatten_cubic(mid, p123, p23, p3, tol, out, depth + 1)


def _arc_to_cubics(p0, rx, ry, phi_deg, large, sweep, p1):
    """SVG-Ellipsenbogen -> Liste von kubischen Bezier-Segmenten (SVG-Spez. F.6)."""
    if rx == 0 or ry == 0:
        return []
    rx, ry = abs(rx), abs(ry)
    phi = math.radians(phi_deg)
    cosphi, sinphi = math.cos(phi), math.sin(phi)
    dx2, dy2 = (p0[0] - p1[0]) / 2.0, (p0[1] - p1[1]) / 2.0
    x1p = cosphi * dx2 + sinphi * dy2
    y1p = -sinphi * dx2 + cosphi * dy2
    lam = (x1p**2) / (rx**2) + (y1p**2) / (ry**2)
    if lam > 1.0:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    coef = math.sqrt(max(0.0, num / den)) if den > 0 else 0.0
    if large == sweep:
        coef = -coef
    cxp = coef * rx * y1p / ry
    cyp = -coef * ry * x1p / rx
    cx = cosphi * cxp - sinphi * cyp + (p0[0] + p1[0]) / 2.0
    cy = sinphi * cxp + cosphi * cyp + (p0[1] + p1[1]) / 2.0

    def ang(ux, uy, vx, vy):
        return math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)

    theta1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dtheta = ang(
        (x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry
    )
    if not sweep and dtheta > 0:
        dtheta -= 2 * math.pi
    elif sweep and dtheta < 0:
        dtheta += 2 * math.pi

    nseg = max(1, int(math.ceil(abs(dtheta) / (math.pi / 2))))
    delta = dtheta / nseg
    t = 4.0 / 3.0 * math.tan(delta / 4.0)
    segs = []
    th = theta1
    for _ in range(nseg):
        cos1, sin1 = math.cos(th), math.sin(th)
        th2 = th + delta
        cos2, sin2 = math.cos(th2), math.sin(th2)

        def pt(c, s):
            x = rx * c
            y = ry * s
            return (cosphi * x - sinphi * y + cx, sinphi * x + cosphi * y + cy)

        q1 = pt(cos1 - t * sin1, sin1 + t * cos1)
        q2 = pt(cos2 + t * sin2, sin2 - t * cos2)
        q3 = pt(cos2, sin2)
        segs.append((q1, q2, q3))
        th = th2
    return segs


def parse_path_d(d: str, tol: float) -> list[tuple[list[tuple[float, float]], bool]]:
    """SVG-Pfaddaten -> Liste von (Punktliste, geschlossen)."""
    sc = _Scanner(d)
    subpaths: list[tuple[list[tuple[float, float]], bool]] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    pts: list[tuple[float, float]] = []
    cmd: str | None = None
    last_c1 = None  # letzter kubischer Kontrollpunkt (fuer S)
    last_q = None  # letzter quadratischer Kontrollpunkt (fuer T)

    def flush(closed: bool = False) -> None:
        nonlocal pts
        if len(pts) >= 2:
            subpaths.append((pts, closed))
        pts = []

    while not sc.end():
        ch = sc.peek()
        if ch.isalpha():
            cmd = ch
            sc.i += 1
        elif cmd is None:
            raise ValueError("Pfaddaten beginnen nicht mit einem Befehl")
        else:
            if cmd == "M":
                cmd = "L"
            elif cmd == "m":
                cmd = "l"

        if cmd is None:
            break
        up = cmd.upper()
        rel = cmd.islower()
        ox, oy = cur if rel else (0.0, 0.0)

        if up == "M":
            x, y = sc.number() + ox, sc.number() + oy
            flush()
            cur = start = (x, y)
            pts = [cur]
            last_c1 = last_q = None
        elif up == "L":
            x, y = sc.number() + ox, sc.number() + oy
            if not pts:
                pts = [cur]
            cur = (x, y)
            pts.append(cur)
            last_c1 = last_q = None
        elif up == "H":
            x = sc.number() + ox
            if not pts:
                pts = [cur]
            cur = (x, cur[1])
            pts.append(cur)
            last_c1 = last_q = None
        elif up == "V":
            y = sc.number() + oy
            if not pts:
                pts = [cur]
            cur = (cur[0], y)
            pts.append(cur)
            last_c1 = last_q = None
        elif up == "C":
            c1 = (sc.number() + ox, sc.number() + oy)
            c2 = (sc.number() + ox, sc.number() + oy)
            p = (sc.number() + ox, sc.number() + oy)
            if not pts:
                pts = [cur]
            _flatten_cubic(cur, c1, c2, p, tol, pts)
            last_c1, last_q = c2, None
            cur = p
        elif up == "S":
            c1 = (2 * cur[0] - last_c1[0], 2 * cur[1] - last_c1[1]) if last_c1 else cur
            c2 = (sc.number() + ox, sc.number() + oy)
            p = (sc.number() + ox, sc.number() + oy)
            if not pts:
                pts = [cur]
            _flatten_cubic(cur, c1, c2, p, tol, pts)
            last_c1, last_q = c2, None
            cur = p
        elif up == "Q":
            q = (sc.number() + ox, sc.number() + oy)
            p = (sc.number() + ox, sc.number() + oy)
            c1 = (
                cur[0] + 2.0 / 3.0 * (q[0] - cur[0]),
                cur[1] + 2.0 / 3.0 * (q[1] - cur[1]),
            )
            c2 = (p[0] + 2.0 / 3.0 * (q[0] - p[0]), p[1] + 2.0 / 3.0 * (q[1] - p[1]))
            if not pts:
                pts = [cur]
            _flatten_cubic(cur, c1, c2, p, tol, pts)
            last_q, last_c1 = q, None
            cur = p
        elif up == "T":
            q = (2 * cur[0] - last_q[0], 2 * cur[1] - last_q[1]) if last_q else cur
            p = (sc.number() + ox, sc.number() + oy)
            c1 = (
                cur[0] + 2.0 / 3.0 * (q[0] - cur[0]),
                cur[1] + 2.0 / 3.0 * (q[1] - cur[1]),
            )
            c2 = (p[0] + 2.0 / 3.0 * (q[0] - p[0]), p[1] + 2.0 / 3.0 * (q[1] - p[1]))
            if not pts:
                pts = [cur]
            _flatten_cubic(cur, c1, c2, p, tol, pts)
            last_q, last_c1 = q, None
            cur = p
        elif up == "A":
            rx, ry, rot = sc.number(), sc.number(), sc.number()
            large, sweep = sc.flag(), sc.flag()
            p = (sc.number() + ox, sc.number() + oy)
            if not pts:
                pts = [cur]
            for q1, q2, q3 in _arc_to_cubics(cur, rx, ry, rot, large, sweep, p):
                _flatten_cubic(cur, q1, q2, q3, tol, pts)
                cur = q3
            cur = p
            last_c1 = last_q = None
        elif up == "Z":
            if pts:
                if math.dist(pts[-1], start) > 1e-9:
                    pts.append(start)
                flush(closed=True)
            cur = start
            last_c1 = last_q = None
        else:
            raise ValueError(f"Unbekannter Pfadbefehl: {cmd!r}")

    flush(closed=False)
    return subpaths


# -----------------------------------------------------------------------------
#  SVG-Parser (auch fuer die SVG-Ausgabe von PyMuPDF)
# -----------------------------------------------------------------------------
_SHAPE_TAGS = {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}
_INHERITED = (
    "fill",
    "stroke",
    "stroke-width",
    "stroke-dasharray",
    "fill-opacity",
    "stroke-opacity",
    "opacity",
    "fill-rule",
    "display",
    "visibility",
)


def _tag(el) -> str:
    t = el.tag if isinstance(el.tag, str) else ""
    return t.rsplit("}", 1)[-1]


def _local_attr(el, name: str) -> str | None:
    if name in el.attrib:
        return el.attrib[name]
    for k, v in el.attrib.items():
        if k.rsplit("}", 1)[-1] == name:
            return v
    return None


def _parse_transform(s: str | None) -> Matrix:
    m = IDENTITY
    if not s:
        return m
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", s):
        vals = [
            float(v)
            for v in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?", args)
        ]
        if name == "matrix" and len(vals) == 6:
            t = tuple(vals)  # type: ignore[assignment]
        elif name == "translate" and vals:
            t = (1.0, 0.0, 0.0, 1.0, vals[0], vals[1] if len(vals) > 1 else 0.0)
        elif name == "scale" and vals:
            sx = vals[0]
            sy = vals[1] if len(vals) > 1 else sx
            t = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif name == "rotate" and vals:
            a = math.radians(vals[0])
            ca, sa = math.cos(a), math.sin(a)
            r = (ca, sa, -sa, ca, 0.0, 0.0)
            if len(vals) >= 3:
                cx, cy = vals[1], vals[2]
                r = mat_mul(mat_mul((1, 0, 0, 1, cx, cy), r), (1, 0, 0, 1, -cx, -cy))
            t = r
        elif name == "skewX" and vals:
            t = (1.0, 0.0, math.tan(math.radians(vals[0])), 1.0, 0.0, 0.0)
        elif name == "skewY" and vals:
            t = (1.0, math.tan(math.radians(vals[0])), 0.0, 1.0, 0.0, 0.0)
        else:
            continue
        m = mat_mul(m, t)
    return m


def _parse_length(s: str | None, default: float = 0.0) -> float:
    if not s:
        return default
    s = s.strip()
    m = re.match(r"([-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?)\s*([a-z%]*)", s, re.I)
    if not m:
        return default
    v = float(m.group(1))
    unit = (m.group(2) or "").lower()
    factor = {
        "": 1.0,
        "px": 1.0,
        "pt": 1.0,
        "mm": 72.0 / 25.4,
        "cm": 720.0 / 25.4,
        "in": 72.0,
        "pc": 12.0,
        "q": 72.0 / 101.6,
        "%": 1.0,
    }.get(unit, 1.0)
    return v * factor


def _parse_dash(spec: str | None, scale: float) -> tuple[float, ...] | None:
    """stroke-dasharray -> Strichmuster in mm."""
    if not spec:
        return None
    s = spec.strip().lower()
    if s in ("none", ""):
        return None
    nums = [float(v) for v in re.findall(r"[+-]?(?:\d*\.\d+|\d+\.?)", s)]
    if not nums:
        return None
    vals = tuple(max(0.0, v * scale) for v in nums)
    if all(v <= 1e-6 for v in vals):
        return None
    if len(vals) % 2:
        vals = vals * 2  # ungerade Anzahl wird wiederholt (SVG-Regel)
    return vals


_NAMED_COLORS = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "lime": (0, 255, 0),
    "green": (0, 128, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "cyan": (0, 255, 255),
    "aqua": (0, 255, 255),
    "magenta": (255, 0, 255),
    "fuchsia": (255, 0, 255),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "silver": (192, 192, 192),
    "maroon": (128, 0, 0),
    "olive": (128, 128, 0),
    "navy": (0, 0, 128),
    "teal": (0, 128, 128),
    "purple": (128, 0, 128),
    "orange": (255, 165, 0),
    "brown": (165, 42, 42),
    "pink": (255, 192, 203),
}


def _parse_color(spec: str | None) -> tuple[int, int, int] | None:
    """SVG/PDF-Farbe -> RGB (0..255); None = keine bzw. unbekannte Farbe."""
    if not spec:
        return None
    s = spec.strip().lower()
    if s in ("none", "transparent", "currentcolor") or s.startswith("url("):
        return None
    if s in _NAMED_COLORS:
        return _NAMED_COLORS[s]
    if s.startswith("#"):
        h = s[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h[:3])
        elif len(h) in (6, 8):
            h = h[:6]
        else:
            return None
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            return None
    if s.startswith("rgb"):
        vals = re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?%?", s)
        if len(vals) < 3:
            return None
        out: list[int] = []
        for v in vals[:3]:
            try:
                f = float(v.rstrip("%"))
            except ValueError:
                return None
            if v.endswith("%"):
                f *= 2.55
            out.append(max(0, min(255, int(round(f)))))
        return (out[0], out[1], out[2])
    return None


def _color_darkness(spec: str | None) -> float | None:
    """0 = schwarz, 1 = weiss, None = keine Farbe ('none'/ungueltig)."""
    if not spec:
        return None
    s = spec.strip().lower()
    if s in ("none", "transparent", "currentcolor"):
        return None
    rgb = _parse_color(s)
    if rgb is None:
        # Unbekannte/URL-Farben wie bisher als dunkel behandeln.
        return 0.0
    r, g, b = rgb
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def _is_white(rgb: tuple[int, int, int]) -> bool:
    return min(rgb) >= 250


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _parse_color_specs(values: list[str]) -> list[ColorSpec]:
    """CLI-Farben ([LABEL=]COLOR) in ColorSpec-Liste umwandeln."""
    specs: list[ColorSpec] = []
    used: set[str] = set()
    for raw in values:
        token = raw.strip()
        if not token:
            continue
        label: str | None = None
        spec = token
        if "=" in token:
            label, spec = (part.strip() for part in token.split("=", 1))
        rgb = _parse_color(spec)
        if rgb is None:
            raise SystemExit(
                f"Fehler: Farbe nicht erkannt: {spec!r}. "
                "Beispiele: --color red  --color '#00a0ff'  --color rot=#e4002b"
            )
        if label is None:
            s = spec.strip().lower()
            if s in _NAMED_COLORS:
                label = s
            elif s.startswith("#"):
                label = s[1:]
            else:
                label = f"{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"
        label = re.sub(r"[^A-Za-z0-9._-]+", "_", label).strip("._-").lower()
        label = label or "color"
        base = label
        n = 2
        while label in used:
            label = f"{base}_{n}"
            n += 1
        used.add(label)
        specs.append(ColorSpec(label, rgb, spec))
    return specs


def _nearest_color_index(
    rgb: tuple[int, int, int], specs: list[ColorSpec]
) -> int | None:
    best: int | None = None
    best_d = 10**9
    for i, spec in enumerate(specs):
        d = max(abs(a - b) for a, b in zip(rgb, spec.rgb))
        if d < best_d:
            best, best_d = i, d
    return best if best_d <= COLOR_TOLERANCE else None


def _split_paths_by_color(
    paths: list[Polyline], specs: list[ColorSpec]
) -> tuple[list[list[Polyline]], dict[tuple[int, int, int] | None, int]]:
    """Pfade der naechsten Wunschfarbe zuordnen; nicht passende sammeln."""
    groups: list[list[Polyline]] = [[] for _ in specs]
    unmatched: dict[tuple[int, int, int] | None, int] = {}
    for pl in paths:
        idx = None if pl.color is None else _nearest_color_index(pl.color, specs)
        if idx is None:
            unmatched[pl.color] = unmatched.get(pl.color, 0) + 1
            continue
        pl.color = specs[idx].rgb
        groups[idx].append(pl)
    return groups, unmatched


def _color_suffix_path(path: str, label: str) -> str:
    root, ext = os.path.splitext(path)
    return f"{root}_{label}{ext}"


class SvgReader:
    def __init__(self, toc_mm: float = 0.05, multi_color: bool = False):
        self.tol = toc_mm
        self.multi_color = multi_color
        self.page_w = 200.0
        self.page_h = 200.0
        self.paths: list[Polyline] = []
        self.warnings: list[str] = []
        self.ids: dict[str, ET.Element] = {}
        self._warned: set[str] = set()
        self._use_depth = 0

    def warn_once(self, msg: str) -> None:
        if msg not in self._warned:
            self._warned.add(msg)
            self.warnings.append(msg)

    # -- Hauptlauf ------------------------------------------------------------
    def read(self, svg_text: str) -> None:
        root = ET.fromstring(svg_text)
        self._collect_ids(root)

        vb = _local_attr(root, "viewBox")
        w_attr = _local_attr(root, "width")
        h_attr = _local_attr(root, "height")
        if vb:
            x0, y0, vw, vh = (float(v) for v in re.findall(r"[-+]?[\d.eE+-]+", vb)[:4])
        else:
            vw = _parse_length(w_attr, 566.93)
            vh = _parse_length(h_attr, 566.93)
            x0 = y0 = 0.0
        # SVG-Einheiten -> mm (1 Einheit = 1 pt, wenn width in pt/ohne Einheit)
        unit_pt = _parse_length(w_attr, vw) / vw if vw else 1.0
        self.page_w = vw * unit_pt * 25.4 / 72.0
        self.page_h = vh * unit_pt * 25.4 / 72.0
        mm_per_unit = self.page_w / vw if vw else 1.0

        base = (
            mm_per_unit,
            0.0,
            0.0,
            mm_per_unit,
            -x0 * mm_per_unit,
            -y0 * mm_per_unit,
        )
        self._walk(root, base, {})

    def _collect_ids(self, el) -> None:
        for child in el.iter():
            i = child.attrib.get("id")
            if i:
                self.ids[i] = child

    # -- Traversierung --------------------------------------------------------
    def _walk(self, el, ctm: Matrix, style: dict, from_use: bool = False) -> None:
        tag = _tag(el)
        if tag in ("defs", "clipPath", "mask", "pattern", "marker"):
            return
        if tag == "symbol" and not from_use:
            return

        st = dict(style)
        for k in _INHERITED:
            v = _local_attr(el, k)
            if v is not None:
                st[k] = v
        # Inline-Styles (z. B. von Inkscape: style="fill:none;stroke:#000")
        # haben in SVG Vorrang vor den Praesentationsattributen.
        inline = el.attrib.get("style")
        if inline:
            for decl in inline.split(";"):
                k, sep, v = decl.partition(":")
                if sep and k.strip() and v.strip():
                    st[k.strip()] = v.strip()
        if st.get("display") == "none" or st.get("visibility") in (
            "hidden",
            "collapse",
        ):
            return

        ctm = mat_mul(ctm, _parse_transform(_local_attr(el, "transform")))

        if tag == "use":
            href = _local_attr(el, "href") or _local_attr(el, "xlink:href")
            if not href or not href.startswith("#"):
                return
            target = self.ids.get(href[1:])
            if target is None or self._use_depth > 12:
                return
            tx = _parse_length(_local_attr(el, "x"))
            ty = _parse_length(_local_attr(el, "y"))
            m = mat_mul(ctm, (1.0, 0.0, 0.0, 1.0, tx, ty))
            # symbol/group mit viewBox -> skalieren
            if _tag(target) in ("symbol", "svg"):
                vb = _local_attr(target, "viewBox")
                if vb:
                    x0, y0, vw, vh = (
                        float(v) for v in re.findall(r"[-+]?[\d.eE+-]+", vb)[:4]
                    )
                    uw = _parse_length(_local_attr(el, "width"), vw)
                    uh = _parse_length(_local_attr(el, "height"), vh)
                    if vw and vh:
                        sx, sy = uw / vw, uh / vh
                        m = mat_mul(m, (sx, 0.0, 0.0, sy, -x0 * sx, -y0 * sy))
            self._use_depth += 1
            try:
                self._walk(target, m, st, from_use=True)
            finally:
                self._use_depth -= 1
            return

        if tag in ("g", "a", "switch", "svg"):
            if _local_attr(el, "clip-path"):
                self.warn_once(
                    "clip-path wird ignoriert (Inhalt wird unbeschnitten gezeichnet)"
                )
            for child in el:
                self._walk(child, ctm, st)
            return

        if tag == "image":
            self.warn_once("Rasterbilder werden nicht geplottet (nur Vektoren)")
            return
        if tag == "text":
            self.warn_once(
                "Text im SVG wird nicht geplottet - Text bitte in Pfade umwandeln"
            )
            return
        if tag in _SHAPE_TAGS:
            self._emit(el, tag, ctm, st)
            return
        # unbekannte Container: Kinder weiter durchlaufen
        if len(el):
            for child in el:
                self._walk(child, ctm, st)

    # -- Geometrie eines Elements --------------------------------------------
    def _emit(self, el, tag: str, ctm: Matrix, st: dict) -> None:
        def _num(key: str, default: float = 1.0) -> float:
            try:
                return float(st.get(key, default))
            except TypeError, ValueError:
                return default

        # SVG-Standardwerte: fill = schwarz, stroke = keine
        fill_spec = st.get("fill", "#000000")
        stroke_spec = st.get("stroke", "none")
        fill_rgb = _parse_color(fill_spec)
        stroke_rgb = _parse_color(stroke_spec)
        fill_o = _num("fill-opacity") * _num("opacity")
        stroke_o = _num("stroke-opacity") * _num("opacity")

        if self.multi_color:
            # Im Mehrfarben-Modus zaehlt die Farbe, nicht die Helligkeit.
            # Weiss bleibt Papier und wird nicht gezeichnet.
            active_fill = (
                fill_rgb is not None and not _is_white(fill_rgb) and fill_o > 0.02
            )
            active_stroke = (
                stroke_rgb is not None and not _is_white(stroke_rgb) and stroke_o > 0.02
            )
        else:
            fill_d = _color_darkness(fill_spec)
            stroke_d = _color_darkness(stroke_spec)
            active_fill = (
                fill_d is not None and fill_d <= WHITE_THRESHOLD and fill_o > 0.02
            )
            active_stroke = (
                stroke_d is not None and stroke_d <= WHITE_THRESHOLD and stroke_o > 0.02
            )
        if not active_fill and not active_stroke:
            return

        tol_user = self.tol / max(mat_scale(ctm), 1e-9)
        try:
            subs = self._geometry(el, tag, tol_user)
        except Exception as exc:  # defekte Einzelpfade nicht den Job kosten lassen
            self.warn_once(f"Element <{tag}> konnte nicht gelesen werden: {exc}")
            return

        # Fuellung -> Umriss (und optional Schraffur), Strich -> Linie.
        # Bei gleicher Farbe wird nicht doppelt gezeichnet; bei verschiedenen
        # Farben entstehen getrennte Pfade fuer die einzelnen Farbebenen.
        dash = None
        if active_stroke and DASHES:
            dash = _parse_dash(st.get("stroke-dasharray"), mat_scale(ctm))

        # Eine Fuellung liegt nur vor, wenn sie im SVG ausdruecklich gesetzt ist
        # oder die Kontur geschlossen ist. Sonst wuerde z.B. eine offene Linie
        # als "gefuellt" gelten und ein zweites Mal zurueckgezeichnet werden.
        fill_declared = "fill" in st
        area_shape = tag in ("rect", "circle", "ellipse", "polygon")
        fill_polys: list[list[tuple[float, float]]] = []

        # Duenne Fuellung (typisch: Handschrift-Buchstabe) -> EINE Mittellinie
        # statt Umriss innen und aussen. Nur wenn der Stift die Strichbreite
        # abdeckt; breite Fuellungen bleiben Umriss (oder werden schraffiert).
        fill_possible = active_fill and (
            area_shape or fill_declared or any(closed for _, closed in subs)
        )
        if CENTERLINE and fill_possible and not active_stroke:
            all_polys = [
                [mat_apply(ctm, p) for p in pts] for pts, _ in subs if len(pts) >= 3
            ]
            # Strichbreite auf dem Bett = Seiten-Strichbreite * SCALE
            if all_polys and fill_ribbon_width(all_polys) * abs(SCALE) <= PEN_WIDTH:
                even_odd = st.get("fill-rule", "").strip().lower() == "evenodd"
                skel = centerline_paths(all_polys, even_odd)
                if skel:
                    for pl in skel:
                        pl.color = fill_rgb
                    self.paths.extend(skel)
                    return

        for pts, closed in subs:
            if len(pts) < 2:
                continue
            fill_here = active_fill and (area_shape or fill_declared or closed)
            mm = [mat_apply(ctm, p) for p in pts]
            is_closed = closed or fill_here
            if is_closed and math.dist(mm[0], mm[-1]) > 1e-9:
                mm.append(mm[0])
            if fill_here:
                self.paths.append(
                    Polyline(mm, closed=is_closed, dash=None, color=fill_rgb)
                )
                if HATCH and len(mm) >= 4:
                    fill_polys.append(mm[:-1])
            elif active_stroke:
                # Reine Strichkontur (z. B. Kreis mit fill="none").
                self.paths.append(
                    Polyline(mm, closed=is_closed, dash=dash, color=stroke_rgb)
                )
            else:
                # Offener Teilpfad einer gefuellten Form (typisch: aeussere
                # Font-Kontur). Wie bisher als Linie zeichnen; die Fuellung
                # selbst wird nicht implizit geschlossen.
                self.paths.append(
                    Polyline(mm, closed=is_closed, dash=dash, color=fill_rgb)
                )
            # Strich nur, wenn er nicht schon von einer gleichfarbigen
            # Fuellung abgedeckt wird.
            if fill_here and active_stroke and stroke_rgb != fill_rgb:
                self.paths.append(
                    Polyline(mm, closed=is_closed, dash=dash, color=stroke_rgb)
                )

        if fill_polys:
            for pl in hatch_polygons(
                fill_polys, HATCH_SPACING, HATCH_ANGLE, self.tol
            ):
                pl.color = fill_rgb
                self.paths.append(pl)

    def _geometry(self, el, tag: str, tol: float):
        if tag == "path":
            d = _local_attr(el, "d") or ""
            return parse_path_d(d, tol)
        if tag == "rect":
            x = _parse_length(_local_attr(el, "x"))
            y = _parse_length(_local_attr(el, "y"))
            w = _parse_length(_local_attr(el, "width"))
            h = _parse_length(_local_attr(el, "height"))
            rx = _parse_length(_local_attr(el, "rx"), 0.0)
            ry = _parse_length(_local_attr(el, "ry"), 0.0)
            if w <= 0 or h <= 0:
                return []
            if rx <= 0 and ry <= 0:
                return [
                    ([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], True)
                ]
            rx = min(rx or ry, w / 2)
            ry = min(ry or rx, h / 2)
            pts: list[tuple[float, float]] = []
            corners = [
                ((x + w - rx, y + ry), math.pi * 1.5, math.pi * 0.5),
                ((x + w - rx, y + h - ry), 0.0, math.pi * 0.5),
                ((x + rx, y + h - ry), math.pi * 0.5, math.pi * 0.5),
                ((x + rx, y + ry), math.pi, math.pi * 0.5),
            ]
            for (cx, cy), a0, da in corners:
                n = max(4, int(abs(da) / (math.pi / 16)))
                for i in range(n + 1):
                    a = a0 + da * i / n
                    p = (cx + rx * math.cos(a), cy + ry * math.sin(a))
                    if not pts or math.dist(p, pts[-1]) > 1e-9:
                        pts.append(p)
            if math.dist(pts[0], pts[-1]) > 1e-9:
                pts.append(pts[0])
            return [(pts, True)]
        if tag in ("circle", "ellipse"):
            cx = _parse_length(_local_attr(el, "cx"))
            cy = _parse_length(_local_attr(el, "cy"))
            if tag == "circle":
                rx = ry = _parse_length(_local_attr(el, "r"))
            else:
                rx = _parse_length(_local_attr(el, "rx"))
                ry = _parse_length(_local_attr(el, "ry"))
            if rx <= 0 or ry <= 0:
                return []
            # Segmentanzahl aus zulaessiger Pfeilhoehe (Sagitta) bestimmen
            r = max(rx, ry)
            step = 2.0 * math.sqrt(max(2.0 * tol * r, 1e-12))
            n = int(min(720, max(12, math.ceil(2 * math.pi * r / step))))
            pts = []
            for i in range(n + 1):
                a = 2 * math.pi * i / n
                pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
            return [(pts, True)]
        if tag == "line":
            return [
                (
                    [
                        (
                            _parse_length(_local_attr(el, "x1")),
                            _parse_length(_local_attr(el, "y1")),
                        ),
                        (
                            _parse_length(_local_attr(el, "x2")),
                            _parse_length(_local_attr(el, "y2")),
                        ),
                    ],
                    False,
                )
            ]
        if tag in ("polyline", "polygon"):
            raw = _local_attr(el, "points") or ""
            nums = [
                float(v)
                for v in re.findall(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?", raw)
            ]
            pts = list(zip(nums[0::2], nums[1::2]))
            closed = tag == "polygon"
            if closed and pts and math.dist(pts[0], pts[-1]) > 1e-9:
                pts.append(pts[0])
            return [(pts, closed)]
        return []


# -----------------------------------------------------------------------------
#  Schraffur gefuellter Flaechen (Even-Odd-Regel, wie im PDF/SVG)
# -----------------------------------------------------------------------------
def hatch_polygons(
    polys: list[list[tuple[float, float]]], spacing: float, angle_deg: float, tol: float
) -> list[Polyline]:
    if not polys or spacing <= 0:
        return []
    a = math.radians(angle_deg)
    ca, sa = math.cos(-a), math.sin(-a)

    def rot(p):
        return (p[0] * ca - p[1] * sa, p[0] * sa + p[1] * ca)

    def unrot(p):
        return (p[0] * ca + p[1] * sa, -p[0] * sa + p[1] * ca)

    edges = []
    ys = []
    for poly in polys:
        if len(poly) < 3:
            continue
        rp = [rot(p) for p in poly]
        for i in range(len(rp)):
            p1, p2 = rp[i], rp[(i + 1) % len(rp)]
            if abs(p1[1] - p2[1]) > 1e-12:
                edges.append((p1, p2))
                ys.extend((p1[1], p2[1]))
    if not edges:
        return []

    y = min(ys) + spacing * 0.5
    out: list[Polyline] = []
    safety = 0
    while y < max(ys) and safety < 1_000_000:
        safety += 1
        xs = []
        for (x1, y1), (x2, y2) in edges:
            if (y1 <= y < y2) or (y2 <= y < y1):
                t = (y - y1) / (y2 - y1)
                xs.append(x1 + t * (x2 - x1))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            xa, xb = xs[i], xs[i + 1]
            if xb - xa <= tol:
                continue
            out.append(Polyline([unrot((xa, y)), unrot((xb, y))], closed=False))
        y += spacing
    return out


# -----------------------------------------------------------------------------
#  Ein-Linien-Text: duenne Fuellungen -> Skelett/Mittellinie
# -----------------------------------------------------------------------------
def _numpy():
    try:
        import numpy as np
    except ImportError:
        sys.exit(
            "Fehler: numpy fehlt (wird fuer CENTERLINE benoetigt).\n"
            "    uv sync --locked\n"
            "  Oder mit --no-centerline die Kontur zeichnen."
        )
    return np


def _polygon_area(pts: list[tuple[float, float]]) -> float:
    return 0.5 * sum(
        x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1])
    )


def fill_ribbon_width(polys: list[list[tuple[float, float]]]) -> float:
    """Strichducke einer gefuellten Form abschaetzen (2*Flaeche/Umfang).

    Fuer einen langen duennen Strich gilt Flaeche ~ Laenge*Breite und
    Umfang ~ 2*Laenge, also 2*Flaeche/Umfang ~ Strichbreite.
    """
    area = 0.0
    perim = 0.0
    for pts in polys:
        if len(pts) < 3:
            continue
        area += _polygon_area(pts)
        perim += sum(math.dist(a, b) for a, b in zip(pts, pts[1:] + pts[:1]))
    if perim <= 1e-9:
        return float("inf")
    return abs(2.0 * area / perim)


def _rasterize_polygons(
    polys: list[list[tuple[float, float]]],
    x0: float,
    y0: float,
    res: float,
    w: int,
    h: int,
    even_odd: bool,
):
    """Polygone in ein boolesches Raster fuellen (Nonzero- oder Even-Odd-Regel)."""
    np = _numpy()
    mask = np.zeros((h, w), dtype=bool)
    rows: list[list[tuple[float, int]]] = [[] for _ in range(h)]
    for poly in polys:
        if len(poly) < 3:
            continue
        for i in range(len(poly)):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % len(poly)]
            if y1 == y2:
                continue
            ya, yb = (y1, y2) if y1 < y2 else (y2, y1)
            r0 = max(0, int(math.ceil((ya - y0) / res - 0.5)))
            r1 = min(h - 1, int(math.floor((yb - y0) / res - 0.5)))
            if r1 < r0:
                continue
            direction = 1 if y2 > y1 else -1
            for r in range(r0, r1 + 1):
                y = y0 + (r + 0.5) * res
                if ya <= y < yb:
                    t = (y - y1) / (y2 - y1)
                    rows[r].append((x1 + t * (x2 - x1), direction))

    for r, hits in enumerate(rows):
        if len(hits) < 2:
            continue
        hits.sort()
        wind = 0
        for i in range(len(hits) - 1):
            wind += hits[i][1]
            fill = (i % 2 == 0) if even_odd else (wind != 0)
            if not fill:
                continue
            xa, xb = hits[i][0], hits[i + 1][0]
            c0 = max(0, int(math.ceil((xa - x0) / res - 0.5)))
            c1 = min(w - 1, int(math.floor((xb - x0) / res - 0.5)))
            if c1 >= c0:
                mask[r, c0 : c1 + 1] = True
    return mask


def _thin(mask):
    """Zhang-Suen-Thinning (vektorisiert mit numpy) -> 1-Pixel-Skelett."""
    np = _numpy()
    img = np.pad(mask.astype(np.uint8), 1)
    while True:
        changed = False
        for step in (0, 1):
            n = np.roll(img, 1, 0)
            s = np.roll(img, -1, 0)
            e = np.roll(img, -1, 1)
            w = np.roll(img, 1, 1)
            ne = np.roll(n, -1, 1)
            nw = np.roll(n, 1, 1)
            se = np.roll(s, -1, 1)
            sw = np.roll(s, 1, 1)
            seq = (n, ne, e, se, s, sw, w, nw)
            b = sum(seq)
            a = sum((seq[i] == 0) & (seq[(i + 1) % 8] == 1) for i in range(8))
            if step == 0:
                keep = (
                    (img == 1)
                    & (b >= 2)
                    & (b <= 6)
                    & (a == 1)
                    & (n * e * s == 0)
                    & (e * s * w == 0)
                )
            else:
                keep = (
                    (img == 1)
                    & (b >= 2)
                    & (b <= 6)
                    & (a == 1)
                    & (n * e * w == 0)
                    & (n * s * w == 0)
                )
            if keep.any():
                img[keep] = 0
                changed = True
        if not changed:
            break
    return img[1:-1, 1:-1].astype(bool)


def _components(pixels: set[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """Zusammenhangskomponenten einer Pixelmenge (8-Nachbarschaft)."""
    comps: list[list[tuple[int, int]]] = []
    unseen = set(pixels)
    while unseen:
        p = unseen.pop()
        comp = [p]
        stack = [p]
        while stack:
            r, c = stack.pop()
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    q = (r + dr, c + dc)
                    if q in unseen:
                        unseen.remove(q)
                        comp.append(q)
                        stack.append(q)
        comps.append(comp)
    return comps


def _dot_polyline(x: float, y: float) -> Polyline:
    """Kurzer Stich, der mit dem Stift als Punkt erscheint."""
    dot_len = max(MIN_SEGMENT * 1.2, 0.06)
    return Polyline([(x - dot_len / 2, y), (x + dot_len / 2, y)])


def _vectorize_skeleton(
    skel,
    x0: float,
    y0: float,
    res: float,
    dot_centers: list[tuple[float, float]] | None = None,
) -> list[Polyline]:
    """Skelettpixel zu Polylinien verbinden (8-Nachbarschaft, Sporne entfernen)."""
    np = _numpy()
    out = [_dot_polyline(x, y) for x, y in (dot_centers or ())]

    pix = {(int(r), int(c)) for r, c in np.argwhere(skel)}
    if not pix:
        return out

    # Zusammenhangskomponenten; sehr kleine Komponenten werden zum Punkt.
    comps = _components(pix)

    dots: list[list[tuple[int, int]]] = []
    big: set[tuple[int, int]] = set()
    for comp in comps:
        rs = [p[0] for p in comp]
        cs = [p[1] for p in comp]
        if len(comp) <= 2 or (max(rs) - min(rs) <= 2 and max(cs) - min(cs) <= 2):
            dots.append(comp)
        else:
            big.update(comp)

    dirs = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
    nbr: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for r, c in big:
        ns = []
        for dr, dc in dirs:
            q = (r + dr, c + dc)
            if q not in big:
                continue
            # Treppen-Diagonalen entfernen, sonst entstehen falsche Knoten.
            if dr and dc and ((r + dr, c) in big or (r, c + dc) in big):
                continue
            ns.append(q)
        nbr[(r, c)] = ns

    visited: set[frozenset] = set()
    raw: list[list[tuple[int, int]]] = []

    def walk(start, nxt):
        pts = [start, nxt]
        visited.add(frozenset((start, nxt)))
        prev, cur = start, nxt
        while cur != start and len(nbr.get(cur, ())) == 2:
            a, b = nbr[cur]
            nxt2 = b if a == prev else a
            edge = frozenset((cur, nxt2))
            if edge in visited:
                break
            visited.add(edge)
            pts.append(nxt2)
            prev, cur = cur, nxt2
        return pts

    nodes = sorted(p for p, ns in nbr.items() if len(ns) != 2)
    for p in nodes:
        for q in nbr[p]:
            if frozenset((p, q)) not in visited:
                raw.append(walk(p, q))
    # reine Ringe (alle Knoten haben Grad 2)
    for p in sorted(big):
        if len(nbr.get(p, ())) == 2:
            for q in nbr[p]:
                if frozenset((p, q)) not in visited:
                    raw.append(walk(p, q))
                    break

    for path in raw:
        raw_mm = [(x0 + (c + 0.5) * res, y0 + (r + 0.5) * res) for r, c in path]
        length = sum(math.dist(a, b) for a, b in zip(raw_mm, raw_mm[1:]))
        d0 = len(nbr.get(path[0], ()))
        d1 = len(nbr.get(path[-1], ()))
        if (d0 == 1 or d1 == 1) and length < max(0.15, res * 3):
            continue  # kurzer Sporn
        mm = _rdp(raw_mm, max(SIMPLIFY, res * 1.2))
        if len(mm) < 2 or Polyline(mm).length < MIN_SEGMENT:
            continue
        closed = len(path) > 2 and path[0] == path[-1]
        out.append(Polyline(mm, closed=closed))

    # Punkte (i-Punkte, Satzzeichen) als kurzer Stich, damit sie nicht verschwinden.
    for comp in dots:
        r = sum(p[0] for p in comp) / len(comp)
        c = sum(p[1] for p in comp) / len(comp)
        out.append(_dot_polyline(x0 + (c + 0.5) * res, y0 + (r + 0.5) * res))
    return out


def centerline_paths(
    polys: list[list[tuple[float, float]]], even_odd: bool = False
) -> list[Polyline] | None:
    """Mittellinie einer duennen gefuellten Form; None = nicht moeglich."""
    pts_all = [p for poly in polys for p in poly]
    if len(pts_all) < 3:
        return None
    xmin = min(p[0] for p in pts_all)
    xmax = max(p[0] for p in pts_all)
    ymin = min(p[1] for p in pts_all)
    ymax = max(p[1] for p in pts_all)
    res = min(0.03, max(PEN_WIDTH / 10.0, 0.01))
    pad = 2.0 * res
    w = int(math.ceil((xmax - xmin + 2.0 * pad) / res)) + 1
    h = int(math.ceil((ymax - ymin + 2.0 * pad) / res)) + 1
    if w < 3 or h < 3 or w * h > 3_000_000:
        return None
    mask = _rasterize_polygons(polys, xmin - pad, ymin - pad, res, w, h, even_odd)
    if not mask.any():
        return None

    # i-Punkte und die Punkte von ä/ö/ü sind kleine, kompakte Inseln im Raster.
    # Zhang-Suen loest solche Flaechen manchmal vollstaendig auf, und winzige
    # Skelettpixel werden sonst als Sporn verworfen. Sie werden deshalb vor dem
    # Thinning als Punkt gesichert.
    np = _numpy()
    dot_centers: list[tuple[float, float]] = []
    dot_max_px = max(1.0, 1.5 * PEN_WIDTH) / res
    filled = {(int(r), int(c)) for r, c in np.argwhere(mask)}
    for comp in _components(filled):
        rs = [p[0] for p in comp]
        cs = [p[1] for p in comp]
        if max(rs) - min(rs) + 1 > dot_max_px:
            continue
        if max(cs) - min(cs) + 1 > dot_max_px:
            continue
        dot_centers.append(
            (
                xmin - pad + (sum(cs) / len(cs) + 0.5) * res,
                ymin - pad + (sum(rs) / len(rs) + 0.5) * res,
            )
        )
        for r, c in comp:
            mask[r, c] = False

    if mask.any():
        skel = _thin(mask)
    else:
        skel = mask
    paths = _vectorize_skeleton(
        skel, xmin - pad, ymin - pad, res, dot_centers=dot_centers
    )
    return paths or None


# -----------------------------------------------------------------------------
#  Pfadaufbereitung
# -----------------------------------------------------------------------------
def _rdp(pts: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    if len(pts) < 3 or eps <= 0:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i0, i1 = stack.pop()
        if i1 <= i0 + 1:
            continue
        dmax, idx = -1.0, -1
        for i in range(i0 + 1, i1):
            d = _dist_point_line(pts[i], pts[i0], pts[i1])
            if d > dmax:
                dmax, idx = d, i
        if dmax > eps:
            keep[idx] = True
            stack.append((i0, idx))
            stack.append((idx, i1))
    return [p for p, k in zip(pts, keep) if k]


def clean_paths(paths: list[Polyline]) -> list[Polyline]:
    out: list[Polyline] = []
    for pl in paths:
        pts = []
        for p in pl.pts:
            if not pts or math.dist(p, pts[-1]) > 1e-9:
                pts.append(p)
        closed = pl.closed
        if closed and len(pts) > 2 and math.dist(pts[0], pts[-1]) <= 1e-9:
            pts = pts[:-1]
        if len(pts) < 2:
            continue
        if SIMPLIFY > 0:
            if closed and len(pts) > 3:
                core = _rdp(pts + [pts[0]], SIMPLIFY)[:-1]
                pts = core if len(core) >= 3 else pts
            else:
                pts = _rdp(pts, SIMPLIFY)
        # zu kurze Teilstuecke entfernen (Endpunkt bleibt erhalten)
        pruned = [pts[0]]
        for p in pts[1:]:
            if math.dist(p, pruned[-1]) >= MIN_SEGMENT:
                pruned.append(p)
        if len(pruned) >= 2 and math.dist(pruned[-1], pts[-1]) > 1e-9:
            if math.dist(pruned[-1], pts[-1]) < MIN_SEGMENT:
                pruned[-1] = pts[-1]
            else:
                pruned.append(pts[-1])
        if len(pruned) < 2 or Polyline(pruned).length < MIN_SEGMENT:
            continue
        out.append(Polyline(pruned, closed=closed, dash=pl.dash, color=pl.color))
    return out


def expand_dashes(paths: list[Polyline]) -> list[Polyline]:
    """Gestrichelte Pfade in einzelne Striche zerlegen (Strichmuster in mm)."""
    out: list[Polyline] = []
    for pl in paths:
        pattern = pl.dash
        if not pattern or not any(d > 0 for d in pattern):
            out.append(pl)
            continue
        pts = list(pl.pts)
        if pl.closed and math.dist(pts[0], pts[-1]) > 1e-9:
            pts.append(pts[0])
        pi, remaining, on = 0, max(pattern[0], 1e-6), True
        cur: list[tuple[float, float]] = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            seg = math.dist(a, b)
            if seg <= 1e-12:
                continue
            pos = 0.0
            while pos < seg - 1e-12:
                step = min(remaining, seg - pos)
                pos += step
                remaining -= step
                p = (
                    a[0] + (b[0] - a[0]) * min(pos / seg, 1.0),
                    a[1] + (b[1] - a[1]) * min(pos / seg, 1.0),
                )
                if on:
                    if not cur:
                        cur = [a]
                    cur.append(p)
                if remaining <= 1e-9:
                    # Musterwechsel exactly hier
                    if on:
                        if len(cur) >= 2:
                            out.append(Polyline(cur, color=pl.color))
                        cur = []
                    else:
                        cur = [p]
                    on = not on
                    pi = (pi + 1) % len(pattern)
                    remaining = max(pattern[pi], 1e-6)
        if on and len(cur) >= 2:
            out.append(Polyline(cur, color=pl.color))
    return out


def dedupe_paths(
    paths: list[Polyline], q: float = 0.05, by_color: bool = False
) -> list[Polyline]:
    seen: set[tuple] = set()
    out: list[Polyline] = []
    for pl in paths:
        pts = pl.pts + (
            [pl.pts[0]] if pl.closed and math.dist(pl.pts[0], pl.pts[-1]) > 1e-9 else []
        )
        a = (round(pts[0][0] / q), round(pts[0][1] / q))
        b = (round(pts[-1][0] / q), round(pts[-1][1] / q))
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        key = (
            min(a, b),
            max(a, b),
            round(sum(math.dist(p, q_) for p, q_ in zip(pts, pts[1:])) / q),
            round(min(xs) / q),
            round(max(xs) / q),
            round(min(ys) / q),
            round(max(ys) / q),
            pl.color if by_color else None,
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(pl)
    return out


def order_paths(paths: list[Polyline], start: tuple[float, float]) -> list[Polyline]:
    """Greedy-Naechster-Nachbar; Pfade duerfen dafuer umgedreht werden."""
    remaining = list(paths)
    ordered: list[Polyline] = []
    pos = start
    while remaining:
        best_i, best_rev, best_d = 0, False, float("inf")
        for i, pl in enumerate(remaining):
            d0 = math.dist(pos, pl.pts[0])
            d1 = math.dist(pos, pl.pts[-1])
            if d0 < best_d:
                best_i, best_rev, best_d = i, False, d0
            if d1 < best_d:
                best_i, best_rev, best_d = i, True, d1
        pl = remaining.pop(best_i)
        if best_rev:
            pl = Polyline(
                list(reversed(pl.pts)),
                closed=pl.closed,
                dash=pl.dash,
                color=pl.color,
            )
        ordered.append(pl)
        pos = pl.pts[-1]
    return ordered


def _order_and_start(
    paths: list[Polyline],
) -> tuple[list[Polyline], tuple[float, float]]:
    """Pfade sortieren und Startpunkt bestimmen (gemeinsam fuer alle Farben)."""
    if ORDER == "nearest":
        seed = (
            (
                START_X
                if START_X is not None
                else min(p[0] for pl in paths for p in pl.pts)
            ),
            (
                START_Y
                if START_Y is not None
                else min(p[1] for pl in paths for p in pl.pts)
            ),
        )
        paths = order_paths(paths, seed)
        # Startpunkt = Anfang des ersten Pfads, damit keine Leerfahrt entsteht
        start = (
            START_X if START_X is not None else paths[0].pts[0][0],
            START_Y if START_Y is not None else paths[0].pts[0][1],
        )
    else:
        start = (
            START_X if START_X is not None else paths[0].pts[0][0],
            START_Y if START_Y is not None else paths[0].pts[0][1],
        )
    return paths, start


def transform_to_bed(
    paths: list[Polyline], page: PageInfo
) -> tuple[list[Polyline], float, float]:
    """PDF/SVG-mm (y nach unten) -> Bettkoordinaten (y nach hinten), inkl. Skalierung."""
    rot = int(round(ROTATE_DEG)) % 360
    if rot not in (0, 90, 180, 270):
        raise SystemExit(f"ROTATE_DEG={ROTATE_DEG} nicht unterstuetzt (0/90/180/270)")

    w, h = page.width_mm, page.height_mm
    if rot in (90, 270):
        w, h = h, w

    out_w, out_h = w * SCALE, h * SCALE
    if CENTER_ON_BED:
        ox = (BED_X - out_w) / 2.0
        oy = (BED_Y - out_h) / 2.0
    else:
        ox, oy = OFFSET_X, OFFSET_Y

    def conv(p: tuple[float, float]) -> tuple[float, float]:
        x, y = p
        if rot == 90:  # 90 Grad im Uhrzeigersinn
            x, y = page.height_mm - y, x
        elif rot == 180:
            x, y = page.width_mm - x, page.height_mm - y
        elif rot == 270:  # 90 Grad gegen den Uhrzeigersinn
            x, y = y, page.width_mm - x
        if MIRROR_X:
            x = w - x
        return (ox + x * SCALE, oy + (h - y) * SCALE)

    result = [
        Polyline(
            [conv(p) for p in pl.pts],
            pl.closed,
            dash=tuple(d * SCALE for d in pl.dash) if pl.dash else None,
            color=pl.color,
        )
        for pl in paths
    ]

    # Oberkante der tatsaechlichen Zeichnung (Bounding-Box) an die hintere
    # Bettkante legen. Das PDF-Seitenrechteck kann dabei oben ueberstehen;
    # gezeichnet wird nur innerhalb der Bounding-Box.
    if CENTER_ON_BED and TOP_ALIGN and result:
        ys = [p[1] for pl in result for p in pl.pts]
        shift = BED_Y - max(ys)
        if abs(shift) > 1e-9:
            for pl in result:
                pl.pts = [(x, y + shift) for x, y in pl.pts]
            oy += shift

    return result, ox, oy


# -----------------------------------------------------------------------------
#  PDF -> SVG
# -----------------------------------------------------------------------------
def pdf_to_svg(pdf_path: str, page_no: int) -> tuple[str, int]:
    try:
        import pymupdf  # type: ignore
    except ImportError:
        sys.exit(
            "Fehler: PyMuPDF fehlt (nur fuer PDF-Eingabe noetig).\n"
            "  Im uv-Projekt (nutzt uv.lock):\n"
            "    uv sync --locked\n"
            "    uv run --locked pdf2gcode.py eingabe.pdf\n"
            "  Ohne uv: PyMuPDF in der aktiven Python-Umgebung installieren\n"
            "  (python3 -m pip install pymupdf) oder SVG-Eingabe verwenden."
        )
    with pymupdf.open(pdf_path) as doc:
        if page_no < 1 or page_no > doc.page_count:
            sys.exit(
                f"Fehler: Seite {page_no} existiert nicht (PDF hat {doc.page_count})."
            )
        page = doc[page_no - 1]
        svg = page.get_svg_image(text_as_path=True)
        return svg, doc.page_count


# -----------------------------------------------------------------------------
#  G-Code
# -----------------------------------------------------------------------------
def fmt(v: float, nd: int = 3) -> str:
    if nd == 0:
        return f"{v:.0f}"
    s = f"{v:.{nd}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def check_z() -> None:
    if Z_LIFT <= Z_DRAW:
        raise SystemExit(
            "Fehler: Z_LIFT muss groesser als Z_DRAW sein (Stift muss frei laufen)."
        )
    if Z_PARK < Z_LIFT:
        raise SystemExit("Fehler: Z_PARK darf nicht kleiner als Z_LIFT sein.")
    if Z_DRAW < -0.5:
        raise SystemExit("Fehler: Z_DRAW ist unplausibel (negativ).")
    if Z_PRE_HOME > 0:
        if Z_PRE_HOME <= Z_DRAW:
            raise SystemExit(
                "Fehler: Z_PRE_HOME muss groesser als Z_DRAW sein (Bett absenken)."
            )
        if _home_homes_z():
            raise SystemExit(
                "Fehler: Z_PRE_HOME setzt die Startposition als Z=0, aber HOME_CMD "
                "homed Z oder enthaelt G92.\n"
                '  Bitte HOME_CMD = "G28 X Y" verwenden oder Z_PRE_HOME = 0 setzen.'
            )


def _home_homes_z() -> bool:
    """True, wenn HOME_CMD die Z-Achse bewegt oder die Z-Referenz setzt."""
    for raw in HOME_CMD.splitlines():
        line = raw.split(";")[0].strip().upper().replace(" ", "")
        if line.startswith("G92"):
            return True
        if line.startswith("G28"):
            axes = line[3:]
            if not axes or "Z" in axes:
                return True
    return False


def check_bounds(paths: list[Polyline]) -> tuple[float, float, float, float]:
    xs = [p[0] for pl in paths for p in pl.pts]
    ys = [p[1] for pl in paths for p in pl.pts]
    if not xs:
        raise SystemExit("Fehler: keine zeichenbaren Pfade gefunden.")
    bb = (min(xs), min(ys), max(xs), max(ys))
    if not ALLOW_OUT_OF_BOUNDS:
        if (
            bb[0] < -0.01
            or bb[1] < -0.01
            or bb[2] > BED_X + 0.01
            or bb[3] > BED_Y + 0.01
        ):
            raise SystemExit(
                "Fehler: Zeichnung liegt ausserhalb des Verfahrbereichs "
                f"({bb[0]:.1f},{bb[1]:.1f}) - ({bb[2]:.1f},{bb[3]:.1f}) mm bei Bett "
                f"{BED_X:.0f}x{BED_Y:.0f} mm.\n"
                "Tipp: --scale kleiner waehlen oder --allow-out-of-bounds setzen."
            )
    return bb


def build_gcode(paths: list[Polyline], start: tuple[float, float], meta: dict) -> str:
    L: list[str] = []
    draw_len = sum(pl.length for pl in paths)

    def path_pts(pl: Polyline) -> list[tuple[float, float]]:
        if pl.closed and math.dist(pl.pts[0], pl.pts[-1]) > 1e-9:
            return pl.pts + [pl.pts[0]]
        return pl.pts

    # Verfahrweg vorab bestimmen (fuer Statistik im Header)
    travel_len = 0.0
    pos = start
    for pl in paths:
        pts = path_pts(pl)
        travel_len += math.dist(pos, pts[0])
        pos = pts[-1]
    est_min = draw_len / max(F_DRAW, 1.0) + travel_len / max(F_TRAVEL, 1.0)

    L.append("; ============================================================")
    L.append(";  Pen plotter G-code  |  Marlin  |  Ender 5 Pro")
    L.append(
        f";  Source   : {meta['source']}"
        + (f"  (page {meta['page']})" if meta["page"] else "")
    )
    L.append(f";  Created  : {_dt.datetime.now():%Y-%m-%d %H:%M}")
    L.append(
        f";  Page     : {meta['page_w']:.1f} x {meta['page_h']:.1f} mm"
        f"   scale {SCALE:g}   rotation {int(ROTATE_DEG) % 360} deg"
    )
    L.append(
        f";  Placement: origin {meta['ox']:.2f} / {meta['oy']:.2f} mm"
        + (
            "   top-aligned (drawing top = back edge)"
            if CENTER_ON_BED and TOP_ALIGN
            else ""
        )
    )
    if meta.get("color") is not None:
        label, rgb = meta["color"]
        L.append(f";  Color    : {label}  {_rgb_hex(rgb)}")
    L.append(
        f";  Paths    : {len(paths)}   draw {draw_len / 1000:.2f} m"
        f"   travel {travel_len / 1000:.2f} m   est. {est_min:.1f} min"
    )
    L.append(
        f";  Params   : Z_DRAW={fmt(Z_DRAW)}  Z_LIFT={fmt(Z_LIFT)}"
        f"  F_DRAW={fmt(F_DRAW, 0)}  F_TRAVEL={fmt(F_TRAVEL, 0)}"
        f"  PEN={fmt(PEN_WIDTH)}mm  CENTERLINE={'on' if CENTERLINE else 'off'}"
        + (f"  PRE_HOME={fmt(Z_PRE_HOME)}" if Z_PRE_HOME > 0 else "")
    )
    L.append(";  Notes    : pen is lifted before every travel move;")
    if Z_PRE_HOME > 0:
        L.append(
            f";             bed lowered {fmt(Z_PRE_HOME)} mm before homing"
            " (start with pen on paper);"
        )
    L.append(";             Z=0 is the paper surface, Z_DRAW touches the paper.")
    L.append("; ============================================================")
    L.append("G21 ; units = millimeters")
    L.append("G90 ; absolute positioning")
    L.append("G94 ; feedrate = mm per minute")
    if Z_PRE_HOME > 0:
        L.append("G92 Z0 ; start height (pen on paper) = Z 0")
        L.append(
            f"G0 Z{fmt(Z_PRE_HOME)} F{fmt(Z_FEED, 0)}"
            " ; lower bed, pen clear of paper before homing"
        )
    for raw in HOME_CMD.splitlines():
        line = raw.split(";")[0].strip()
        if line:
            L.append(f"{line} ; home")
    L.append(f"G0 Z{fmt(Z_LIFT)} F{fmt(Z_FEED, 0)} ; pen UP before any XY move")
    L.append(
        f"G0 X{fmt(start[0])} Y{fmt(start[1])} F{fmt(F_TRAVEL, 0)} ; move to start, pen up"
    )

    cur_f: float | None = F_TRAVEL
    pen_down = False
    pos = start

    def travel(x: float, y: float) -> None:
        nonlocal cur_f, pos
        L.append(
            f"G0 X{fmt(x)} Y{fmt(y)}"
            + (f" F{fmt(F_TRAVEL, 0)}" if cur_f != F_TRAVEL else "")
        )
        cur_f = F_TRAVEL
        pos = (x, y)

    def pen(z: float, comment: str) -> None:
        nonlocal cur_f
        L.append(f"G1 Z{fmt(z)} F{fmt(Z_FEED, 0)} ; {comment}")
        cur_f = None  # Vorschub ist jetzt Z -> naechster XY-Move setzt F neu

    for pl in paths:
        pts = path_pts(pl)
        if math.dist(pos, pts[0]) > 1e-6:
            if pen_down:
                L.append(f"G1 Z{fmt(Z_LIFT)} F{fmt(Z_FEED, 0)} ; pen UP")
                pen_down = False
                cur_f = None
            travel(pts[0][0], pts[0][1])
        if not pen_down:
            pen(Z_DRAW, "pen DOWN")
            pen_down = True
            if PEN_DWELL_MS > 0:
                L.append(f"G4 P{PEN_DWELL_MS}")
        if cur_f != F_DRAW:
            L.append(f"G1 F{fmt(F_DRAW, 0)}")
            cur_f = F_DRAW
        for x, y in pts[1:]:
            L.append(f"G1 X{fmt(x)} Y{fmt(y)}")
        pos = pts[-1]

    if pen_down:
        L.append(f"G1 Z{fmt(Z_LIFT)} F{fmt(Z_FEED, 0)} ; pen UP")
    L.append(f"G0 Z{fmt(Z_PARK)} F{fmt(Z_FEED, 0)} ; pen raised for removal")
    if PARK:
        L.append(f"G0 X{fmt(PARK_X)} Y{fmt(PARK_Y)} F{fmt(F_TRAVEL, 0)} ; park")
    L.append("M400 ; wait for moves to finish")
    if MOTORS_OFF:
        L.append("M84 ; steppers off")
    L.append("; End of job")
    return "\n".join(L) + "\n"


# -----------------------------------------------------------------------------
#  Vorschau (SVG der Werkzeugwege)
# -----------------------------------------------------------------------------
def write_preview(
    paths: list[Polyline],
    start: tuple[float, float],
    out_path: str,
    color: tuple[int, int, int] | None = None,
    *,
    show_colors: bool = False,
    travel: bool = True,
) -> None:
    def yy(y: float) -> float:
        return BED_Y - y

    default_stroke = _rgb_hex(color) if color is not None else "#111111"
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{BED_X}mm" height="{BED_Y}mm" '
            f'viewBox="0 0 {BED_X} {BED_Y}">'
        ),
        f'<rect x="0" y="0" width="{BED_X}" height="{BED_Y}" fill="#f7f7f7" stroke="#bbbbbb" stroke-width="0.3"/>',
    ]
    pos = start
    for pl in paths:
        pts = pl.pts + (
            [pl.pts[0]] if pl.closed and math.dist(pl.pts[0], pl.pts[-1]) > 1e-9 else []
        )
        if travel:
            parts.append(
                f'<line x1="{pos[0]:.3f}" y1="{yy(pos[1]):.3f}" x2="{pts[0][0]:.3f}" '
                f'y2="{yy(pts[0][1]):.3f}" stroke="#ee4444" stroke-width="0.12" '
                f'stroke-dasharray="1,1"/>'
            )
        d = " ".join(
            f"{'M' if i == 0 else 'L'}{x:.3f} {yy(y):.3f}"
            for i, (x, y) in enumerate(pts)
        )
        # Gesamtvorschau: jeder Pfad in seiner eigenen Farbe.
        stroke = (
            _rgb_hex(pl.color)
            if show_colors and pl.color is not None
            else default_stroke
        )
        parts.append(
            f'<path d="{d}" fill="none" stroke="{stroke}" '
            f'stroke-width="{PEN_WIDTH:.3f}" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
        )
        pos = pts[-1]
    parts.append("</svg>")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(parts))


# -----------------------------------------------------------------------------
#  Hauptprogramm
# -----------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    global Z_DRAW, Z_LIFT, Z_PARK, Z_FEED, F_DRAW, F_TRAVEL, SCALE, OFFSET_X, OFFSET_Y
    global CENTER_ON_BED, TOP_ALIGN, HATCH, SIMPLIFY, ORDER
    global ALLOW_OUT_OF_BOUNDS, MIRROR_X, ROTATE_DEG
    global HOME_CMD, PARK, HATCH_SPACING, DASHES, MOTORS_OFF, PEN_WIDTH, CENTERLINE
    global Z_PRE_HOME

    ap = argparse.ArgumentParser(
        description="PDF/SVG -> G-Code fuer Stiftplotter (Marlin, Ender 5 Pro). "
        "Die Standardwerte stehen oben im Skript.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    ap.add_argument("input", help="Eingabedatei (.pdf oder .svg)")
    ap.add_argument("-o", "--output", help="Ziel-G-Code (Default: <input>.gcode)")
    ap.add_argument(
        "-p", "--page", type=int, default=1, help="Seite der PDF (1-basiert)"
    )
    ap.add_argument("--z-draw", type=float, help="Stift auf Papier (mm)")
    ap.add_argument("--z-lift", type=float, help="Stift angehoben (mm)")
    ap.add_argument("--z-park", type=float, help="Stift am Ende angehoben (mm)")
    ap.add_argument("--z-feed", type=float, help="Z-Vorschub (mm/min)")
    ap.add_argument(
        "--pre-home",
        type=float,
        help="Bett vor dem Homen absenken (mm, 0 = aus)",
    )
    ap.add_argument("--f-draw", type=float, help="Zeichenvorschub (mm/min)")
    ap.add_argument("--f-travel", type=float, help="Verfahrvorschub (mm/min)")
    ap.add_argument("--scale", type=float, help="Skalierung der Zeichnung")
    ap.add_argument(
        "--offset-x", type=float, help="Rand links (mm), deaktiviert Zentrierung"
    )
    ap.add_argument(
        "--offset-y", type=float, help="Rand vorn (mm), deaktiviert Zentrierung"
    )
    ap.add_argument(
        "--center", dest="center", action="store_true", help="auf Bett zentrieren"
    )
    ap.add_argument(
        "--no-center", dest="center", action="store_false", help="Offsets verwenden"
    )
    ap.set_defaults(center=None)
    ap.add_argument(
        "--top-align",
        dest="top_align",
        action="store_true",
        help="Oberkante der Zeichnung an die hintere Bettkante legen",
    )
    ap.add_argument(
        "--no-top-align",
        dest="top_align",
        action="store_false",
        help="Zeichnung vertikal zentrieren",
    )
    ap.set_defaults(top_align=None)
    ap.add_argument(
        "--rotate", type=float, choices=[0, 90, 180, 270], help="Drehung (Grad)"
    )
    ap.add_argument("--mirror-x", action="store_true", help="horizontal spiegeln")
    ap.add_argument(
        "--hatch",
        nargs="?",
        const=0.8,
        type=float,
        metavar="MM",
        help="Fuellungen schraffieren (Abstand in mm)",
    )
    ap.add_argument("--simplify", type=float, help="Punkte-Reduktion (mm), 0 = aus")
    ap.add_argument(
        "--dashes",
        dest="dashes",
        action="store_true",
        help="gestrichelte Linien als Striche zeichnen",
    )
    ap.add_argument(
        "--no-dashes",
        dest="dashes",
        action="store_false",
        help="alle Linien durchgezogen zeichnen",
    )
    ap.set_defaults(dashes=None)
    ap.add_argument(
        "--pen-width",
        type=float,
        metavar="MM",
        help="physische Stiftbreite (Centerline-Erkennung + Vorschau)",
    )
    ap.add_argument(
        "--centerline",
        dest="centerline",
        action="store_true",
        help="duenne Fuellungen/Buchstaben als Mittellinie plotten",
    )
    ap.add_argument(
        "--no-centerline",
        dest="centerline",
        action="store_false",
        help="Konturen von Fuellungen zeichnen (wie bisher)",
    )
    ap.set_defaults(centerline=None)
    ap.add_argument(
        "--color",
        "--colour",
        dest="colors",
        action="append",
        default=[],
        metavar="[LABEL=]COLOR",
        help=(
            "Farbe fuer eine eigene G-Code-Datei (mehrfach angeben). "
            "Beispiel: --color red --color '#00a0ff' oder --color rot=#e4002b"
        ),
    )
    ap.add_argument(
        "--order", choices=["nearest", "source"], help="Reihenfolge der Pfade"
    )
    ap.add_argument(
        "--allow-out-of-bounds",
        action="store_true",
        help="Koordinaten ausserhalb des Betts zulassen",
    )
    ap.add_argument(
        "--no-home", action="store_true", help="kein G28 (Maschine ist schon gehomed)"
    )
    ap.add_argument(
        "--motors-off", action="store_true", help="am Ende M84 (Motoren aus)"
    )
    ap.add_argument("--park", dest="park", action="store_true", help="am Ende parken")
    ap.add_argument("--no-park", dest="park", action="store_false", help="nicht parken")
    ap.set_defaults(park=None)
    ap.add_argument(
        "--preview",
        nargs="?",
        const=True,
        metavar="SVG",
        help="Vorschau-SVG der Werkzeugwege schreiben",
    )
    ap.add_argument("--verbose", "-v", action="store_true", help="Details ausgeben")
    args = ap.parse_args(argv)

    if args.z_draw is not None:
        Z_DRAW = args.z_draw
    if args.z_lift is not None:
        Z_LIFT = args.z_lift
    if args.z_park is not None:
        Z_PARK = args.z_park
    if args.z_feed is not None:
        Z_FEED = args.z_feed
    if args.pre_home is not None:
        Z_PRE_HOME = args.pre_home
    if args.no_home:
        HOME_CMD = ""
    if args.motors_off:
        MOTORS_OFF = True
    if args.park is not None:
        PARK = args.park
    if args.f_draw is not None:
        F_DRAW = args.f_draw
    if args.f_travel is not None:
        F_TRAVEL = args.f_travel
    if args.scale is not None:
        SCALE = args.scale
    if args.offset_x is not None:
        OFFSET_X = args.offset_x
        CENTER_ON_BED = False
    if args.offset_y is not None:
        OFFSET_Y = args.offset_y
        CENTER_ON_BED = False
    if args.center is not None:
        CENTER_ON_BED = args.center
    if args.top_align is not None:
        TOP_ALIGN = args.top_align
    if args.rotate is not None:
        ROTATE_DEG = args.rotate
    if args.mirror_x:
        MIRROR_X = True
    if args.hatch is not None:
        HATCH = True
        HATCH_SPACING = args.hatch
    if args.simplify is not None:
        SIMPLIFY = args.simplify
    if args.pen_width is not None:
        PEN_WIDTH = args.pen_width
    if args.centerline is not None:
        CENTERLINE = args.centerline
    if PEN_WIDTH <= 0:
        raise SystemExit("Fehler: PEN_WIDTH muss groesser als 0 sein.")
    if args.dashes is not None:
        DASHES = args.dashes
    if args.order is not None:
        ORDER = args.order
    if args.allow_out_of_bounds:
        ALLOW_OUT_OF_BOUNDS = True

    check_z()

    src = args.input
    if not os.path.isfile(src):
        raise SystemExit(f"Fehler: Datei nicht gefunden: {src}")
    ext = os.path.splitext(src)[1].lower()
    out_path = args.output or os.path.splitext(src)[0] + ".gcode"

    if ext == ".pdf":
        svg_text, n_pages = pdf_to_svg(src, args.page)
        if n_pages > 1:
            print(f"Hinweis: PDF hat {n_pages} Seiten, verarbeite Seite {args.page}.")
        page_label = str(args.page)
    elif ext in (".svg", ".svgz"):
        with open(src, "r", encoding="utf-8") as fh:
            svg_text = fh.read()
        page_label = ""
    else:
        raise SystemExit("Fehler: nur .pdf und .svg werden unterstuetzt.")

    color_specs = _parse_color_specs(args.colors or COLORS)
    reader = SvgReader(toc_mm=CURVE_TOLERANCE, multi_color=bool(color_specs))
    reader.read(svg_text)
    page = PageInfo(reader.page_w, reader.page_h, list(reader.warnings))

    paths = clean_paths(reader.paths)
    n_raw = len(paths)
    if DEDUPE:
        paths = dedupe_paths(paths, by_color=bool(color_specs))
    if not paths:
        # Warnungen auch im Fehlerfall zeigen: sonst bleibt z. B. bei einer
        # PDF, die nur ein Rasterbild enthaelt, unklar, warum nichts kommt.
        for w in page.warnings:
            print(f"    ! {w}")
        raise SystemExit(
            "Fehler: keine zeichenbaren Pfade gefunden "
            "(nur Rasterbilder/Text ohne Pfade?)."
        )

    unmatched: dict[tuple[int, int, int] | None, int] = {}
    selected_rgb: set[tuple[int, int, int]] = set()
    if color_specs:
        groups, unmatched = _split_paths_by_color(paths, color_specs)
        selected_rgb = {spec.rgb for spec in color_specs}
        if not any(groups):
            found = ", ".join(
                f"{_rgb_hex(rgb) if rgb else 'ohne Farbe'} ({count})"
                for rgb, count in sorted(
                    unmatched.items(), key=lambda item: -item[1]
                )[:8]
            )
            raise SystemExit(
                "Fehler: keine Pfade fuer die gewaehlten Farben gefunden.\n"
                f"  Gefunden: {found or 'keine'}.\n"
                "  Tipp: Farben z. B. mit --color '#ff0000' angeben."
            )

    # Platzierung immer aus allen Pfaden der Seite berechnen. Dadurch liegen
    # auch getrennt erzeugte Farb-Layer exakt uebereinander.
    paths, ox, oy = transform_to_bed(paths, page)
    if DASHES:
        paths = expand_dashes(paths)
    if color_specs:
        paths = [pl for pl in paths if pl.color in selected_rgb]
    bb = check_bounds(paths)

    if unmatched:
        print(
            f"    ! {sum(unmatched.values())} Pfade mit nicht gewaehlten Farben "
            "ignoriert: "
            + ", ".join(
                f"{_rgb_hex(rgb) if rgb else 'ohne Farbe'} ({count})"
                for rgb, count in sorted(
                    unmatched.items(), key=lambda item: -item[1]
                )[:6]
            )
        )

    def job_meta(
        color: tuple[str, tuple[int, int, int]] | None = None,
    ) -> dict:
        return dict(
            source=os.path.basename(src),
            page=page_label,
            page_w=page.width_mm,
            page_h=page.height_mm,
            ox=ox,
            oy=oy,
            color=color,
        )

    def write_job(
        job_paths: list[Polyline],
        job_start: tuple[float, float],
        meta: dict,
        path: str,
        preview_path: str | None,
        preview_color: tuple[int, int, int] | None = None,
    ) -> None:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(build_gcode(job_paths, job_start, meta))
        if preview_path:
            write_preview(job_paths, job_start, preview_path, preview_color)

    if color_specs:
        # Nach dem Transformieren sind alle Farben noch gesetzt. Die Layer
        # teilen sich dieselbe Platzierung (Top-Align), damit sie exakt
        # uebereinander liegen.
        groups = [[] for _ in color_specs]
        for pl in paths:
            for i, spec in enumerate(color_specs):
                if pl.color == spec.rgb:
                    groups[i].append(pl)
                    break

        outputs: list[tuple[ColorSpec, str, int, float, str | None]] = []
        combined_paths: list[Polyline] = []
        combined_start: tuple[float, float] | None = None
        for spec, group in zip(color_specs, groups):
            if not group:
                print(f"    ! Farbe {spec.label} ({_rgb_hex(spec.rgb)}): keine Pfade")
                continue
            job_paths, start = _order_and_start(group)
            if combined_start is None:
                combined_start = start
            combined_paths.extend(job_paths)
            job_path = _color_suffix_path(out_path, spec.label)
            meta = job_meta((spec.label, spec.rgb))
            if args.preview:
                prev = (
                    _color_suffix_path(args.preview, spec.label)
                    if isinstance(args.preview, str)
                    else os.path.splitext(job_path)[0] + ".preview.svg"
                )
            else:
                prev = None
            write_job(job_paths, start, meta, job_path, prev, spec.rgb)
            draw_len = sum(pl.length for pl in job_paths)
            outputs.append((spec, job_path, len(job_paths), draw_len, prev))

        if not outputs:
            raise SystemExit("Fehler: keine Pfade fuer die gewaehlten Farben gefunden.")
        print(f"OK  {os.path.basename(src)} -> {len(outputs)} G-Code-Dateien")
        print(
            f"    Seite {page.width_mm:.1f} x {page.height_mm:.1f} mm | "
            f"{len(paths)} Pfade ({n_raw} vor Dedupe)"
        )
        print(
            f"    Bounding-Box: X {bb[0]:.1f}..{bb[2]:.1f}  "
            f"Y {bb[1]:.1f}..{bb[3]:.1f} mm (Bett {BED_X:.0f}x{BED_Y:.0f})"
        )
        for spec, job_path, n_paths, draw_len, prev in outputs:
            print(
                f"    {spec.label:<8} {_rgb_hex(spec.rgb)}  "
                f"{os.path.basename(job_path)}  "
                f"({n_paths} Pfade, {draw_len / 1000:.2f} m)"
            )
            if prev:
                print(f"             Vorschau: {prev}")

        # Zusaetzlich eine Gesamtvorschau mit allen Farben (ohne Verfahrwege),
        # damit man das fertige Bild vor dem Plot beurteilen kann.
        if args.preview and len(outputs) > 1 and combined_start is not None:
            combined_prev = (
                args.preview
                if isinstance(args.preview, str)
                else os.path.splitext(out_path)[0] + ".preview.svg"
            )
            write_preview(
                combined_paths,
                combined_start,
                combined_prev,
                show_colors=True,
                travel=False,
            )
            print(f"    Vorschau (alle Farben): {combined_prev}")
    else:
        paths, start = _order_and_start(paths)
        meta = job_meta()
        if args.preview:
            prev = (
                args.preview
                if isinstance(args.preview, str)
                else os.path.splitext(out_path)[0] + ".preview.svg"
            )
        else:
            prev = None
        write_job(paths, start, meta, out_path, prev)
        draw_len = sum(pl.length for pl in paths)
        print(f"OK  {os.path.basename(src)} -> {os.path.basename(out_path)}")
        print(
            f"    Seite {page.width_mm:.1f} x {page.height_mm:.1f} mm | "
            f"{len(paths)} Pfade ({n_raw} vor Dedupe) | "
            f"Zeichenweg {draw_len / 1000:.2f} m"
        )
        print(
            f"    Bounding-Box: X {bb[0]:.1f}..{bb[2]:.1f}  "
            f"Y {bb[1]:.1f}..{bb[3]:.1f} mm (Bett {BED_X:.0f}x{BED_Y:.0f})"
        )
        if prev:
            print(f"    Vorschau: {prev}")
    for w in page.warnings:
        print(f"    ! {w}")
    if args.verbose:
        print(
            f"    Z_DRAW={Z_DRAW}  Z_LIFT={Z_LIFT}  F_DRAW={F_DRAW}  F_TRAVEL={F_TRAVEL}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
