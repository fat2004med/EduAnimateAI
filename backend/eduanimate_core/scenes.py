"""Template-based educational scene builder.

A *scene* is a JSON description of vector shapes with animation instructions,
laid out on a logical canvas (1280x720 landscape or 720x1280 vertical). The same
scene is rendered to frames by `rasterizer.py` and to an animated SVG preview by
`svg_export.py`.

Shape types: text, rect, circle, line (optionally arrow), polyline, bubble, character.
Animation types: none, fade, write, draw, grow, slide, pop.
"""
from __future__ import annotations

import math

from .fonts import fit_text, text_width, wrap_text
from .utils import ref_label, truncate

THEMES = {
    "whiteboard": {"bg": "#FAFAF7", "ink": "#1F2937", "muted": "#6B7280", "accent": "#2563EB", "accent2": "#F59E0B",
                   "good": "#059669", "bad": "#DC2626", "panel": "#EEF2FF", "panel2": "#FEF3C7", "skin": "#F2C9A0",
                   "shirt": "#2563EB", "board": "#1E3A2F", "board_ink": "#F9FAFB"},
    "chalkboard": {"bg": "#1E3A2F", "ink": "#F3F4F6", "muted": "#A7C4B5", "accent": "#FDE68A", "accent2": "#93C5FD",
                   "good": "#86EFAC", "bad": "#FCA5A5", "panel": "#25483A", "panel2": "#2F5546", "skin": "#F2C9A0",
                   "shirt": "#F59E0B", "board": "#14532D", "board_ink": "#F9FAFB"},
    "modern": {"bg": "#0F172A", "ink": "#E2E8F0", "muted": "#94A3B8", "accent": "#38BDF8", "accent2": "#F472B6",
               "good": "#34D399", "bad": "#F87171", "panel": "#1E293B", "panel2": "#312E81", "skin": "#F2C9A0",
               "shirt": "#6366F1", "board": "#1E293B", "board_ink": "#F8FAFC"},
}


def canvas_size(aspect: str) -> tuple[int, int]:
    return (720, 1280) if aspect == "9:16" else (1280, 720)


def A(kind: str = "fade", start: float = 0.0, duration: float = 0.6) -> dict:
    return {"type": kind, "start": round(max(0.0, start), 3), "duration": round(max(0.05, duration), 3)}


class Layout:
    def __init__(self, W: int, H: int, theme: dict, duration: float):
        self.W, self.H, self.T, self.d = W, H, theme, duration
        self.shapes: list[dict] = []
        self.m = 70 if W > H else 50  # margin

    def add(self, shape: dict) -> dict:
        shape.setdefault("id", f"sh{len(self.shapes)}")
        self.shapes.append(shape)
        return shape

    def text(self, x, y, text, size, color=None, bold=False, max_width=None, anim=None, anchor="la",
             max_lines=None, line_gap=1.25) -> float:
        """Adds a text block; returns its height."""
        mw = max_width or (self.W - x - self.m)
        lines = wrap_text(text, size, mw, bold, max_lines=max_lines)
        self.add({"type": "text", "x": x, "y": y, "lines": lines, "size": size, "bold": bold,
                  "color": color or self.T["ink"], "anchor": anchor, "line_gap": line_gap,
                  "anim": anim or A("fade", 0, 0.5)})
        return len(lines) * size * line_gap

    def heading(self, title: str, start: float = 0.0) -> float:
        size, lines = fit_text(title, self.W - 2 * self.m, 2, 46 if self.W > self.H else 40, 26, bold=True)
        y = 48
        self.add({"type": "text", "x": self.m, "y": y, "lines": lines, "size": size, "bold": True,
                  "color": self.T["accent"], "anchor": "la", "line_gap": 1.15, "anim": A("write", start, 0.9)})
        h = len(lines) * size * 1.15
        width = min(self.W - 2 * self.m, max(text_width(l, size, True) for l in lines) + 10)
        self.add({"type": "line", "x1": self.m, "y1": y + h + 10, "x2": self.m + width, "y2": y + h + 10,
                  "color": self.T["accent2"], "width": 5, "anim": A("draw", start + 0.6, 0.6)})
        return y + h + 34

    def footer(self, ref: str, chapter: str):
        if ref:
            self.add({"type": "text", "x": self.m, "y": self.H - 34, "lines": [truncate("Source: " + ref, 70)], "size": 15,
                      "bold": False, "color": self.T["muted"], "anchor": "la", "line_gap": 1.2, "anim": A("none")})
        if chapter and self.W > self.H:
            self.add({"type": "text", "x": self.W - self.m, "y": self.H - 34, "lines": [truncate(chapter, 50)], "size": 15,
                      "bold": False, "color": self.T["muted"], "anchor": "ra", "line_gap": 1.2, "anim": A("none")})

    def reveal_times(self, n: int, start: float, frac: float = 0.65, min_gap: float = 0.6) -> list[float]:
        if n <= 0:
            return []
        span = max(min_gap * n, (self.d - start) * frac)
        gap = span / n
        return [start + i * gap for i in range(n)]


