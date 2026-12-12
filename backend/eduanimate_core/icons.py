"""Simple vector icons (drawn from basic shapes) chosen from the meaning of a line of text.

Icons make abstract steps easier to follow: a document for "load the documents", a database
cylinder for "store", a magnifier for "search/retrieve", a chip for "AI model", etc.
"""
from __future__ import annotations

import re

# (icon, keywords) — first match wins, so put the most specific first
_RULES = [
    ("vector", r"\b(embedding|embeddings|vector(?!\s+database)|numbers?|numeric)\b"),
    ("database", r"\b(database|vector database|store[sd]?|storage|index(?:ing|ed)?|faiss|chroma|pinecone|milvus)\b"),
    ("search", r"\b(search|retriev\w*|find|finds|look\s?up|query|queries|similar|match\w*)\b"),
    ("brain", r"\b(model|llm|language model|ai|neural|generat\w*|predict\w*|learn\w*|train\w*)\b"),
    ("chunks", r"\b(chunk\w*|split\w*|splitter|pieces?|segment\w*)\b"),
    ("document", r"\b(document\w*|pdf|file\w*|pages?|notes|handbook|textbook|source\w*|loader|load\w*|text)\b"),
    ("chat", r"\b(answer\w*|prompt\w*|chat\w*|repl\w*|respon\w*|ask\w*|explain\w*)\b"),
    ("user", r"\b(user\w*|student\w*|person|people|teacher|you)\b"),
    ("check", r"\b(correct\w*|accura\w*|precision|faithful\w*|evaluat\w*|test\w*|verif\w*|approve\w*)\b"),
    ("warning", r"\b(hallucinat\w*|error\w*|mistake\w*|wrong|limitation\w*|problem\w*|risk\w*)\b"),
    ("chart", r"\b(score\w*|measure\w*|percent\w*|graph\w*|chart\w*|statistic\w*|metric\w*)\b"),
    ("gear", r"\b(process\w*|architecture|system\w*|pipeline\w*|component\w*|engine|tool\w*|step\w*)\b"),
    ("book", r"\b(definition|concept\w*|theory|lesson|chapter|book\w*)\b"),
    ("bulb", r"\b(idea\w*|example\w*|tip\w*|imagine|analog\w*|think)\b"),
]
ICONS = [name for name, _ in _RULES]


def icon_for(text: str) -> str | None:
    t = (text or "").lower()
    for name, pat in _RULES:
        if re.search(pat, t):
            return name
    return None


