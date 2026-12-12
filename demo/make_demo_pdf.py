#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Erzeugt demo/demo.pdf — eine 200 x 200 mm Schwarz-Weiss-Testseite.

Aufruf:  uv run --locked demo/make_demo_pdf.py
(nur zum Testen des Konverters, nicht Teil des eigentlichen Werkzeugs)
"""

import math
import os

import pymupdf

MM = 72 / 25.4
W = H = 200 * MM


def mm(v: float) -> float:
    return v * MM


def main() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)

    # Titel und Untertitel
    page.insert_text((16 * MM, 22 * MM), "PEN PLOTTER", fontsize=11 * MM,
                     fontname="hebo", color=(0, 0, 0))
    page.insert_text((16 * MM, 31 * MM), "200 x 200 mm  ·  Ender 5 Pro  ·  Testseite",
                     fontsize=3.6 * MM, fontname="helv", color=(0, 0, 0))
    page.draw_line(pymupdf.Point(mm(16), mm(35)), pymupdf.Point(mm(184), mm(35)),
                   color=(0, 0, 0), width=1.2)

    # Rahmen mit Ecken
    page.draw_rect(pymupdf.Rect(mm(12), mm(40), mm(188), mm(188)),
                   color=(0, 0, 0), width=0.7)
    for cx, cy in ((12, 40), (188, 40), (12, 188), (188, 188)):
        page.draw_line(pymupdf.Point(mm(cx - 4), mm(cy)),
                       pymupdf.Point(mm(cx + 4), mm(cy)), width=1.4)
        page.draw_line(pymupdf.Point(mm(cx), mm(cy - 4)),
                       pymupdf.Point(mm(cx), mm(cy + 4)), width=1.4)

    # Konzentrische Kreise (testet Kurvenabflachung)
    for r in (18, 26, 34):
        page.draw_circle(pymupdf.Point(mm(60), mm(85)), mm(r),
                         color=(0, 0, 0), width=0.8)

    # Spirale
    shape = page.new_shape()
    pts = []
    for i in range(720):
        a = i * 0.045
        r = 2 + i * 0.045
        pts.append(pymupdf.Point(mm(140 + r * math.cos(a)),
                                 mm(85 + r * math.sin(a))))
    for a, b in zip(pts, pts[1:]):
        shape.draw_line(a, b)
    shape.finish(color=(0, 0, 0), width=0.6)
    shape.commit()

    # Bezierkurven
    shape = page.new_shape()
    shape.draw_bezier(pymupdf.Point(mm(30), mm(150)),
                      pymupdf.Point(mm(60), mm(120)),
                      pymupdf.Point(mm(90), mm(180)),
                      pymupdf.Point(mm(120), mm(150)))
    shape.draw_bezier(pymupdf.Point(mm(120), mm(150)),
                      pymupdf.Point(mm(140), mm(130)),
                      pymupdf.Point(mm(160), mm(170)),
                      pymupdf.Point(mm(180), mm(150)))
    shape.finish(color=(0, 0, 0), width=1.0)
    shape.commit()

    # Schraffurfeld aus Einzellinien (technische Zeichnung)
    for i in range(11):
        x = 30 + i * 6
        page.draw_line(pymupdf.Point(mm(x), mm(160)),
                       pymupdf.Point(mm(x + 6), mm(176)),
                       color=(0, 0, 0), width=0.5)

    # Gefuellte Flaeche (wird standardmaessig als Umriss gezeichnet)
    page.draw_rect(pymupdf.Rect(mm(148), mm(160), mm(180), mm(180)),
                   color=None, fill=(0, 0, 0))

    # Gestrichelte Konstruktionslinie
    page.draw_line(pymupdf.Point(mm(16), mm(192)), pymupdf.Point(mm(184), mm(192)),
                   color=(0, 0, 0), width=0.5, dashes="[2 1.5] 0")

    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo.pdf")
    doc.save(out)
    print(f"geschrieben: {out}")


if __name__ == "__main__":
    main()