# ------------------------------------------------------------------ templates
def _tpl_title(L: Layout, sec: dict, chapter_title: str):
    W, H, T = L.W, L.H, L.T
    title = sec.get("title") or chapter_title
    L.add({"type": "rect", "x": 0, "y": H * 0.62, "w": W, "h": H * 0.38, "fill": T["panel"], "anim": A("none")})
    size, lines = fit_text(title, W - 2 * L.m, 3, 64, 30, bold=True)
    y = H * 0.30
    L.add({"type": "text", "x": W / 2, "y": y, "lines": lines, "size": size, "bold": True, "color": T["accent"],
           "anchor": "ma", "line_gap": 1.15, "anim": A("write", 0.2, 1.4)})
    yy = y + len(lines) * size * 1.15 + 18
    L.add({"type": "line", "x1": W * 0.3, "y1": yy, "x2": W * 0.7, "y2": yy, "color": T["accent2"], "width": 6, "anim": A("draw", 1.2, 0.8)})
    sub = (sec.get("on_screen_text") or [""])[1:2]
    if sub:
        L.text(W / 2, yy + 30, sub[0], 28, T["muted"], max_width=W - 2 * L.m, anim=A("fade", 1.8, 0.8), anchor="ma", max_lines=2)


def _tpl_bullets(L: Layout, sec: dict, chapter_title: str):
    p = sec.get("animation_instructions", {}).get("params", {})
    items = [t for t in sec.get("on_screen_text", []) if t][:6] or [truncate(sec["narration"], 120)]
    y = L.heading(p.get("heading") or sec.get("title") or chapter_title)
    chips = p.get("style") == "chips"
    times = L.reveal_times(len(items), 1.2)
    T = L.T
    if chips:
        x = L.m
        size = 30
        for it, t0 in zip(items, times):
            w = text_width(it, size, True) + 44
            if x + w > L.W - L.m:
                x, y = L.m, y + 78
            L.add({"type": "rect", "x": x, "y": y, "w": w, "h": 58, "radius": 29, "fill": T["panel"], "stroke": T["accent"],
                   "width": 3, "anim": A("pop", t0, 0.45)})
            L.add({"type": "text", "x": x + 22, "y": y + 12, "lines": [it], "size": size, "bold": True, "color": T["ink"],
                   "anchor": "la", "line_gap": 1.2, "anim": A("fade", t0 + 0.2, 0.4)})
            x += w + 22
        return
    avail = L.H - y - 70
    size = 32 if len(items) <= 4 else 28
    while size > 20:
        total = sum(len(wrap_text(it, size, L.W - 2 * L.m - 50)) * size * 1.25 + size * 0.7 for it in items)
        if total <= avail:
            break
        size -= 2
    for it, t0 in zip(items, times):
        L.add({"type": "circle", "cx": L.m + 12, "cy": y + size * 0.62, "r": 8, "fill": T["accent2"], "anim": A("pop", t0, 0.35)})
        h = L.text(L.m + 40, y, it, size, T["ink"], max_width=L.W - 2 * L.m - 50, anim=A("write", t0 + 0.1, 0.9), max_lines=3)
        y += h + size * 0.7