def icon_primitives(name: str, x: float, y: float, s: float, color: str, accent: str, bg: str = "#FFFFFF") -> list[dict]:
    """Icon as primitive shapes inside the box (x, y, s, s). Shared by the rasteriser and the SVG export."""
    u = s / 100.0
    X = lambda v: x + v * u  # noqa: E731
    Y = lambda v: y + v * u  # noqa: E731
    W = max(1.5, 6 * u)
    P: list[dict] = []
    if name == "document":
        P += [{"k": "poly", "pts": [(X(20), Y(8)), (X(64), Y(8)), (X(82), Y(26)), (X(82), Y(92)), (X(20), Y(92))], "fill": bg, "stroke": color, "w": W},
              {"k": "poly", "pts": [(X(64), Y(8)), (X(64), Y(26)), (X(82), Y(26))], "fill": accent, "stroke": color, "w": W * 0.7}]
        for yy in (42, 56, 70):
            P.append({"k": "line", "pts": [(X(32), Y(yy)), (X(70), Y(yy))], "stroke": color, "w": W * 0.8})
    elif name == "database":
        P += [{"k": "rect", "box": (X(18), Y(20), X(82), Y(80)), "fill": accent, "stroke": None, "w": 0},
              {"k": "ellipse", "box": (X(18), Y(68), X(82), Y(92)), "fill": accent, "stroke": color, "w": W},
              {"k": "rect", "box": (X(18), Y(20), X(82), Y(80)), "fill": accent, "stroke": None, "w": 0},
              {"k": "line", "pts": [(X(18), Y(20)), (X(18), Y(80))], "stroke": color, "w": W},
              {"k": "line", "pts": [(X(82), Y(20)), (X(82), Y(80))], "stroke": color, "w": W},
              {"k": "arc", "box": (X(18), Y(38), X(82), Y(62)), "a0": 0, "a1": 180, "stroke": color, "w": W * 0.7},
              {"k": "ellipse", "box": (X(18), Y(8), X(82), Y(32)), "fill": bg, "stroke": color, "w": W}]
    elif name == "search":
        P += [{"k": "ellipse", "box": (X(12), Y(12), X(66), Y(66)), "fill": bg, "stroke": color, "w": W * 1.2},
              {"k": "line", "pts": [(X(58), Y(58)), (X(88), Y(88))], "stroke": accent, "w": W * 2.2}]
    elif name == "chunks":
        for i, (dx, dy) in enumerate(((10, 52), (30, 31), (50, 10))):
            P.append({"k": "rect", "box": (X(dx), Y(dy), X(dx + 42), Y(dy + 36)), "fill": accent if i == 2 else bg, "stroke": color, "w": W})
    elif name == "vector":
        P += [{"k": "line", "pts": [(X(14), Y(12)), (X(8), Y(12)), (X(8), Y(88)), (X(14), Y(88))], "stroke": color, "w": W},
              {"k": "line", "pts": [(X(86), Y(12)), (X(92), Y(12)), (X(92), Y(88)), (X(86), Y(88))], "stroke": color, "w": W}]
        for i, h in enumerate((55, 30, 70, 45, 62)):
            x0 = 18 + i * 14
            P.append({"k": "rect", "box": (X(x0), Y(84 - h), X(x0 + 10), Y(84)), "fill": accent if i % 2 else color, "stroke": None, "w": 0})
    elif name == "brain":
        P.append({"k": "rect", "box": (X(22), Y(22), X(78), Y(78)), "fill": color, "stroke": None, "w": 0, "r": 10 * u})
        for v in (34, 50, 66):
            for a, b in (((v, 8), (v, 22)), ((v, 78), (v, 92)), ((8, v), (22, v)), ((78, v), (92, v))):
                P.append({"k": "line", "pts": [(X(a[0]), Y(a[1])), (X(b[0]), Y(b[1]))], "stroke": color, "w": W * 0.8})
        P.append({"k": "text", "xy": (X(50), Y(50)), "text": "AI", "size": 26 * u, "fill": bg})
    elif name == "chat":
        P += [{"k": "rect", "box": (X(8), Y(14), X(92), Y(70)), "fill": bg, "stroke": color, "w": W, "r": 14 * u},
              {"k": "poly", "pts": [(X(24), Y(68)), (X(42), Y(68)), (X(20), Y(90))], "fill": bg, "stroke": color, "w": W}]
        for xx in (32, 50, 68):
            P.append({"k": "ellipse", "box": (X(xx - 5), Y(37), X(xx + 5), Y(47)), "fill": accent, "stroke": None, "w": 0})
    elif name == "user":
        P += [{"k": "ellipse", "box": (X(32), Y(8), X(68), Y(44)), "fill": accent, "stroke": color, "w": W},
              {"k": "chord", "box": (X(14), Y(50), X(86), Y(122)), "a0": 180, "a1": 360, "fill": color, "stroke": None, "w": 0}]
    elif name == "check":
        P += [{"k": "ellipse", "box": (X(8), Y(8), X(92), Y(92)), "fill": bg, "stroke": color, "w": W},
              {"k": "line", "pts": [(X(28), Y(52)), (X(44), Y(68)), (X(74), Y(34))], "stroke": accent, "w": W * 1.8}]
    elif name == "warning":
        P += [{"k": "poly", "pts": [(X(50), Y(8)), (X(94), Y(88)), (X(6), Y(88))], "fill": accent, "stroke": color, "w": W},
              {"k": "line", "pts": [(X(50), Y(36)), (X(50), Y(62))], "stroke": color, "w": W * 1.5},
              {"k": "ellipse", "box": (X(46), Y(70), X(54), Y(78)), "fill": color, "stroke": None, "w": 0}]
    elif name == "chart":
        P += [{"k": "line", "pts": [(X(10), Y(8)), (X(10), Y(90)), (X(92), Y(90))], "stroke": color, "w": W}]
        for i, h in enumerate((30, 55, 42, 72)):
            x0 = 20 + i * 18
            P.append({"k": "rect", "box": (X(x0), Y(86 - h), X(x0 + 12), Y(86)), "fill": accent if i == 3 else color, "stroke": None, "w": 0})
    elif name == "gear":
        import math
        for k in range(8):
            a = k * math.pi / 4
            P.append({"k": "line", "pts": [(X(50 + 30 * math.cos(a)), Y(50 + 30 * math.sin(a))),
                                           (X(50 + 44 * math.cos(a)), Y(50 + 44 * math.sin(a)))], "stroke": color, "w": W * 2.2})
        P += [{"k": "ellipse", "box": (X(18), Y(18), X(82), Y(82)), "fill": color, "stroke": None, "w": 0},
              {"k": "ellipse", "box": (X(36), Y(36), X(64), Y(64)), "fill": accent, "stroke": None, "w": 0}]
    elif name == "book":
        P += [{"k": "poly", "pts": [(X(50), Y(22)), (X(90), Y(14)), (X(90), Y(80)), (X(50), Y(88))], "fill": bg, "stroke": color, "w": W},
              {"k": "poly", "pts": [(X(50), Y(22)), (X(10), Y(14)), (X(10), Y(80)), (X(50), Y(88))], "fill": accent, "stroke": color, "w": W}]
    elif name == "bulb":
        P += [{"k": "ellipse", "box": (X(22), Y(6), X(78), Y(62)), "fill": accent, "stroke": color, "w": W},
              {"k": "rect", "box": (X(36), Y(60), X(64), Y(80)), "fill": color, "stroke": None, "w": 0},
              {"k": "line", "pts": [(X(40), Y(88)), (X(60), Y(88))], "stroke": color, "w": W * 1.4}]
    return P
