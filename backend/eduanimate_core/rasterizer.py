"""Pillow-based frame renderer for scene JSON (CPU only, no GPU, no Cairo).

Frames are produced one at a time and streamed to FFmpeg, so a full lecture
is never held in memory. Identical consecutive frames (after all animations
have finished) are reused instead of being redrawn.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw

from .fonts import get_font, script_of
from .scenes import ease_out_back, ease_out_cubic, progress


@lru_cache(maxsize=512)
def hex_rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def blend(bg: tuple, fg: tuple, p: float) -> tuple[int, int, int]:
    if p >= 1:
        return fg
    return tuple(int(b + (f - b) * p) for b, f in zip(bg, fg))  # type: ignore[return-value]


class SceneRenderer:
    def __init__(self, scene: dict, out_w: int, out_h: int, supersample: int = 2):
        self.scene = scene
        self.out_w, self.out_h = out_w, out_h
        self.ss = max(1, int(supersample))
        self.k = out_w / scene["width"] * self.ss  # logical -> internal pixels
        self.bg = hex_rgb(scene.get("background", "#FFFFFF"))
        self._last_key = None
        self._last_bytes: bytes | None = None
        self._static = None

    # ------------------------------------------------------------ helpers
    def _s(self, v: float) -> float:
        return v * self.k

    def _col(self, c, p: float):
        if c is None:
            return None
        return blend(self.bg, hex_rgb(c), p)

    def frame_key(self, t: float) -> tuple:
        key = []
        for sh in self.scene["shapes"]:
            key.append(round(progress(sh.get("anim"), t), 3))
            if sh.get("hide_at") is not None:
                key.append(t >= sh["hide_at"])
            if sh["type"] == "token":
                key.append(tuple(round(v) for v in token_pos(sh, t)))
            if sh["type"] == "character":
                t0, t1 = sh.get("talk", [0, 0])
                key.append(int(t * 6) % 2 if t0 <= t <= t1 else -1)
        return tuple(key)

    def render_rgb(self, t: float) -> bytes:
        key = self.frame_key(t)
        if key == self._last_key and self._last_bytes is not None:
            return self._last_bytes
        img = self.render_image(t)
        data = img.tobytes()
        self._last_key, self._last_bytes = key, data
        return data

    def render_image(self, t: float) -> Image.Image:
        W, H = int(self.out_w * self.ss), int(self.out_h * self.ss)
        img = Image.new("RGB", (W, H), self.bg)
        d = ImageDraw.Draw(img)
        for sh in self.scene["shapes"]:
            if sh.get("hide_at") is not None and t >= sh["hide_at"]:
                continue
            p = progress(sh.get("anim"), t)
            if p <= 0:
                continue
            fn = getattr(self, f"_draw_{sh['type']}", None)
            if fn:
                fn(d, sh, p, t)
        if self.ss > 1:
            img = img.reduce(self.ss)
        if img.size != (self.out_w, self.out_h):
            img = img.resize((self.out_w, self.out_h))
        return img

    # ------------------------------------------------------------ primitives
    def _anim_offsets(self, sh: dict, p: float) -> tuple[float, float, float]:
        """returns (alpha, dx, scale) for the shape's animation type."""
        kind = (sh.get("anim") or {}).get("type", "none")
        if kind == "fade":
            return p, 0.0, 1.0
        if kind == "slide":
            e = ease_out_cubic(p)
            return min(1.0, p * 1.6), -(1 - e) * 80, 1.0
        if kind == "pop":
            return min(1.0, p * 2), 0.0, max(0.05, ease_out_back(p))
        return 1.0, 0.0, 1.0

    def _draw_text(self, d: ImageDraw.ImageDraw, sh: dict, p: float, t: float):
        kind = (sh.get("anim") or {}).get("type", "none")
        alpha, dx, _ = self._anim_offsets(sh, p)
        lines = sh.get("lines") or []
        size = sh["size"]
        font_px = max(6, int(round(size * self.k)))
        color = self._col(sh["color"], alpha)
        total = sum(len(l) for l in lines)
        reveal = int(round(total * p)) if kind == "write" else total
        x0 = sh["x"] + dx
        y = sh["y"]
        anchor = sh.get("anchor", "la")
        for line in lines:
            if reveal <= 0:
                break
            font = get_font(font_px, sh.get("bold", False), script_of(line))
            part = line[:reveal]
            reveal -= len(line)
            full_w = font.getlength(line) / self.k
            if anchor[0] == "m":
                lx = x0 - full_w / 2
            elif anchor[0] == "r":
                lx = x0 - full_w
            else:
                lx = x0
            if script_of(line) == "arabic" and anchor[0] == "l":
                lx = x0  # RTL text is drawn as a whole line
                part = line if part else ""
            d.text((self._s(lx), self._s(y)), part, font=font, fill=color, anchor="la")
            y += size * sh.get("line_gap", 1.25)

    def _draw_rect(self, d, sh, p, t):
        kind = (sh.get("anim") or {}).get("type", "none")
        x, y, w, h = sh["x"], sh["y"], sh["w"], sh["h"]
        alpha, dx, sc = self._anim_offsets(sh, p)
        x += dx
        if kind == "grow":
            e = ease_out_cubic(p)
            g = sh.get("grow", "up")
            if g == "up":
                y, h = y + h * (1 - e), h * e
            elif g == "down":
                h = h * e
            else:
                w = w * e
        if kind == "pop" and sc != 1.0:
            cx, cy = x + w / 2, y + h / 2
            w, h = w * sc, h * sc
            x, y = cx - w / 2, cy - h / 2
        if w <= 0.5 or h <= 0.5:
            return
        r = sh.get("radius", 0)
        width = max(1, int(round(sh.get("width", 2) * self.k)))
        box = [self._s(x), self._s(y), self._s(x + w), self._s(y + h)]
        if kind == "draw":
            # outline is drawn progressively, fill fades in at the end
            if sh.get("fill") and p > 0.6:
                fp = (p - 0.6) / 0.4
                d.rounded_rectangle(box, radius=self._s(r), fill=self._col(sh["fill"], fp))
            if sh.get("stroke"):
                self._partial_rect_outline(d, x, y, w, h, p, self._col(sh["stroke"], 1.0), width)
            elif p >= 1 and sh.get("fill"):
                pass
            return
        fill = self._col(sh.get("fill"), alpha)
        outline = self._col(sh.get("stroke"), alpha)
        d.rounded_rectangle(box, radius=self._s(min(r, w / 2, h / 2)), fill=fill, outline=outline,
                            width=width if outline else 0)

    def _partial_rect_outline(self, d, x, y, w, h, p, color, width):
        pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]
        self._partial_polyline(d, pts, p, color, width)

    def _partial_polyline(self, d, pts, p, color, width):
        segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        lengths = [math.dist(a, b) for a, b in segs]
        total = sum(lengths) or 1
        remain = total * p
        out = [pts[0]]
        for (a, b), L in zip(segs, lengths):
            if remain <= 0:
                break
            if remain >= L:
                out.append(b)
                remain -= L
            else:
                f = remain / L
                out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
                remain = 0
        if len(out) >= 2:
            d.line([(self._s(a), self._s(b)) for a, b in out], fill=color, width=width, joint="curve")
        return out[-1]

    def _draw_polyline(self, d, sh, p, t):
        kind = (sh.get("anim") or {}).get("type", "none")
        width = max(1, int(round(sh.get("width", 3) * self.k)))
        pts = [tuple(pt) for pt in sh["points"]]
        if kind == "draw":
            self._partial_polyline(d, pts, p, self._col(sh["color"], 1.0), width)
        else:
            alpha, _, _ = self._anim_offsets(sh, p)
            self._partial_polyline(d, pts, 1.0, self._col(sh["color"], alpha), width)

    def _draw_line(self, d, sh, p, t):
        kind = (sh.get("anim") or {}).get("type", "none")
        x1, y1, x2, y2 = sh["x1"], sh["y1"], sh["x2"], sh["y2"]
        alpha = 1.0
        if kind == "draw":
            x2, y2 = x1 + (x2 - x1) * p, y1 + (y2 - y1) * p
        else:
            alpha, _, _ = self._anim_offsets(sh, p)
        col = self._col(sh["color"], alpha)
        width = max(1, int(round(sh.get("width", 3) * self.k)))
        d.line([self._s(x1), self._s(y1), self._s(x2), self._s(y2)], fill=col, width=width)
        if sh.get("arrow") and (kind != "draw" or p > 0.85):
            ang = math.atan2(y2 - y1, x2 - x1)
            size = 8 + sh.get("width", 3) * 2
            pts = [(x2, y2), (x2 - size * math.cos(ang - 0.45), y2 - size * math.sin(ang - 0.45)),
                   (x2 - size * math.cos(ang + 0.45), y2 - size * math.sin(ang + 0.45))]
            d.polygon([(self._s(a), self._s(b)) for a, b in pts], fill=col)

    def _draw_circle(self, d, sh, p, t):
        kind = (sh.get("anim") or {}).get("type", "none")
        cx, cy, r = sh["cx"], sh["cy"], sh["r"]
        alpha, dx, sc = self._anim_offsets(sh, p)
        cx += dx
        width = max(1, int(round(sh.get("width", 2) * self.k)))
        if kind == "draw":
            box = [self._s(cx - r), self._s(cy - r), self._s(cx + r), self._s(cy + r)]
            if sh.get("fill") and p > 0.6:
                d.ellipse(box, fill=self._col(sh["fill"], (p - 0.6) / 0.4))
            d.arc(box, -90, -90 + 360 * p, fill=self._col(sh.get("stroke") or sh.get("fill") or "#000000", 1), width=width)
            return
        r = r * sc
        box = [self._s(cx - r), self._s(cy - r), self._s(cx + r), self._s(cy + r)]
        outline = self._col(sh.get("stroke"), alpha)
        d.ellipse(box, fill=self._col(sh.get("fill"), alpha), outline=outline, width=width if outline else 0)

    def _draw_token(self, d, sh, p, t):
        alpha, _, _ = self._anim_offsets(sh, p)
        x, y = token_pos(sh, t)
        r = sh.get("r", 10)
        col = self._col(sh["color"], alpha)
        d.ellipse([self._s(x - r - 4), self._s(y - r - 4), self._s(x + r + 4), self._s(y + r + 4)], fill=self._col("#FFFFFF", alpha))
        d.ellipse([self._s(x - r), self._s(y - r), self._s(x + r), self._s(y + r)], fill=col)

    def _draw_icon(self, d, sh, p, t):
        from .icons import icon_primitives
        alpha, dx, sc = self._anim_offsets(sh, p)
        size = sh["size"]
        cx, cy = sh["x"] + size / 2, sh["y"] + size / 2
        S = self._s

        def tf(px, py):
            return S(cx + (px - cx) * sc + dx), S(cy + (py - cy) * sc)
        bg = self.scene.get("background", "#FFFFFF")
        for pr in icon_primitives(sh["name"], sh["x"], sh["y"], size, sh["color"], sh.get("accent", sh["color"]), "#FFFFFF"):
            fill = self._col(pr.get("fill"), alpha) if pr.get("fill") else None
            stroke = self._col(pr.get("stroke"), alpha) if pr.get("stroke") else None
            w = max(1, int(round(pr.get("w", 2) * self.k * sc)))
            k = pr["k"]
            if k in ("rect", "ellipse", "arc", "chord"):
                x0, y0, x1, y1 = pr["box"]
                (a, b), (c, e) = tf(x0, y0), tf(x1, y1)
                box = [min(a, c), min(b, e), max(a, c), max(b, e)]
                if box[2] - box[0] < 1 or box[3] - box[1] < 1:
                    continue
                if k == "rect":
                    d.rounded_rectangle(box, radius=S(pr.get("r", 0)) * sc, fill=fill, outline=stroke, width=w if stroke else 0)
                elif k == "ellipse":
                    d.ellipse(box, fill=fill, outline=stroke, width=w if stroke else 0)
                elif k == "arc":
                    d.arc(box, pr["a0"], pr["a1"], fill=stroke, width=w)
                else:
                    d.chord(box, pr["a0"], pr["a1"], fill=fill)
            elif k == "poly":
                pts = [tf(*q) for q in pr["pts"]]
                d.polygon(pts, fill=fill)
                if stroke:
                    d.line(pts + [pts[0]], fill=stroke, width=w, joint="curve")
            elif k == "line":
                d.line([tf(*q) for q in pr["pts"]], fill=stroke, width=w, joint="curve")
            elif k == "text" and sc > 0.3:
                font = get_font(max(6, int(pr["size"] * self.k * sc)), True)
                d.text(tf(*pr["xy"]), pr["text"], font=font, fill=fill, anchor="mm")
        del bg

    def _draw_bubble(self, d, sh, p, t):
        alpha, _, sc = self._anim_offsets(sh, p)
        x, y, w, h = sh["x"], sh["y"], sh["w"], sh["h"]
        cx, cy = x + w / 2, y + h / 2
        w2, h2 = w * sc, h * sc
        x, y = cx - w2 / 2, cy - h2 / 2
        fill, stroke = self._col(sh["fill"], alpha), self._col(sh["stroke"], alpha)
        width = max(1, int(round(3 * self.k)))
        tx, ty = sh["tail_x"], sh["tail_y"]
        bx = min(max(tx, x + 30), x + w2 - 60)
        tail = [(bx, y + h2 - 4), (bx + 40, y + h2 - 4), (tx, ty)]
        d.polygon([(self._s(a), self._s(b)) for a, b in tail], fill=fill, outline=stroke)
        d.rounded_rectangle([self._s(x), self._s(y), self._s(x + w2), self._s(y + h2)], radius=self._s(22 * sc),
                            fill=fill, outline=stroke, width=width)
        d.line([self._s(bx + 3), self._s(y + h2 - 2), self._s(bx + 37), self._s(y + h2 - 2)], fill=fill, width=width + 2)
        if p >= 0.6:
            tp = min(1.0, (p - 0.6) / 0.4)
            self._draw_text(d, {"x": cx, "y": y + 17, "lines": sh["lines"], "size": sh["size"], "bold": True,
                                "color": sh["color"], "anchor": "ma", "line_gap": 1.25, "anim": {"type": "fade"}}, tp, t)

    def _draw_character(self, d, sh, p, t):
        alpha, dx, _ = self._anim_offsets(sh, p)
        s = sh.get("scale", 1.0)
        x, y = sh["x"] + dx, sh["y"]
        skin, shirt, ink = self._col(sh["skin"], alpha), self._col(sh["shirt"], alpha), self._col(sh["ink"], alpha)
        pants = self._col("#374151", alpha)
        S = self._s

        def R(x0, y0, x1, y1, fill, r=0):
            d.rounded_rectangle([S(x0), S(y0), S(x1), S(y1)], radius=S(r), fill=fill)

        # legs and shoes
        R(x - 32 * s, y - 95 * s, x - 6 * s, y - 8 * s, pants, 6 * s)
        R(x + 6 * s, y - 95 * s, x + 32 * s, y - 8 * s, pants, 6 * s)
        R(x - 40 * s, y - 14 * s, x - 2 * s, y, ink, 6 * s)
        R(x + 2 * s, y - 14 * s, x + 40 * s, y, ink, 6 * s)
        # body
        R(x - 48 * s, y - 200 * s, x + 48 * s, y - 88 * s, shirt, 22 * s)
        # arms: one pointing to the board, one resting
        aw = max(2, int(round(16 * s * self.k)))
        wave = math.sin(t * 2.2) * 6 * s if (sh.get("talk", [0, 0])[0] <= t <= sh.get("talk", [0, 0])[1]) else 0
        hand = (x + 120 * s, y - 235 * s + wave)
        d.line([S(x + 36 * s), S(y - 180 * s), S(hand[0]), S(hand[1])], fill=shirt, width=aw)
        d.ellipse([S(hand[0] - 11 * s), S(hand[1] - 11 * s), S(hand[0] + 11 * s), S(hand[1] + 11 * s)], fill=skin)
        d.line([S(x - 40 * s), S(y - 180 * s), S(x - 58 * s), S(y - 108 * s)], fill=shirt, width=aw)
        d.ellipse([S(x - 69 * s), S(y - 118 * s), S(x - 47 * s), S(y - 96 * s)], fill=skin)
        # neck + head
        R(x - 12 * s, y - 218 * s, x + 12 * s, y - 196 * s, skin)
        hx, hy, hr = x, y - 252 * s, 42 * s
        d.ellipse([S(hx - hr), S(hy - hr), S(hx + hr), S(hy + hr)], fill=skin)
        d.chord([S(hx - hr - 2 * s), S(hy - hr - 6 * s), S(hx + hr + 2 * s), S(hy + hr * 0.6)], 180, 360, fill=ink)
        # eyes (blink every ~3.5 s)
        blink = (t % 3.5) < 0.12
        for ex in (hx - 15 * s, hx + 15 * s):
            if blink:
                d.line([S(ex - 5 * s), S(hy + 2 * s), S(ex + 5 * s), S(hy + 2 * s)], fill=ink, width=max(1, int(3 * s * self.k)))
            else:
                d.ellipse([S(ex - 5 * s), S(hy - 4 * s), S(ex + 5 * s), S(hy + 6 * s)], fill=ink)
        # mouth
        t0, t1 = sh.get("talk", [0, 0])
        talking = t0 <= t <= t1 and int(t * 6) % 2 == 1
        if talking:
            d.ellipse([S(hx - 10 * s), S(hy + 14 * s), S(hx + 10 * s), S(hy + 28 * s)], fill=self._col("#7F1D1D", alpha))
        else:
            d.arc([S(hx - 13 * s), S(hy + 6 * s), S(hx + 13 * s), S(hy + 24 * s)], 20, 160, fill=ink, width=max(1, int(3 * s * self.k)))


def token_pos(sh: dict, t: float, move: float = 0.6) -> tuple[float, float]:
    """Position of a travelling token: waits at step i, then moves to step i+1 just before it is spoken."""
    pts, times = sh["points"], sh["times"]
    pos = pts[0]
    for i in range(1, min(len(pts), len(times))):
        t1 = times[i]
        t0 = t1 - move
        if t >= t1:
            pos = pts[i]
        elif t > t0:
            f = (t - t0) / move
            a, b = pts[i - 1], pts[i]
            f = f * f * (3 - 2 * f)
            return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        else:
            break
    return (pos[0], pos[1])


def render_still(scene: dict, t: float, out_w: int, out_h: int, supersample: int = 2) -> Image.Image:
    return SceneRenderer(scene, out_w, out_h, supersample).render_image(t)