def _tpl_definition(L: Layout, sec: dict, chapter_title: str):
    p = sec.get("animation_instructions", {}).get("params", {})
    T = L.T
    term = p.get("term") or sec.get("title") or "Definition"
    definition = p.get("definition") or (sec.get("on_screen_text") or ["", sec["narration"]])[-1]
    y = L.heading("Definition")
    box_w = L.W - 2 * L.m
    tsize, tlines = fit_text(term, box_w - 60, 2, 54, 30, bold=True)
    dsize, dlines = fit_text(definition, box_w - 60, 6, 34, 22)
    box_h = len(tlines) * tsize * 1.2 + len(dlines) * dsize * 1.3 + 90
    L.add({"type": "rect", "x": L.m, "y": y, "w": box_w, "h": box_h, "radius": 18, "fill": T["panel"], "stroke": T["accent"],
           "width": 4, "anim": A("draw", 0.8, 1.0)})
    L.add({"type": "rect", "x": L.m, "y": y, "w": 14, "h": box_h, "fill": T["accent2"], "anim": A("grow", 1.6, 0.5), "grow": "down"})
    L.add({"type": "text", "x": L.m + 40, "y": y + 26, "lines": tlines, "size": tsize, "bold": True, "color": T["accent"],
           "anchor": "la", "line_gap": 1.2, "anim": A("write", 1.4, 0.9)})
    dy = y + 26 + len(tlines) * tsize * 1.2 + 24
    L.add({"type": "text", "x": L.m + 40, "y": dy, "lines": dlines, "size": dsize, "bold": False, "color": T["ink"],
           "anchor": "la", "line_gap": 1.3, "anim": A("write", 2.3, max(1.5, L.d * 0.45))})


def _tpl_formula(L: Layout, sec: dict, chapter_title: str):
    p = sec.get("animation_instructions", {}).get("params", {})
    T = L.T
    expr = p.get("expression") or (sec.get("formula_data") or {}).get("expression") or (sec.get("on_screen_text") or ["?"])[0]
    symbols = p.get("symbols") or (sec.get("formula_data") or {}).get("symbols") or []
    y = L.heading(sec.get("title", "Formula").replace("Formula: ", "") and "Formula")
    size, lines = fit_text(expr, L.W - 2 * L.m - 80, 2, 76, 36, bold=True)
    box_h = len(lines) * size * 1.2 + 50
    L.add({"type": "rect", "x": L.m, "y": y, "w": L.W - 2 * L.m, "h": box_h, "radius": 20, "fill": T["panel2"],
           "stroke": T["accent2"], "width": 4, "anim": A("draw", 0.6, 0.9)})
    L.add({"type": "text", "x": L.W / 2, "y": y + 25, "lines": lines, "size": size, "bold": True, "color": T["ink"],
           "anchor": "ma", "line_gap": 1.2, "anim": A("write", 1.2, 1.4)})
    y += box_h + 30
    if symbols:
        L.add({"type": "text", "x": L.m, "y": y, "lines": ["where:"], "size": 28, "bold": True, "color": T["muted"],
               "anchor": "la", "line_gap": 1.2, "anim": A("fade", 2.6, 0.4)})
        y += 46
        avail = L.H - y - 60
        rows = min(len(symbols), 6)
        row_h = min(64, avail / max(1, rows))
        ssize = int(min(32, row_h * 0.55))
        times = L.reveal_times(rows, 3.0, 0.7)
        for s, t0 in zip(symbols[:rows], times):
            meaning = s.get("meaning") or "(meaning not stated in source)"
            L.add({"type": "circle", "cx": L.m + 34, "cy": y + ssize * 0.6, "r": ssize * 0.85, "fill": T["accent"], "anim": A("pop", t0, 0.4)})
            L.add({"type": "text", "x": L.m + 34, "y": y + ssize * 0.6 - ssize * 0.62, "lines": [s["symbol"]], "size": ssize,
                   "bold": True, "color": "#FFFFFF", "anchor": "ma", "line_gap": 1.2, "anim": A("fade", t0 + 0.15, 0.3)})
            L.add({"type": "line", "x1": L.m + 80, "y1": y + ssize * 0.6, "x2": L.m + 150, "y2": y + ssize * 0.6, "color": T["muted"],
                   "width": 3, "arrow": True, "anim": A("draw", t0 + 0.25, 0.4)})
            L.add({"type": "text", "x": L.m + 170, "y": y, "lines": wrap_text(meaning, ssize, L.W - L.m - 250, max_lines=1),
                   "size": ssize, "bold": False, "color": T["ink"] if s.get("meaning") else T["bad"], "anchor": "la",
                   "line_gap": 1.2, "anim": A("write", t0 + 0.5, 0.8)})
            y += row_h


