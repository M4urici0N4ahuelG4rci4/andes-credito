"""Kit para dibujar diagramas Excalidraw desde Python.

Genera elementos en formato "skeleton" de Excalidraw; ``scripts/render/render_excalidraw.js``
los convierte con ``convertToExcalidrawElements`` (mide textos, centra etiquetas y une flechas),
guarda el ``.excalidraw`` editable y exporta SVG + PNG.

Incluye una biblioteca de íconos dibujados con primitivas (base de datos, nube, API, rayo,
engranaje, escudo, robot, gráfico, documento, persona, banco, candado, etc.), así el diagrama
se puede seguir editando en excalidraw.com sin depender de imágenes externas.
"""

from __future__ import annotations

import itertools
import json
import math
from pathlib import Path

# ----------------------------------------------------------------------------- paleta (open-color)
C = {
    "ink": "#1e1e1e", "gray": "#495057", "muted": "#868e96", "line": "#ced4da", "white": "#ffffff",
    "blue": "#1971c2", "blue_bg": "#d0ebff", "blue_soft": "#e7f5ff",
    "cyan": "#0c8599", "cyan_bg": "#c5f6fa", "cyan_soft": "#e3fafc",
    "green": "#2f9e44", "green_bg": "#d3f9d8", "green_soft": "#ebfbee",
    "yellow": "#f08c00", "yellow_bg": "#ffec99", "yellow_soft": "#fff9db",
    "orange": "#e8590c", "orange_bg": "#ffd8a8", "orange_soft": "#fff4e6",
    "red": "#e03131", "red_bg": "#ffc9c9", "red_soft": "#fff5f5",
    "pink": "#c2255c", "pink_bg": "#fcc2d7", "pink_soft": "#fff0f6",
    "violet": "#6741d9", "violet_bg": "#d0bfff", "violet_soft": "#f3f0ff",
    "teal": "#099268", "teal_bg": "#c3fae8", "teal_soft": "#e6fcf5",
    "bronze": "#d9480f", "bronze_bg": "#ffd8a8", "silver": "#495057", "silver_bg": "#e9ecef",
    "gold": "#e67700", "gold_bg": "#ffe066", "dark": "#212529",
}
THEMES = {  # stroke, fondo de tarjeta, fondo de zona
    "blue": (C["blue"], C["blue_bg"], C["blue_soft"]),
    "cyan": (C["cyan"], C["cyan_bg"], C["cyan_soft"]),
    "green": (C["green"], C["green_bg"], C["green_soft"]),
    "yellow": (C["yellow"], C["yellow_bg"], C["yellow_soft"]),
    "orange": (C["orange"], C["orange_bg"], C["orange_soft"]),
    "red": (C["red"], C["red_bg"], C["red_soft"]),
    "pink": (C["pink"], C["pink_bg"], C["pink_soft"]),
    "violet": (C["violet"], C["violet_bg"], C["violet_soft"]),
    "teal": (C["teal"], C["teal_bg"], C["teal_soft"]),
    "gray": (C["gray"], C["silver_bg"], "#f8f9fa"),
    "bronze": (C["bronze"], C["bronze_bg"], C["orange_soft"]),
    "silver": (C["silver"], C["silver_bg"], "#f8f9fa"),
    "gold": (C["gold"], C["gold_bg"], C["yellow_soft"]),
}
HAND, SANS, MONO = 1, 2, 3  # Virgil, Helvetica, Cascadia


