"""Export a scene as a self-contained animated SVG (SMIL) for browser preview.

The MP4 is rendered by rasterizer.py from the same scene JSON, so the preview
and the final video share layout, colours and timing.
"""
from __future__ import annotations

import math
from xml.sax.saxutils import escape

FONT = "Segoe UI, Arial, DejaVu Sans, sans-serif"


def _a(attr: str, frm, to, begin: float, dur: float) -> str:
    return (f'<animate attributeName="{attr}" from="{frm}" to="{to}" begin="{begin:.2f}s" dur="{dur:.2f}s" '
            f'fill="freeze" calcMode="spline" keySplines="0.2 0.7 0.3 1" keyTimes="0;1"/>')


def _wrap_anim(inner: str, anim: dict, bbox: tuple[float, float, float, float], uid: str, defs: list[str]) -> str:
    kind = (anim or {}).get("type", "none")
    if kind == "none":
        return inner
    b, d = anim["start"], anim["duration"]
    x, y, w, h = bbox
    if kind == "write":
        defs.append(f'<clipPath id="c{uid}"><rect x="{x - 4:.1f}" y="{y - 4:.1f}" width="0" height="{h + 12:.1f}">'
                    f'{_a("width", 0, f"{w + 12:.1f}", b, d)}</rect></clipPath>')
        return f'<g clip-path="url(#c{uid})">{inner}</g>'
    if kind == "grow":
        defs.append(f'<clipPath id="c{uid}"><rect x="{x - 2:.1f}" y="{y + h:.1f}" width="{w + 4:.1f}" height="0">'
                    f'{_a("y", f"{y + h:.1f}", f"{y - 2:.1f}", b, d)}{_a("height", 0, f"{h + 4:.1f}", b, d)}</rect></clipPath>')
        return f'<g clip-path="url(#c{uid})">{inner}</g>'
    if kind == "slide":
        return (f'<g opacity="0">{_a("opacity", 0, 1, b, d)}'
                f'<animateTransform attributeName="transform" type="translate" from="-80 0" to="0 0" begin="{b:.2f}s" dur="{d:.2f}s" fill="freeze"/>'
                f'{inner}</g>')
    if kind == "pop":
        cx, cy = x + w / 2, y + h / 2
        return (f'<g opacity="0">{_a("opacity", 0, 1, b, d * 0.6)}'
                f'<g transform="translate({cx:.1f} {cy:.1f})"><g>'
                f'<animateTransform attributeName="transform" type="scale" from="0.05" to="1" begin="{b:.2f}s" dur="{d:.2f}s" fill="freeze"/>'
                f'<g transform="translate({-cx:.1f} {-cy:.1f})">{inner}</g></g></g></g>')
    return f'<g opacity="0">{_a("opacity", 0, 1, b, d)}{inner}</g>'


def _text_svg(sh: dict) -> tuple[str, tuple]:
    anchor = {"l": "start", "m": "middle", "r": "end"}[sh.get("anchor", "la")[0]]
    size = sh["size"]
    out = []
    y = sh["y"] + size * 0.9
    maxw = 0.0
    for line in sh.get("lines", []):
        out.append(f'<text x="{sh["x"]:.1f}" y="{y:.1f}" font-size="{size}" font-family="{FONT}" '
                   f'font-weight="{"700" if sh.get("bold") else "400"}" fill="{sh["color"]}" text-anchor="{anchor}">{escape(line)}</text>')
        y += size * sh.get("line_gap", 1.25)
        maxw = max(maxw, len(line) * size * 0.56)
    x0 = sh["x"] - (maxw / 2 if anchor == "middle" else (maxw if anchor == "end" else 0))
    h = len(sh.get("lines", [])) * size * sh.get("line_gap", 1.25)
    return "".join(out), (x0, sh["y"], maxw, h)