def _tpl_worked_example(L: Layout, sec: dict, chapter_title: str):
    p = sec.get("animation_instructions", {}).get("params", {})
    T = L.T
    steps = p.get("steps") or sec.get("on_screen_text") or [sec["narration"]]
    y = L.heading(sec.get("title") or "Worked example")
    times = L.reveal_times(len(steps), 1.0, 0.75, min_gap=1.0)
    labels = ["Formula", "Given", "Substitute", "Answer"] + [f"Step {i}" for i in range(5, 12)]
    row_h = min(110, (L.H - y - 60) / max(1, len(steps)))
    size = int(min(40, row_h * 0.42))
    for i, (st, t0) in enumerate(zip(steps, times)):
        last = i == len(steps) - 1
        L.add({"type": "text", "x": L.m, "y": y + 6, "lines": [labels[i] if i < len(labels) else f"Step {i + 1}"], "size": 22,
               "bold": True, "color": T["muted"], "anchor": "la", "line_gap": 1.2, "anim": A("fade", t0, 0.3)})
        if last:
            w = min(L.W - L.m - 230, text_width(st, size, True) + 50)
            L.add({"type": "rect", "x": L.m + 200, "y": y - 8, "w": w, "h": size * 1.4 + 16, "radius": 12,
                   "fill": T["panel2"], "stroke": T["good"], "width": 4, "anim": A("pop", t0, 0.5)})
        L.add({"type": "text", "x": L.m + 225, "y": y, "lines": wrap_text(st, size, L.W - L.m - 270, last, max_lines=2),
               "size": size, "bold": last, "color": T["good"] if last else T["ink"], "anchor": "la", "line_gap": 1.2,
               "anim": A("write", t0 + 0.2, 1.0)})
        if not last:
            L.add({"type": "line", "x1": L.m + 120, "y1": y + row_h * 0.55, "x2": L.m + 120, "y2": y + row_h - 6,
                   "color": T["accent"], "width": 3, "arrow": True, "anim": A("draw", t0 + 0.8, 0.3)})
        y += row_h


def _tpl_flowchart(L: Layout, sec: dict, chapter_title: str):
    p = sec.get("animation_instructions", {}).get("params", {})
    T = L.T
    steps = [truncate(s, 60) for s in (p.get("steps") or sec.get("on_screen_text") or [])][:6] or ["Start", "Process", "End"]
    y0 = L.heading(p.get("heading") or sec.get("title") or "Process")
    n = len(steps)
    vertical = p.get("vertical") or L.W < L.H or n > 4 or max(len(s) for s in steps) > 28
    times = L.reveal_times(n, 1.0, 0.7, min_gap=0.9)
    if vertical:
        avail = L.H - y0 - 60
        bh = min(84, avail / n - 22)
        bw = min(L.W - 2 * L.m, 900)
        x = (L.W - bw) / 2
        size = int(min(30, bh * 0.36))
        for i, (s, t0) in enumerate(zip(steps, times)):
            y = y0 + i * (bh + 22)
            L.add({"type": "rect", "x": x, "y": y, "w": bw, "h": bh, "radius": 14, "fill": T["panel"],
                   "stroke": T["accent"], "width": 3, "anim": A("draw", t0, 0.5)})
            L.add({"type": "circle", "cx": x + 36, "cy": y + bh / 2, "r": min(22, bh * 0.3), "fill": T["accent2"], "anim": A("pop", t0 + 0.2, 0.3)})
            L.add({"type": "text", "x": x + 36, "y": y + bh / 2 - size * 0.62, "lines": [str(i + 1)], "size": size, "bold": True,
                   "color": "#FFFFFF", "anchor": "ma", "line_gap": 1.2, "anim": A("fade", t0 + 0.3, 0.2)})
            L.add({"type": "text", "x": x + 76, "y": y + bh / 2 - size * 0.65, "lines": wrap_text(s, size, bw - 100, max_lines=1),
                   "size": size, "bold": False, "color": T["ink"], "anchor": "la", "line_gap": 1.2, "anim": A("write", t0 + 0.3, 0.7)})
            if i < n - 1:
                L.add({"type": "line", "x1": L.W / 2, "y1": y + bh + 2, "x2": L.W / 2, "y2": y + bh + 20, "color": T["muted"],
                       "width": 3, "arrow": True, "anim": A("draw", t0 + 0.7, 0.25)})
    else:
        gap = 50
        bw = (L.W - 2 * L.m - gap * (n - 1)) / n
        bh = 200
        y = y0 + (L.H - y0 - 60 - bh) / 2
        for i, (s, t0) in enumerate(zip(steps, times)):
            x = L.m + i * (bw + gap)
            L.add({"type": "rect", "x": x, "y": y, "w": bw, "h": bh, "radius": 16, "fill": T["panel"], "stroke": T["accent"],
                   "width": 3, "anim": A("draw", t0, 0.5)})
            size, lines = fit_text(s, bw - 30, 4, 28, 18)
            L.add({"type": "text", "x": x + bw / 2, "y": y + bh / 2 - len(lines) * size * 0.62, "lines": lines, "size": size,
                   "bold": False, "color": T["ink"], "anchor": "ma", "line_gap": 1.2, "anim": A("write", t0 + 0.3, 0.7)})
            if i < n - 1:
                L.add({"type": "line", "x1": x + bw + 6, "y1": y + bh / 2, "x2": x + bw + gap - 6, "y2": y + bh / 2,
                       "color": T["muted"], "width": 4, "arrow": True, "anim": A("draw", t0 + 0.7, 0.3)})


