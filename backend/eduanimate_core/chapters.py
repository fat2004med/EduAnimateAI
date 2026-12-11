"""Chapter organisation: turns extracted blocks into ordered chapters."""
from __future__ import annotations

from collections import Counter

from .utils import merge_refs, truncate

MAX_CHAPTER_WORDS = 1600  # ~10-12 min of narration per chapter after expansion


def _words(blocks: list[dict]) -> int:
    return sum(len(b.get("text", "").split()) for b in blocks)


def detect_chapters(documents: list[dict], max_words: int = MAX_CHAPTER_WORDS) -> list[dict]:
    """documents: list of extraction results (in user order).

    Returns [{"title", "blocks", "source_references", "word_count", "order"}].
    Strategy: pick the heading level that splits the material into a sensible
    number of chapters; fall back to size-based splitting when there are no headings.
    """
    blocks: list[dict] = []
    for d in documents:
        blocks.extend(d.get("blocks", []))
    if not blocks:
        return []

    levels = Counter(b.get("level", 9) for b in blocks if b["type"] == "heading")
    split_level = None
    for lvl in sorted(levels):
        count = levels[lvl]
        if 2 <= count <= 40:
            split_level = lvl
            break
        if count == 1 and len(levels) > 1:
            continue  # probably the document title
    chapters: list[dict] = []
    cur: dict | None = None

    def start(title: str, first_block: dict | None):
        nonlocal cur
        cur = {"title": title, "blocks": [] if first_block is None else [first_block]}
        chapters.append(cur)

    if split_level is not None:
        doc_title = None
        for b in blocks:
            if b["type"] == "heading" and b.get("level", 9) == split_level:
                start(b["text"], None)
                cur["heading_ref"] = b["ref"]
                continue
            if b["type"] == "heading" and b.get("level", 9) < split_level and cur is None:
                doc_title = b["text"]
                continue
            if cur is None:
                start(doc_title or "Introduction", None)
            cur["blocks"].append(b)
        chapters = [c for c in chapters if c["blocks"] or c.get("heading_ref")]
    else:
        start(next((b["text"] for b in blocks if b["type"] == "heading"), "Part 1"), None)
        for b in blocks:
            if b["type"] == "heading" and not cur["blocks"]:
                continue
            cur["blocks"].append(b)

    # split very long chapters into parts at sub-headings / paragraph boundaries
    final: list[dict] = []
    for c in chapters:
        if _words(c["blocks"]) <= max_words:
            final.append(c)
            continue
        part, n = [], 1
        for b in c["blocks"]:
            part.append(b)
            if _words(part) >= max_words and b["type"] != "heading":
                final.append({"title": f"{c['title']} (Part {n})", "blocks": part})
                part, n = [], n + 1
        if part:
            final.append({"title": f"{c['title']} (Part {n})" if n > 1 else c["title"], "blocks": part})

    # merge tiny chapters (e.g. a title-only slide or a "data" slide) into the previous chapter
    merged: list[dict] = []
    for c in final:
        tiny = _words(c["blocks"]) < 15 and not any(b["type"] in ("formula", "table") for b in c["blocks"])
        tiny = tiny or (_words(c["blocks"]) < 15 and len(c["blocks"]) <= 1)
        if tiny and merged:
            merged[-1]["blocks"] = merged[-1]["blocks"] + c["blocks"]
            continue
        merged.append(c)
    if len(merged) >= 2 and _words(merged[0]["blocks"]) < 15:
        first = merged.pop(0)
        merged[0] = {**merged[0], "blocks": first["blocks"] + merged[0]["blocks"]}

    out = []
    for i, c in enumerate(merged):
        refs = [c["heading_ref"]] if c.get("heading_ref") else []
        refs += [b["ref"] for b in c["blocks"]]
        out.append({
            "order": i,
            "title": truncate(c["title"], 120),
            "blocks": c["blocks"],
            "source_references": merge_refs(refs, limit=40),
            "word_count": _words(c["blocks"]),
        })
    return out