def _character_svg(sh: dict) -> tuple[str, tuple]:
    s, x, y = sh.get("scale", 1.0), sh["x"], sh["y"]
    ink, skin, shirt = sh["ink"], sh["skin"], sh["shirt"]
    t0, t1 = sh.get("talk", [0, 0])
    hx, hy, hr = x, y - 252 * s, 42 * s
    parts = [
        f'<rect x="{x - 32 * s:.1f}" y="{y - 95 * s:.1f}" width="{26 * s:.1f}" height="{87 * s:.1f}" rx="{6 * s:.1f}" fill="#374151"/>',
        f'<rect x="{x + 6 * s:.1f}" y="{y - 95 * s:.1f}" width="{26 * s:.1f}" height="{87 * s:.1f}" rx="{6 * s:.1f}" fill="#374151"/>',
        f'<rect x="{x - 40 * s:.1f}" y="{y - 14 * s:.1f}" width="{38 * s:.1f}" height="{14 * s:.1f}" rx="{6 * s:.1f}" fill="{ink}"/>',
        f'<rect x="{x + 2 * s:.1f}" y="{y - 14 * s:.1f}" width="{38 * s:.1f}" height="{14 * s:.1f}" rx="{6 * s:.1f}" fill="{ink}"/>',
        f'<rect x="{x - 48 * s:.1f}" y="{y - 200 * s:.1f}" width="{96 * s:.1f}" height="{112 * s:.1f}" rx="{22 * s:.1f}" fill="{shirt}"/>',
        f'<line x1="{x + 36 * s:.1f}" y1="{y - 180 * s:.1f}" x2="{x + 120 * s:.1f}" y2="{y - 235 * s:.1f}" stroke="{shirt}" stroke-width="{16 * s:.1f}" stroke-linecap="round"/>',
        f'<circle cx="{x + 120 * s:.1f}" cy="{y - 235 * s:.1f}" r="{11 * s:.1f}" fill="{skin}"/>',
        f'<line x1="{x - 40 * s:.1f}" y1="{y - 180 * s:.1f}" x2="{x - 58 * s:.1f}" y2="{y - 108 * s:.1f}" stroke="{shirt}" stroke-width="{16 * s:.1f}" stroke-linecap="round"/>',
        f'<circle cx="{x - 58 * s:.1f}" cy="{y - 107 * s:.1f}" r="{11 * s:.1f}" fill="{skin}"/>',
        f'<rect x="{x - 12 * s:.1f}" y="{y - 218 * s:.1f}" width="{24 * s:.1f}" height="{22 * s:.1f}" fill="{skin}"/>',
        f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="{hr:.1f}" fill="{skin}"/>',
        f'<path d="M {hx - hr - 2 * s:.1f} {hy - 2:.1f} A {hr + 2 * s:.1f} {hr:.1f} 0 0 1 {hx + hr + 2 * s:.1f} {hy - 2:.1f} Z" fill="{ink}"/>',
        f'<circle cx="{hx - 15 * s:.1f}" cy="{hy + 1 * s:.1f}" r="{5 * s:.1f}" fill="{ink}"/>',
        f'<circle cx="{hx + 15 * s:.1f}" cy="{hy + 1 * s:.1f}" r="{5 * s:.1f}" fill="{ink}"/>',
        f'<ellipse cx="{hx:.1f}" cy="{hy + 18 * s:.1f}" rx="{10 * s:.1f}" ry="{2 * s:.1f}" fill="#7F1D1D">'
        f'<animate attributeName="ry" values="{2 * s:.1f};{7 * s:.1f};{2 * s:.1f}" dur="0.33s" begin="{t0:.2f}s" '
        f'repeatCount="{max(1, int((t1 - t0) / 0.33))}"/></ellipse>',
    ]
    return "".join(parts), (x - 70 * s, y - 300 * s, 200 * s, 300 * s)