def _tpl_bar_chart(L: Layout, sec: dict, chapter_title: str):
    p = sec.get("animation_instructions", {}).get("params", {})
    T = L.T
    series = p.get("series") or {}
    items = series.get("items") or []
    y0 = L.heading(series.get("title") or sec.get("title") or "Chart")
    if not items:
        return _tpl_bullets(L, sec, chapter_title)
    ox, oy = L.m + 60, L.H - 110
    top = y0 + 30
    cw = L.W - ox - L.m
    L.add({"type": "line", "x1": ox, "y1": oy, "x2": ox, "y2": top, "color": T["ink"], "width": 3, "anim": A("draw", 0.6, 0.5)})
    L.add({"type": "line", "x1": ox, "y1": oy, "x2": ox + cw, "y2": oy, "color": T["ink"], "width": 3, "anim": A("draw", 0.6, 0.5)})
    vmax = max(i["value"] for i in items) or 1
    n = len(items)
    slot = cw / n
    bw = slot * 0.6
    times = L.reveal_times(n, 1.2, 0.6)
    colors = [T["accent"], T["accent2"], T["good"], T["bad"]]
    for k, (it, t0) in enumerate(zip(items, times)):
        h = (oy - top - 40) * it["value"] / vmax
        x = ox + k * slot + (slot - bw) / 2
        L.add({"type": "rect", "x": x, "y": oy - h, "w": bw, "h": h, "fill": colors[k % 4], "grow": "up", "anim": A("grow", t0, 0.8)})
        L.add({"type": "text", "x": x + bw / 2, "y": oy - h - 34, "lines": [f"{it['value']:g}"], "size": 24, "bold": True,
               "color": T["ink"], "anchor": "ma", "line_gap": 1.2, "anim": A("fade", t0 + 0.7, 0.3)})
        L.add({"type": "text", "x": x + bw / 2, "y": oy + 10, "lines": wrap_text(it["label"], 20, slot - 8, max_lines=2), "size": 20,
               "bold": False, "color": T["muted"], "anchor": "ma", "line_gap": 1.15, "anim": A("fade", t0, 0.3)})


def _character(L: Layout, x: float, y: float, scale: float, start: float):
    L.add({"type": "character", "x": x, "y": y, "scale": scale, "skin": L.T["skin"], "shirt": L.T["shirt"],
           "ink": "#1F2937", "talk": [start + 0.6, max(start + 1.0, L.d - 0.6)], "anim": A("slide", start, 0.6)})