class Diagram:
    _ids = itertools.count(1)

    def __init__(self, name: str, title: str, subtitle: str = "", bg: str = "#ffffff"):
        self.name, self.bg = name, bg
        self.els: list[dict] = []
        self.boxes: dict[str, tuple] = {}
        if title:
            self.text(40, 20, title, 40, C["ink"], HAND)
        if subtitle:
            self.text(42, 76, subtitle, 18, C["gray"], SANS)

    # ----------------------------------------------------------------- primitivas
    def _id(self, prefix="e"):
        return f"{self.name}-{prefix}{next(self._ids)}"

    def add(self, el: dict) -> dict:
        el.setdefault("id", self._id(el["type"][:2]))
        if el["type"] in ("rectangle", "ellipse", "diamond"):
            self.boxes[el["id"]] = (el["x"], el["y"], el["width"], el["height"])
        el.setdefault("roughness", 1)
        el.setdefault("strokeWidth", 2)
        self.els.append(el)
        return el

    def rect(self, x, y, w, h, stroke=C["ink"], bg="transparent", *, sw=2, dashed=False, round_=True, label=None,
             label_size=18, label_color=None, font=SANS, opacity=100, rough=1, fill="solid", id=None, align="center",
             valign="middle"):
        el = {"type": "rectangle", "x": x, "y": y, "width": w, "height": h, "strokeColor": stroke,
              "backgroundColor": bg, "fillStyle": fill, "strokeWidth": sw, "opacity": opacity, "roughness": rough,
              "strokeStyle": "dashed" if dashed else "solid", "roundness": {"type": 3} if round_ else None}
        if id:
            el["id"] = id
        if label is not None:
            el["label"] = {"text": label, "fontSize": label_size, "fontFamily": font,
                           "strokeColor": label_color or stroke, "textAlign": align, "verticalAlign": valign}
        return self.add(el)

    def ellipse(self, x, y, w, h, stroke=C["ink"], bg="transparent", *, sw=2, label=None, label_size=18,
                label_color=None, font=SANS, id=None, rough=1, dashed=False, fill="solid"):
        el = {"type": "ellipse", "x": x, "y": y, "width": w, "height": h, "strokeColor": stroke,
              "backgroundColor": bg, "fillStyle": fill, "strokeWidth": sw, "roughness": rough,
              "strokeStyle": "dashed" if dashed else "solid"}
        if id:
            el["id"] = id
        if label is not None:
            el["label"] = {"text": label, "fontSize": label_size, "fontFamily": font,
                           "strokeColor": label_color or stroke}
        return self.add(el)

    def diamond(self, x, y, w, h, stroke=C["ink"], bg="transparent", *, sw=2, label=None, label_size=16, id=None):
        el = {"type": "diamond", "x": x, "y": y, "width": w, "height": h, "strokeColor": stroke,
              "backgroundColor": bg, "fillStyle": "solid", "strokeWidth": sw}
        if id:
            el["id"] = id
        if label is not None:
            el["label"] = {"text": label, "fontSize": label_size, "fontFamily": SANS, "strokeColor": stroke}
        return self.add(el)

    def line(self, pts, stroke=C["ink"], *, sw=2, bg="transparent", curved=False, dashed=False, rough=1,
             fill="solid", opacity=100):
        x0, y0 = pts[0]
        return self.add({"type": "line", "x": x0, "y": y0, "points": [[px - x0, py - y0] for px, py in pts],
                         "strokeColor": stroke, "backgroundColor": bg, "fillStyle": fill, "strokeWidth": sw,
                         "roughness": rough, "opacity": opacity, "strokeStyle": "dashed" if dashed else "solid",
                         "roundness": {"type": 2} if curved else None})

    def poly(self, pts, stroke, bg, **kw):
        """Polígono relleno (línea cerrada)."""
        return self.line(list(pts) + [pts[0]], stroke, bg=bg, **kw)

    def text(self, x, y, s, size=18, color=C["ink"], font=SANS, align="left", id=None):
        el = {"type": "text", "x": x, "y": y, "text": s, "fontSize": size, "fontFamily": font, "strokeColor": color,
              "textAlign": align}
        if id:
            el["id"] = id
        return self.add(el)

    def arrow(self, pts=None, *, start=None, end=None, stroke=C["ink"], sw=2, label=None, label_size=15,
              dashed=False, curved=False, head="arrow", tail=None, rough=1):
        """Flecha. Con ``start``/``end`` (ids) se une a las formas; con ``pts`` sigue esos puntos."""
        el = {"type": "arrow", "strokeColor": stroke, "strokeWidth": sw, "roughness": rough,
              "strokeStyle": "dashed" if dashed else "solid", "endArrowhead": head, "startArrowhead": tail,
              "roundness": {"type": 2} if curved else None}
        if not pts and start in self.boxes and end in self.boxes:
            pts = self._connect(self.boxes[start], self.boxes[end])
        if pts:
            x0, y0 = pts[0]
            el.update(x=x0, y=y0, points=[[px - x0, py - y0] for px, py in pts])
        else:
            el.update(x=0, y=0)
        if start:
            el["start"] = {"id": start}
        if end:
            el["end"] = {"id": end}
        if label:
            el["label"] = {"text": label, "fontSize": label_size, "fontFamily": SANS, "strokeColor": stroke}
        return self.add(el)

    @staticmethod
    def _connect(a, b, gap=8):
        """Puntos de borde a borde entre dos cajas (línea entre centros recortada)."""
        ax, ay, aw, ah = a
        bx, by, bw, bh = b
        acx, acy, bcx, bcy = ax + aw / 2, ay + ah / 2, bx + bw / 2, by + bh / 2
        dx, dy = bcx - acx, bcy - acy

        def clip(cx, cy, w, h, ux, uy):
            tx = (w / 2 + gap) / abs(ux) if ux else float("inf")
            ty = (h / 2 + gap) / abs(uy) if uy else float("inf")
            t = min(tx, ty)
            return cx + ux * t, cy + uy * t

        n = math.hypot(dx, dy) or 1
        ux, uy = dx / n, dy / n
        return [clip(acx, acy, aw, ah, ux, uy), clip(bcx, bcy, bw, bh, -ux, -uy)]

    # ----------------------------------------------------------------- componentes
    def zone(self, x, y, w, h, title, theme="gray", icon=None, subtitle=None):
        stroke, _, soft = THEMES[theme]
        self.rect(x, y, w, h, stroke, soft, sw=2, dashed=True, rough=0)
        tx = x + 20
        if icon:
            getattr(self, f"i_{icon}")(x + 16, y + 12, 40, theme)
            tx = x + 66
        self.text(tx, y + 16, title, 26, stroke, HAND)
        if subtitle:
            self.text(tx, y + 50, subtitle, 15, C["gray"], SANS)

    def card(self, x, y, w, h, title, body="", theme="blue", icon=None, id=None, title_size=20, body_size=15,
             icon_size=48, mono_body=False):
        stroke, bg, _ = THEMES[theme]
        r = self.rect(x, y, w, h, stroke, bg, sw=2, id=id or self._id("card"))
        tx = x + 16
        if icon:
            getattr(self, f"i_{icon}")(x + 14, y + 14, icon_size, theme)
            tx = x + 26 + icon_size
        self.text(tx, y + 14, title, title_size, C["ink"], SANS)
        if body:
            self.text(tx, y + 18 + title_size * 1.35, body, body_size, C["gray"], MONO if mono_body else SANS)
        return r["id"]

    def chip(self, x, y, s, theme="gray", size=14, w=None, h=28, font=SANS):
        stroke, bg, _ = THEMES[theme]
        w = w or int(len(s) * size * 0.56 + 24)
        self.rect(x, y, w, h, stroke, bg, sw=1, label=s, label_size=size, label_color=stroke, rough=0, font=font)
        return w

    def badge(self, x, y, n, theme="red", r=34):
        stroke, _, _ = THEMES[theme]
        self.ellipse(x, y, r, r, stroke, stroke, sw=2, label=str(n),
                     label_size=int(r * (0.5 if len(str(n)) == 1 else 0.32)), label_color="#ffffff",
                     rough=0)

    def note(self, x, y, w, h, s, theme="yellow", size=15):
        stroke, bg, _ = THEMES[theme]
        self.rect(x, y, w, h, stroke, bg, sw=1, round_=False, rough=1, label=s, label_size=size,
                  label_color=C["ink"], align="left", valign="top")

    def legend(self, x, y, items):
        self.text(x, y, "Referencias", 18, C["gray"], HAND)
        for i, (theme, label) in enumerate(items):
            stroke, bg, _ = THEMES[theme]
            self.rect(x, y + 34 + i * 30, 22, 22, stroke, bg, sw=1, rough=0)
            self.text(x + 32, y + 35 + i * 30, label, 15, C["gray"])

    def footer(self, x, y, s="AndesCrédito · Mauricio Nahuel García · github.com/MauricioGarcia98/Andes-credito"):
        self.text(x, y, s, 14, C["muted"], SANS)

    # ----------------------------------------------------------------- íconos (caja s×s)
    def _th(self, theme):
        stroke, bg, _ = THEMES.get(theme, THEMES["gray"])
        return stroke, bg

    def i_db(self, x, y, s, theme="blue"):
        st, bg = self._th(theme)
        w, eh = s * 0.8, s * 0.24
        x0 = x + s * 0.1
        self.ellipse(x0, y + s - eh - 2, w, eh, st, bg, rough=0)
        self.rect(x0, y + eh / 2, w, s - eh - 2, bg, bg, sw=1, round_=False, rough=0)
        self.line([(x0, y + eh / 2), (x0, y + s - eh / 2 - 2)], st, rough=0)
        self.line([(x0 + w, y + eh / 2), (x0 + w, y + s - eh / 2 - 2)], st, rough=0)
        for k in (0.38, 0.62):
            yy = y + s * k
            self.line([(x0, yy), (x0 + w * 0.25, yy + eh * 0.42), (x0 + w * 0.5, yy + eh * 0.5),
                       (x0 + w * 0.75, yy + eh * 0.42), (x0 + w, yy)], st, curved=True, sw=1, rough=0)
        self.ellipse(x0, y, w, eh, st, "#ffffff", rough=0)

    def i_cloud(self, x, y, s, theme="blue"):
        st, bg = self._th(theme)
        pts = [(0.12, 0.78), (0.02, 0.62), (0.1, 0.45), (0.27, 0.41), (0.36, 0.22), (0.56, 0.16), (0.71, 0.3),
               (0.86, 0.32), (0.98, 0.5), (0.92, 0.74), (0.75, 0.8), (0.3, 0.8)]
        self.poly([(x + px * s, y + py * s) for px, py in pts], st, bg, curved=True, rough=0)

    def i_server(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        h = s * 0.27
        for i in range(3):
            yy = y + s * 0.06 + i * (h + s * 0.04)
            self.rect(x + s * 0.08, yy, s * 0.84, h, st, bg, sw=1.5, rough=0)
            self.ellipse(x + s * 0.16, yy + h * 0.32, h * 0.36, h * 0.36, st, C["green"], sw=1, rough=0)
            self.line([(x + s * 0.45, yy + h / 2), (x + s * 0.82, yy + h / 2)], st, sw=1.5, rough=0)

    def i_api(self, x, y, s, theme="cyan"):
        st, bg = self._th(theme)
        self.rect(x + s * 0.04, y + s * 0.14, s * 0.92, s * 0.72, st, bg, sw=2, rough=0)
        self.text(x + s * 0.12, y + s * 0.3, "{ }", int(s * 0.34), st, MONO)
        self.line([(x + s * 0.04, y + s * 0.3), (x + s * 0.96, y + s * 0.3)], st, sw=1, rough=0)

    def i_bolt(self, x, y, s, theme="yellow"):
        pts = [(0.58, 0.02), (0.18, 0.56), (0.46, 0.56), (0.36, 0.98), (0.84, 0.4), (0.55, 0.4), (0.7, 0.02)]
        self.poly([(x + px * s, y + py * s) for px, py in pts], C["yellow"], C["yellow_bg"], rough=0)

    def i_gear(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        cx, cy, r = x + s / 2, y + s / 2, s * 0.34
        pts = []
        for k in range(16):
            ang = k * math.pi / 8
            rr = r * (1.25 if k % 2 == 0 else 1.0)
            for d in (-0.16, 0.16):
                pts.append((cx + rr * math.cos(ang + d), cy + rr * math.sin(ang + d)))
        self.poly(pts, st, bg, rough=0)
        self.ellipse(cx - r * 0.42, cy - r * 0.42, r * 0.84, r * 0.84, st, "#ffffff", rough=0)

    def i_shield(self, x, y, s, theme="green"):
        st, bg = self._th(theme)
        pts = [(0.5, 0.03), (0.92, 0.18), (0.88, 0.58), (0.5, 0.97), (0.12, 0.58), (0.08, 0.18)]
        self.poly([(x + px * s, y + py * s) for px, py in pts], st, bg, rough=0)
        self.line([(x + s * 0.3, y + s * 0.5), (x + s * 0.45, y + s * 0.65), (x + s * 0.72, y + s * 0.36)], st,
                  sw=3, rough=0)

    def i_lock(self, x, y, s, theme="red"):
        st, bg = self._th(theme)
        self.line([(x + s * 0.28, y + s * 0.48), (x + s * 0.28, y + s * 0.28), (x + s * 0.5, y + s * 0.06),
                   (x + s * 0.72, y + s * 0.28), (x + s * 0.72, y + s * 0.48)], st, sw=3, curved=True, rough=0)
        self.rect(x + s * 0.14, y + s * 0.44, s * 0.72, s * 0.52, st, bg, rough=0)
        self.ellipse(x + s * 0.44, y + s * 0.58, s * 0.12, s * 0.12, st, st, sw=1, rough=0)
        self.line([(x + s * 0.5, y + s * 0.68), (x + s * 0.5, y + s * 0.82)], st, sw=3, rough=0)

    def i_key(self, x, y, s, theme="yellow"):
        st, bg = self._th(theme)
        self.ellipse(x + s * 0.04, y + s * 0.3, s * 0.4, s * 0.4, st, bg, rough=0)
        self.ellipse(x + s * 0.14, y + s * 0.42, s * 0.12, s * 0.12, st, "#ffffff", sw=1, rough=0)
        self.line([(x + s * 0.44, y + s * 0.5), (x + s * 0.96, y + s * 0.5)], st, sw=3, rough=0)
        self.line([(x + s * 0.8, y + s * 0.5), (x + s * 0.8, y + s * 0.66)], st, sw=3, rough=0)
        self.line([(x + s * 0.68, y + s * 0.5), (x + s * 0.68, y + s * 0.62)], st, sw=3, rough=0)

    def i_robot(self, x, y, s, theme="violet"):
        st, bg = self._th(theme)
        self.line([(x + s * 0.5, y + s * 0.2), (x + s * 0.5, y + s * 0.06)], st, rough=0)
        self.ellipse(x + s * 0.44, y, s * 0.12, s * 0.12, st, C["yellow_bg"], sw=1.5, rough=0)
        self.rect(x + s * 0.02, y + s * 0.36, s * 0.1, s * 0.26, st, bg, sw=1.5, rough=0)
        self.rect(x + s * 0.88, y + s * 0.36, s * 0.1, s * 0.26, st, bg, sw=1.5, rough=0)
        self.rect(x + s * 0.12, y + s * 0.2, s * 0.76, s * 0.62, st, bg, rough=0)
        self.ellipse(x + s * 0.27, y + s * 0.36, s * 0.14, s * 0.14, st, "#ffffff", rough=0)
        self.ellipse(x + s * 0.59, y + s * 0.36, s * 0.14, s * 0.14, st, "#ffffff", rough=0)
        self.line([(x + s * 0.32, y + s * 0.66), (x + s * 0.5, y + s * 0.71), (x + s * 0.68, y + s * 0.66)], st,
                  curved=True, rough=0)
        self.rect(x + s * 0.3, y + s * 0.84, s * 0.4, s * 0.14, st, bg, sw=1.5, rough=0)

    def i_chart(self, x, y, s, theme="green"):
        st, bg = self._th(theme)
        self.rect(x + s * 0.02, y + s * 0.04, s * 0.96, s * 0.92, st, "#ffffff", sw=1.5, rough=0)
        for i, hh in enumerate((0.3, 0.5, 0.42, 0.68)):
            self.rect(x + s * (0.14 + i * 0.2), y + s * (0.86 - hh), s * 0.13, s * hh, st, bg, sw=1, round_=False,
                      rough=0)
        self.line([(x + s * 0.12, y + s * 0.5), (x + s * 0.38, y + s * 0.34), (x + s * 0.6, y + s * 0.42),
                   (x + s * 0.88, y + s * 0.14)], C["red"], sw=2.5, rough=0)

    def i_doc(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        pts = [(0.18, 0.03), (0.62, 0.03), (0.84, 0.25), (0.84, 0.97), (0.18, 0.97)]
        self.poly([(x + px * s, y + py * s) for px, py in pts], st, "#ffffff", rough=0)
        self.line([(x + s * 0.62, y + s * 0.03), (x + s * 0.62, y + s * 0.25), (x + s * 0.84, y + s * 0.25)], st,
                  sw=1.5, rough=0)
        for k in range(4):
            yy = y + s * (0.4 + k * 0.13)
            self.line([(x + s * 0.3, yy), (x + s * (0.72 - (0.15 if k == 3 else 0)), yy)], bg if bg != "#ffffff"
                      else st, sw=3, rough=0)

    def i_pdf(self, x, y, s, theme="red"):
        self.i_doc(x, y, s, theme)

    def i_person(self, x, y, s, theme="blue"):
        st, bg = self._th(theme)
        self.ellipse(x + s * 0.32, y + s * 0.04, s * 0.36, s * 0.36, st, bg, rough=0)
        self.poly([(x + s * 0.1, y + s * 0.96), (x + s * 0.14, y + s * 0.62), (x + s * 0.5, y + s * 0.46),
                   (x + s * 0.86, y + s * 0.62), (x + s * 0.9, y + s * 0.96)], st, bg, curved=True, rough=0)

    def i_people(self, x, y, s, theme="blue"):
        self.i_person(x + s * 0.3, y, s * 0.7, theme)
        self.i_person(x, y + s * 0.22, s * 0.72, theme)

    def i_headset(self, x, y, s, theme="pink"):
        st, _ = self._th(theme)
        self.i_person(x + s * 0.08, y + s * 0.1, s * 0.84, theme)
        self.line([(x + s * 0.28, y + s * 0.3), (x + s * 0.3, y + s * 0.08), (x + s * 0.5, y + s * 0.02),
                   (x + s * 0.7, y + s * 0.08), (x + s * 0.72, y + s * 0.3)], st, sw=3, curved=True, rough=0)
        self.line([(x + s * 0.72, y + s * 0.3), (x + s * 0.66, y + s * 0.44), (x + s * 0.54, y + s * 0.46)], st,
                  sw=2, curved=True, rough=0)

    def i_phone(self, x, y, s, theme="teal"):
        st, bg = self._th(theme)
        self.rect(x + s * 0.24, y + s * 0.02, s * 0.52, s * 0.96, st, bg, rough=0)
        self.rect(x + s * 0.3, y + s * 0.12, s * 0.4, s * 0.68, st, "#ffffff", sw=1, round_=False, rough=0)
        self.ellipse(x + s * 0.46, y + s * 0.84, s * 0.08, s * 0.08, st, st, sw=1, rough=0)
        self.text(x + s * 0.36, y + s * 0.3, "$", int(s * 0.3), st, SANS)

    def i_bank(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        self.poly([(x + s * 0.05, y + s * 0.34), (x + s * 0.5, y + s * 0.04), (x + s * 0.95, y + s * 0.34)], st, bg,
                  rough=0)
        for i in range(4):
            xx = x + s * (0.17 + i * 0.22)
            self.rect(xx, y + s * 0.4, s * 0.1, s * 0.42, st, bg, sw=1.5, round_=False, rough=0)
        self.rect(x + s * 0.05, y + s * 0.84, s * 0.9, s * 0.12, st, bg, round_=False, rough=0)

    def i_card(self, x, y, s, theme="orange"):
        st, bg = self._th(theme)
        self.rect(x + s * 0.02, y + s * 0.18, s * 0.96, s * 0.64, st, bg, rough=0)
        self.rect(x + s * 0.02, y + s * 0.3, s * 0.96, s * 0.12, st, st, sw=1, round_=False, rough=0)
        self.rect(x + s * 0.12, y + s * 0.52, s * 0.18, s * 0.14, st, C["yellow_bg"], sw=1, rough=0)

    def i_folder(self, x, y, s, theme="yellow"):
        st, bg = self._th(theme)
        pts = [(0.04, 0.2), (0.38, 0.2), (0.46, 0.3), (0.96, 0.3), (0.96, 0.86), (0.04, 0.86)]
        self.poly([(x + px * s, y + py * s) for px, py in pts], st, bg, rough=0)

    def i_clock(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        self.ellipse(x + s * 0.06, y + s * 0.06, s * 0.88, s * 0.88, st, bg, rough=0)
        self.line([(x + s * 0.5, y + s * 0.5), (x + s * 0.5, y + s * 0.2)], st, sw=3, rough=0)
        self.line([(x + s * 0.5, y + s * 0.5), (x + s * 0.72, y + s * 0.6)], st, sw=3, rough=0)

    def i_terminal(self, x, y, s, theme="gray"):
        self.rect(x + s * 0.02, y + s * 0.1, s * 0.96, s * 0.8, C["dark"], C["dark"], rough=0)
        for i, c in enumerate((C["red"], C["yellow"], C["green"])):
            self.ellipse(x + s * (0.1 + i * 0.1), y + s * 0.16, s * 0.07, s * 0.07, c, c, sw=1, rough=0)
        self.text(x + s * 0.12, y + s * 0.34, ">_", int(s * 0.36), "#69db7c", MONO)

    def i_stream(self, x, y, s, theme="blue"):
        st, bg = self._th(theme)
        for i in range(4):
            self.rect(x + s * (0.02 + i * 0.2), y + s * 0.3, s * 0.16, s * 0.4, st, bg, sw=1.5, rough=0)
        self.arrow([(x + s * 0.0, y + s * 0.86), (x + s * 0.98, y + s * 0.86)], stroke=st, sw=2, rough=0)

    def i_sparkle(self, x, y, s, theme="violet"):
        st, bg = self._th(theme)

        def star(cx, cy, r):
            pts = []
            for k in range(8):
                rr = r if k % 2 == 0 else r * 0.28
                a = k * math.pi / 4 - math.pi / 2
                pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
            self.poly(pts, st, bg, rough=0, sw=1.5)

        star(x + s * 0.42, y + s * 0.56, s * 0.42)
        star(x + s * 0.82, y + s * 0.2, s * 0.17)

    def i_table(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        self.rect(x + s * 0.04, y + s * 0.1, s * 0.92, s * 0.8, st, "#ffffff", rough=0)
        self.rect(x + s * 0.04, y + s * 0.1, s * 0.92, s * 0.2, st, bg, round_=False, rough=0)
        for k in (0.5, 0.7):
            self.line([(x + s * 0.04, y + s * k), (x + s * 0.96, y + s * k)], st, sw=1, rough=0)
        for k in (0.35, 0.65):
            self.line([(x + s * k, y + s * 0.1), (x + s * k, y + s * 0.9)], st, sw=1, rough=0)

    def i_layers(self, x, y, s, theme="gray"):
        for i, th in enumerate(("gold", "silver", "bronze")):
            st, bg = self._th(th)
            yy = y + s * (0.08 + i * 0.26)
            self.poly([(x + s * 0.5, yy), (x + s * 0.96, yy + s * 0.18), (x + s * 0.5, yy + s * 0.36),
                       (x + s * 0.04, yy + s * 0.18)], st, bg, rough=0)

    def i_ticket(self, x, y, s, theme="orange"):
        st, bg = self._th(theme)
        pts = [(0.04, 0.2), (0.96, 0.2), (0.96, 0.4), (0.9, 0.5), (0.96, 0.6), (0.96, 0.8), (0.04, 0.8), (0.04, 0.6),
               (0.1, 0.5), (0.04, 0.4)]
        self.poly([(x + px * s, y + py * s) for px, py in pts], st, bg, rough=0)
        self.line([(x + s * 0.68, y + s * 0.22), (x + s * 0.68, y + s * 0.78)], st, sw=1.5, dashed=True, rough=0)

    def i_search(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        self.ellipse(x + s * 0.06, y + s * 0.06, s * 0.6, s * 0.6, st, bg, sw=3, rough=0)
        self.line([(x + s * 0.58, y + s * 0.58), (x + s * 0.94, y + s * 0.94)], st, sw=5, rough=0)

    def i_warning(self, x, y, s, theme="red"):
        st, bg = self._th(theme)
        self.poly([(x + s * 0.5, y + s * 0.05), (x + s * 0.97, y + s * 0.92), (x + s * 0.03, y + s * 0.92)], st, bg,
                  rough=0)
        self.text(x + s * 0.43, y + s * 0.3, "!", int(s * 0.5), st, SANS)

    def i_check(self, x, y, s, theme="green"):
        st, bg = self._th(theme)
        self.ellipse(x + s * 0.04, y + s * 0.04, s * 0.92, s * 0.92, st, bg, rough=0)
        self.line([(x + s * 0.28, y + s * 0.52), (x + s * 0.44, y + s * 0.68), (x + s * 0.74, y + s * 0.34)], st,
                  sw=4, rough=0)

    def i_coin(self, x, y, s, theme="yellow"):
        self.ellipse(x + s * 0.06, y + s * 0.06, s * 0.88, s * 0.88, C["yellow"], C["yellow_bg"], sw=3, rough=0)
        self.text(x + s * 0.34, y + s * 0.18, "$", int(s * 0.56), C["yellow"], SANS)

    def i_calendar(self, x, y, s, theme="blue"):
        st, bg = self._th(theme)
        self.rect(x + s * 0.06, y + s * 0.12, s * 0.88, s * 0.82, st, "#ffffff", rough=0)
        self.rect(x + s * 0.06, y + s * 0.12, s * 0.88, s * 0.22, st, bg, round_=False, rough=0)
        for r in range(2):
            for c in range(3):
                self.rect(x + s * (0.18 + c * 0.25), y + s * (0.44 + r * 0.24), s * 0.14, s * 0.14, st, bg, sw=1,
                          rough=0)

    def i_git(self, x, y, s, theme="orange"):
        st, bg = self._th(theme)
        self.line([(x + s * 0.3, y + s * 0.15), (x + s * 0.3, y + s * 0.85)], st, sw=3, rough=0)
        self.line([(x + s * 0.3, y + s * 0.62), (x + s * 0.7, y + s * 0.42), (x + s * 0.7, y + s * 0.3)], st, sw=3,
                  curved=True, rough=0)
        for cx, cy in ((0.3, 0.15), (0.3, 0.85), (0.7, 0.28)):
            self.ellipse(x + s * (cx - 0.1), y + s * (cy - 0.1), s * 0.2, s * 0.2, st, bg, rough=0)

    def i_mail(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        self.rect(x + s * 0.04, y + s * 0.2, s * 0.92, s * 0.6, st, bg, rough=0)
        self.line([(x + s * 0.06, y + s * 0.24), (x + s * 0.5, y + s * 0.56), (x + s * 0.94, y + s * 0.24)], st,
                  rough=0)

    def i_webhook(self, x, y, s, theme="orange"):
        st, bg = self._th(theme)
        for cx, cy in ((0.5, 0.2), (0.18, 0.78), (0.82, 0.78)):
            self.ellipse(x + s * (cx - 0.13), y + s * (cy - 0.13), s * 0.26, s * 0.26, st, bg, sw=2.5, rough=0)
        self.line([(x + s * 0.44, y + s * 0.32), (x + s * 0.24, y + s * 0.66)], st, sw=2.5, rough=0)
        self.line([(x + s * 0.31, y + s * 0.78), (x + s * 0.69, y + s * 0.78)], st, sw=2.5, rough=0)
        self.line([(x + s * 0.56, y + s * 0.32), (x + s * 0.76, y + s * 0.66)], st, sw=2.5, rough=0)

    def i_databricks(self, x, y, s, theme="red"):
        """Ícono genérico de lakehouse (capas apiladas rojas), no el logo oficial."""
        for i in range(3):
            yy = y + s * (0.12 + i * 0.24)
            self.poly([(x + s * 0.5, yy), (x + s * 0.95, yy + s * 0.2), (x + s * 0.5, yy + s * 0.4),
                       (x + s * 0.05, yy + s * 0.2)], C["red"], ["#ffc9c9", "#ffa8a8", "#ff8787"][i], rough=0)

    def i_eye(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        self.poly([(x + s * 0.02, y + s * 0.5), (x + s * 0.5, y + s * 0.2), (x + s * 0.98, y + s * 0.5),
                   (x + s * 0.5, y + s * 0.8)], st, bg, curved=True, rough=0)
        self.ellipse(x + s * 0.36, y + s * 0.36, s * 0.28, s * 0.28, st, st, rough=0)

    def i_mask(self, x, y, s, theme="gray"):
        st, bg = self._th(theme)
        self.rect(x + s * 0.04, y + s * 0.3, s * 0.92, s * 0.4, st, bg, rough=0)
        self.text(x + s * 0.12, y + s * 0.34, "***", int(s * 0.36), st, MONO)

    # ----------------------------------------------------------------- salida
    def save(self, out_dir: Path) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        p = out_dir / f"{self.name}.skeleton.json"
        p.write_text(json.dumps({"name": self.name, "background": self.bg, "elements": self.els}, ensure_ascii=False),
                     encoding="utf-8")
        return p