def _icon_svg(sh: dict) -> tuple[str, tuple]:
    from .icons import icon_primitives
    out = []
    for pr in icon_primitives(sh["name"], sh["x"], sh["y"], sh["size"], sh["color"], sh.get("accent", sh["color"])):
        fill = pr.get("fill") or "none"
        stroke = f' stroke="{pr["stroke"]}" stroke-width="{pr.get("w", 2):.1f}" stroke-linejoin="round" stroke-linecap="round"' if pr.get("stroke") else ""
        k = pr["k"]
        if k == "rect":
            x0, y0, x1, y1 = pr["box"]
            out.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}" rx="{pr.get("r", 0):.1f}" fill="{fill}"{stroke}/>')
        elif k in ("ellipse", "chord", "arc"):
            x0, y0, x1, y1 = pr["box"]
            cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
            if k == "ellipse":
                out.append(f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="{fill}"{stroke}/>')
            else:
                a0, a1 = math.radians(pr["a0"]), math.radians(pr["a1"])
                p0 = (cx + rx * math.cos(a0), cy + ry * math.sin(a0))
                p1 = (cx + rx * math.cos(a1), cy + ry * math.sin(a1))
                large = 1 if (pr["a1"] - pr["a0"]) % 360 > 180 else 0
                path = f'M {p0[0]:.1f} {p0[1]:.1f} A {rx:.1f} {ry:.1f} 0 {large} 1 {p1[0]:.1f} {p1[1]:.1f}' + (" Z" if k == "chord" else "")
                out.append(f'<path d="{path}" fill="{fill if k == "chord" else "none"}"{stroke}/>')
        elif k in ("poly", "line"):
            pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in pr["pts"])
            tag = "polygon" if k == "poly" else "polyline"
            out.append(f'<{tag} points="{pts}" fill="{fill if k == "poly" else "none"}"{stroke}/>')
        elif k == "text":
            out.append(f'<text x="{pr["xy"][0]:.1f}" y="{pr["xy"][1] + pr["size"] * 0.35:.1f}" font-size="{pr["size"]:.1f}" '
                       f'font-family="{FONT}" font-weight="700" text-anchor="middle" fill="{pr["fill"]}">{escape(pr["text"])}</text>')
    return "".join(out), (sh["x"], sh["y"], sh["size"], sh["size"])