def _tpl_classroom(L: Layout, sec: dict, chapter_title: str):
    p = sec.get("animation_instructions", {}).get("params", {})
    T = L.T
    W, H = L.W, L.H
    landscape = W > H
    # floor + board
    L.add({"type": "rect", "x": 0, "y": H * 0.82, "w": W, "h": H * 0.18, "fill": T["panel"], "anim": A("none")})
    if landscape:
        bx, by, bw, bh = W * 0.38, 60, W * 0.56, H * 0.62
        cx, cy, sc = W * 0.17, H * 0.82, 1.0
    else:
        bx, by, bw, bh = 40, 60, W - 80, H * 0.42
        cx, cy, sc = W * 0.3, H * 0.86, 1.1
    L.add({"type": "rect", "x": bx - 10, "y": by - 10, "w": bw + 20, "h": bh + 20, "radius": 10, "fill": "#8B5E34", "anim": A("none")})
    L.add({"type": "rect", "x": bx, "y": by, "w": bw, "h": bh, "radius": 6, "fill": T["board"], "anim": A("none")})
    board_title = p.get("board") or sec.get("title") or chapter_title
    size, lines = fit_text(board_title, bw - 60, 2, 40, 24, bold=True)
    L.add({"type": "text", "x": bx + bw / 2, "y": by + 30, "lines": lines, "size": size, "bold": True, "color": "#FDE68A",
           "anchor": "ma", "line_gap": 1.15, "anim": A("write", 0.6, 1.0)})
    yy = by + 40 + len(lines) * size * 1.15
    items = p.get("items") or [t for t in sec.get("on_screen_text", [])[1:] if t][:4] or \
        [t for t in sec.get("on_screen_text", []) if t][:1]
    if items and items[0] == board_title:
        items = items[1:]
    times = L.reveal_times(len(items), 1.6, 0.6)
    isz = 24 if len(items) > 2 else 28
    for it, t0 in zip(items[:4], times):
        lns = wrap_text("• " + it, isz, bw - 60, max_lines=2)
        if yy + len(lns) * isz * 1.25 > by + bh - 10:
            break
        L.add({"type": "text", "x": bx + 30, "y": yy, "lines": lns, "size": isz, "bold": False, "color": T["board_ink"],
               "anchor": "la", "line_gap": 1.25, "anim": A("write", t0, 0.9)})
        yy += len(lns) * isz * 1.25 + 10
    _character(L, cx, cy, sc, 0.0)
    speech = p.get("speech")
    if speech:
        sx = max(16, cx - 50 * sc)
        sw = (bx - sx - 24) if landscape else (W - sx - 30)
        ssz, slines = fit_text(speech, sw - 40, 3, 26, 16, bold=True)
        sh = len(slines) * ssz * 1.25 + 34
        head_top = cy - 300 * sc
        sy = max(16 if landscape else by + bh + 20, head_top - sh - 30)
        L.add({"type": "bubble", "x": sx, "y": sy, "w": sw, "h": sh, "tail_x": cx + 10 * sc, "tail_y": cy - 296 * sc,
               "fill": "#FFFFFF", "stroke": T["ink"] if T["bg"] != "#FAFAF7" else "#1F2937", "lines": slines, "size": ssz,
               "color": "#1F2937", "anim": A("pop", 0.5, 0.4)})


def _tpl_neural_network(L: Layout, sec: dict, chapter_title: str):
    T = L.T
    p = sec.get("animation_instructions", {}).get("params", {})
    y0 = L.heading(p.get("heading") or sec.get("title") or "Neural network")
    layers = p.get("layers") or [3, 4, 4, 2]
    names = ["Input"] + ["Hidden"] * (len(layers) - 2) + ["Output"]
    top, bottom = y0 + 20, L.H - 90
    xs = [L.m + 120 + i * (L.W - 2 * L.m - 240) / (len(layers) - 1) for i in range(len(layers))]
    pos = []
    for li, n in enumerate(layers):
        ys = [top + (bottom - top) * (j + 0.5) / n for j in range(n)]
        pos.append([(xs[li], y) for y in ys])
    t = 0.8
    for li in range(len(layers) - 1):
        for a in pos[li]:
            for b in pos[li + 1]:
                L.add({"type": "line", "x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1], "color": T["muted"], "width": 2,
                       "anim": A("draw", t + li * 1.0 + 0.5, 0.6)})
    for li, layer in enumerate(pos):
        col = T["accent"] if li == 0 else (T["good"] if li == len(pos) - 1 else T["accent2"])
        for (x, y) in layer:
            L.add({"type": "circle", "cx": x, "cy": y, "r": 26, "fill": col, "stroke": T["ink"], "width": 2,
                   "anim": A("pop", t + li * 1.0, 0.4)})
        L.add({"type": "text", "x": xs[li], "y": bottom + 20, "lines": [names[li]], "size": 22, "bold": True, "color": T["ink"],
               "anchor": "ma", "line_gap": 1.2, "anim": A("fade", t + li * 1.0, 0.4)})


def _tpl_array(L: Layout, sec: dict, chapter_title: str):
    T = L.T
    p = sec.get("animation_instructions", {}).get("params", {})
    values = p.get("values") or [7, 3, 9, 1, 5, 8]
    y0 = L.heading(p.get("heading") or sec.get("title") or "Array")
    n = len(values)
    cw = min(130, (L.W - 2 * L.m) / n)
    x0 = (L.W - cw * n) / 2
    y = y0 + (L.H - y0) * 0.25
    times = L.reveal_times(n, 1.0, 0.5)
    for i, (v, t0) in enumerate(zip(values, times)):
        L.add({"type": "rect", "x": x0 + i * cw, "y": y, "w": cw - 6, "h": cw - 6, "radius": 8, "fill": T["panel"],
               "stroke": T["accent"], "width": 3, "anim": A("pop", t0, 0.4)})
        L.add({"type": "text", "x": x0 + i * cw + (cw - 6) / 2, "y": y + cw * 0.28, "lines": [str(v)], "size": int(cw * 0.36),
               "bold": True, "color": T["ink"], "anchor": "ma", "line_gap": 1.2, "anim": A("fade", t0 + 0.2, 0.3)})
        L.add({"type": "text", "x": x0 + i * cw + (cw - 6) / 2, "y": y + cw + 6, "lines": [f"[{i}]"], "size": 22,
               "bold": False, "color": T["muted"], "anchor": "ma", "line_gap": 1.2, "anim": A("fade", t0 + 0.3, 0.3)})
    items = [t for t in sec.get("on_screen_text", []) if t][:2]
    yy = y + cw + 60
    for it in items:
        yy += L.text(L.m, yy, it, 26, T["ink"], anim=A("fade", 1.0 + n * 0.5, 0.5), max_lines=2) + 10


def _tpl_summary(L: Layout, sec: dict, chapter_title: str):
    T = L.T
    items = [t for t in sec.get("on_screen_text", []) if t][:5] or [truncate(sec["narration"], 100)]
    y = L.heading(sec.get("title") or "Summary")
    times = L.reveal_times(len(items), 1.0, 0.75)
    avail = L.H - y - 70
    size = 30
    while size > 20 and sum(len(wrap_text(i, size, L.W - 2 * L.m - 70)) * size * 1.25 + 24 for i in items) > avail:
        size -= 2
    for it, t0 in zip(items, times):
        bx, by = L.m, y + 2
        L.add({"type": "rect", "x": bx, "y": by, "w": 34, "h": 34, "radius": 6, "stroke": T["good"], "width": 3,
               "fill": None, "anim": A("draw", t0, 0.3)})
        L.add({"type": "polyline", "points": [[bx + 7, by + 18], [bx + 15, by + 27], [bx + 30, by + 6]], "color": T["good"],
               "width": 5, "anim": A("draw", t0 + 0.3, 0.35)})
        h = L.text(L.m + 56, y, it, size, T["ink"], max_width=L.W - 2 * L.m - 70, anim=A("write", t0 + 0.4, 0.9), max_lines=3)
        y += max(h, 40) + 24


def _tpl_quiz(L: Layout, sec: dict, chapter_title: str):
    T = L.T
    p = sec.get("animation_instructions", {}).get("params", {})
    qs = (p.get("questions") or sec.get("on_screen_text") or [])[:5]
    y = L.heading(sec.get("title") or "Revision questions")
    times = L.reveal_times(len(qs), 1.0, 0.8, min_gap=1.5)
    avail = L.H - y - 70
    size = 28
    while size > 18 and sum(len(wrap_text(q, size, L.W - 2 * L.m - 110)) * size * 1.25 + 36 for q in qs) > avail:
        size -= 2
    for i, (q, t0) in enumerate(zip(qs, times)):
        lines = wrap_text(q, size, L.W - 2 * L.m - 110, max_lines=3)
        h = len(lines) * size * 1.25 + 22
        L.add({"type": "rect", "x": L.m, "y": y, "w": L.W - 2 * L.m, "h": h, "radius": 14, "fill": T["panel"], "anim": A("slide", t0, 0.5)})
        L.add({"type": "text", "x": L.m + 22, "y": y + 11, "lines": [f"Q{i + 1}"], "size": size, "bold": True, "color": T["accent"],
               "anchor": "la", "line_gap": 1.25, "anim": A("slide", t0, 0.5)})
        L.add({"type": "text", "x": L.m + 90, "y": y + 11, "lines": lines, "size": size, "bold": False, "color": T["ink"],
               "anchor": "la", "line_gap": 1.25, "anim": A("write", t0 + 0.3, 1.0)})
        y += h + 14


TEMPLATE_FUNCS = {
    "title": _tpl_title, "bullets": _tpl_bullets, "definition": _tpl_definition, "formula": _tpl_formula,
    "worked_example": _tpl_worked_example, "flowchart": _tpl_flowchart, "bar_chart": _tpl_bar_chart,
    "classroom": _tpl_classroom, "neural_network": _tpl_neural_network, "array": _tpl_array,
    "summary": _tpl_summary, "quiz": _tpl_quiz,
}