def _token_svg(sh: dict, duration: float) -> tuple[str, tuple]:
    pts, times = sh["points"], sh["times"]
    keys = [(0.0, pts[0])]
    for i in range(1, min(len(pts), len(times))):
        keys.append((max(keys[-1][0], times[i] - 0.6), pts[i - 1]))
        keys.append((max(keys[-1][0], times[i]), pts[i]))
    keys.append((max(keys[-1][0], duration), keys[-1][1]))
    D = max(0.1, duration)
    kt = ";".join(f"{min(1.0, k / D):.4f}" for k, _ in keys)
    cx = ";".join(f"{p[0]:.1f}" for _, p in keys)
    cy = ";".join(f"{p[1]:.1f}" for _, p in keys)
    r = sh.get("r", 10)
    anim = (f'<animate attributeName="cx" values="{cx}" keyTimes="{kt}" dur="{D:.2f}s" fill="freeze"/>'
            f'<animate attributeName="cy" values="{cy}" keyTimes="{kt}" dur="{D:.2f}s" fill="freeze"/>')
    inner = (f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="{r + 4}" fill="#FFFFFF">{anim}</circle>'
             f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="{r}" fill="{sh["color"]}">{anim}</circle>')
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return inner, (min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)


def scene_to_svg(scene: dict) -> str:
    W, H = scene["width"], scene["height"]
    defs: list[str] = []
    body: list[str] = []
    for i, sh in enumerate(scene["shapes"]):
        t = sh["type"]
        uid = f"{i}"
        anim = sh.get("anim") or {}
        if t == "text":
            inner, bbox = _text_svg(sh)
        elif t == "rect":
            fill = sh.get("fill") or "none"
            stroke = f' stroke="{sh["stroke"]}" stroke-width="{sh.get("width", 2)}"' if sh.get("stroke") else ""
            inner = (f'<rect x="{sh["x"]:.1f}" y="{sh["y"]:.1f}" width="{sh["w"]:.1f}" height="{sh["h"]:.1f}" '
                     f'rx="{sh.get("radius", 0)}" fill="{fill}"{stroke}/>')
            bbox = (sh["x"], sh["y"], sh["w"], sh["h"])
            if anim.get("type") == "draw":
                per = 2 * (sh["w"] + sh["h"])
                inner = (f'<rect x="{sh["x"]:.1f}" y="{sh["y"]:.1f}" width="{sh["w"]:.1f}" height="{sh["h"]:.1f}" rx="{sh.get("radius", 0)}" '
                         f'fill="{fill}" fill-opacity="0" stroke="{sh.get("stroke") or fill}" stroke-width="{sh.get("width", 2)}" '
                         f'stroke-dasharray="{per:.0f}" stroke-dashoffset="{per:.0f}">'
                         f'{_a("stroke-dashoffset", f"{per:.0f}", 0, anim["start"], anim["duration"])}'
                         f'{_a("fill-opacity", 0, 1, anim["start"] + anim["duration"] * 0.6, anim["duration"] * 0.4)}</rect>')
                anim = {"type": "none"}
        elif t == "circle":
            stroke = f' stroke="{sh["stroke"]}" stroke-width="{sh.get("width", 2)}"' if sh.get("stroke") else ""
            inner = f'<circle cx="{sh["cx"]:.1f}" cy="{sh["cy"]:.1f}" r="{sh["r"]:.1f}" fill="{sh.get("fill") or "none"}"{stroke}/>'
            bbox = (sh["cx"] - sh["r"], sh["cy"] - sh["r"], 2 * sh["r"], 2 * sh["r"])
        elif t in ("line", "polyline"):
            pts = [(sh["x1"], sh["y1"]), (sh["x2"], sh["y2"])] if t == "line" else [tuple(p) for p in sh["points"]]
            length = sum(math.dist(pts[k], pts[k + 1]) for k in range(len(pts) - 1)) or 1
            marker = ""
            if sh.get("arrow"):
                defs.append(f'<marker id="m{uid}" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto">'
                            f'<path d="M0,0 L8,4 L0,8 z" fill="{sh["color"]}"/></marker>')
                marker = f' marker-end="url(#m{uid})"'
            pts_s = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
            dash = ""
            if anim.get("type") == "draw":
                dash = (f' stroke-dasharray="{length:.1f}" stroke-dashoffset="{length:.1f}"')
            inner = (f'<polyline points="{pts_s}" fill="none" stroke="{sh["color"]}" stroke-width="{sh.get("width", 3)}" '
                     f'stroke-linecap="round" stroke-linejoin="round"{marker}{dash}>'
                     + (_a("stroke-dashoffset", f"{length:.1f}", 0, anim["start"], anim["duration"]) if dash else "")
                     + "</polyline>")
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            bbox = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
            if dash:
                anim = {"type": "none"}
        elif t == "bubble":
            x, y, w, h = sh["x"], sh["y"], sh["w"], sh["h"]
            bx = min(max(sh["tail_x"], x + 30), x + w - 60)
            txt, _ = _text_svg({"x": x + w / 2, "y": y + 17, "lines": sh["lines"], "size": sh["size"], "bold": True,
                                "color": sh["color"], "anchor": "ma", "line_gap": 1.25})
            inner = (f'<polygon points="{bx},{y + h - 4} {bx + 40},{y + h - 4} {sh["tail_x"]},{sh["tail_y"]}" fill="{sh["fill"]}" stroke="{sh["stroke"]}" stroke-width="3"/>'
                     f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="22" fill="{sh["fill"]}" stroke="{sh["stroke"]}" stroke-width="3"/>'
                     f'<line x1="{bx + 3}" y1="{y + h - 2}" x2="{bx + 37}" y2="{y + h - 2}" stroke="{sh["fill"]}" stroke-width="5"/>{txt}')
            bbox = (x, y, w, h)
        elif t == "character":
            inner, bbox = _character_svg(sh)
        elif t == "icon":
            inner, bbox = _icon_svg(sh)
        elif t == "token":
            inner, bbox = _token_svg(sh, scene["duration"])
        else:
            continue
        g = _wrap_anim(inner, anim, bbox, uid, defs)
        if sh.get("hide_at") is not None:
            g = f'<g>{g}<set attributeName="visibility" to="hidden" begin="{sh["hide_at"]:.2f}s" fill="freeze"/></g>'
        body.append(g)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
            f'<defs>{"".join(defs)}</defs><rect width="100%" height="100%" fill="{scene["background"]}"/>'
            + "".join(body) + "</svg>")