TEMPLATE_INFO = {
    "title": ("Motion graphics", "Animated title card"),
    "bullets": ("Whiteboard", "Heading with bullet points written one by one"),
    "definition": ("Whiteboard", "Highlighted definition box"),
    "formula": ("Whiteboard", "Formula with symbol explanations and arrows"),
    "worked_example": ("Whiteboard", "Step-by-step worked example with highlighted answer"),
    "flowchart": ("Technical explainer", "Process / algorithm flowchart"),
    "bar_chart": ("Motion graphics", "Animated bar chart from a source table"),
    "classroom": ("Educational cartoon", "Teacher character, blackboard and speech bubble"),
    "neural_network": ("Technical explainer", "Layered neural network diagram"),
    "array": ("Technical explainer", "Array / data-structure cells with indices"),
    "summary": ("Motion graphics", "Checklist summary with animated ticks"),
    "quiz": ("Motion graphics", "Revision question cards"),
}


def build_scene(section: dict, duration: float, chapter_id: str, chapter_title: str, aspect: str = "16:9",
                theme: str = "whiteboard") -> dict:
    W, H = canvas_size(aspect)
    T = THEMES.get(theme, THEMES["whiteboard"])
    L = Layout(W, H, T, duration)
    tpl = (section.get("animation_instructions") or {}).get("template", "bullets")
    func = TEMPLATE_FUNCS.get(tpl, _tpl_bullets)
    func(L, section, chapter_title)
    refs = section.get("source_references") or []
    L.footer(ref_label(refs[0]) if refs else ("Supplementary explanation" if section.get("origin") == "supplementary" else ""), chapter_title)
    # never let an animation start after the scene ends
    for sh in L.shapes:
        a = sh.get("anim", {})
        if a.get("type", "none") != "none" and a["start"] > max(0.0, duration - 0.4):
            a["start"] = max(0.0, duration - 0.6)
            a["duration"] = min(a["duration"], 0.4)
    return {
        "scene_id": f"{section['section_id']}_scene",
        "chapter_id": chapter_id,
        "section_id": section["section_id"],
        "duration": round(duration, 3),
        "narration": section.get("narration", ""),
        "visual_type": tpl,
        "visual_category": TEMPLATE_INFO.get(tpl, ("", ""))[0],
        "on_screen_text": section.get("on_screen_text", []),
        "animation_instructions": section.get("animation_instructions", {}),
        "source_reference": refs,
        "width": W, "height": H, "aspect": aspect, "theme": theme,
        "background": T["bg"],
        "shapes": L.shapes,
    }


def build_chapter_scenes(script: dict, durations: dict[str, float] | None = None, aspect: str = "16:9",
                         theme: str = "whiteboard", title_card: bool = True) -> list[dict]:
    """durations: section_id -> seconds (from real narration audio). Falls back to estimates."""
    durations = durations or {}
    scenes = []
    if title_card:
        tc = {"section_id": f"{script['chapter_id']}_title", "kind": "custom", "title": script["chapter_title"],
              "narration": script["chapter_title"], "on_screen_text": [script["chapter_title"]],
              "animation_instructions": {"template": "title"}, "source_references": [], "origin": "source"}
        scenes.append(build_scene(tc, 3.5, script["chapter_id"], script["chapter_title"], aspect, theme))
        scenes[-1]["narration"] = ""
        scenes[-1]["is_title_card"] = True
    for sec in script["sections"]:
        d = durations.get(sec["section_id"]) or sec.get("estimated_duration") or 5.0
        scenes.append(build_scene(sec, max(3.0, float(d)), script["chapter_id"], script["chapter_title"], aspect, theme))
    return scenes


def animation_end_time(scene: dict) -> float:
    end = 0.0
    for sh in scene["shapes"]:
        a = sh.get("anim") or {}
        if a.get("type", "none") != "none":
            end = max(end, a["start"] + a["duration"])
    return min(end, scene["duration"])


def ease_out_cubic(p: float) -> float:
    return 1 - (1 - p) ** 3


def ease_out_back(p: float) -> float:
    c1, c3 = 1.70158, 2.70158
    return 1 + c3 * (p - 1) ** 3 + c1 * (p - 1) ** 2


def progress(anim: dict | None, t: float) -> float:
    if not anim or anim.get("type", "none") == "none":
        return 1.0
    if t <= anim["start"]:
        return 0.0
    return min(1.0, (t - anim["start"]) / anim["duration"])


__all__ = ["build_scene", "build_chapter_scenes", "THEMES", "TEMPLATE_INFO", "canvas_size", "progress",
           "animation_end_time", "ease_out_cubic", "ease_out_back", "math"]
