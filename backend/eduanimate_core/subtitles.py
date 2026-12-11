"""SRT subtitle generation synchronised to narration timing."""
from __future__ import annotations

import re

from .utils import split_sentences


def _fmt(t: float) -> str:
    t = max(0.0, t)
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _chunks(sentence: str, max_chars: int = 84) -> list[str]:
    if len(sentence) <= max_chars:
        return [sentence]
    words, out, cur = sentence.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > max_chars:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        out.append(cur)
    return out


def _two_lines(text: str, width: int = 42) -> str:
    if len(text) <= width:
        return text
    mid = len(text) // 2
    left = text.rfind(" ", 0, mid + 8)
    if left <= 0:
        return text
    return text[:left] + "\n" + text[left + 1:]


def section_cues(narration: str, start: float, speech_duration: float) -> list[dict]:
    """Distribute cue timing in proportion to character count over the speech duration."""
    pieces: list[str] = []
    for s in split_sentences(re.sub(r"\s+", " ", narration)):
        pieces.extend(_chunks(s))
    if not pieces:
        return []
    total = sum(len(p) for p in pieces) or 1
    t = start
    cues = []
    for p in pieces:
        d = speech_duration * len(p) / total
        cues.append({"start": t, "end": t + max(0.4, d - 0.05), "text": _two_lines(p)})
        t += d
    return cues


def cues_to_srt(cues: list[dict], offset: float = 0.0, first_index: int = 1) -> str:
    lines = []
    for i, c in enumerate(cues, start=first_index):
        lines += [str(i), f"{_fmt(c['start'] + offset)} --> {_fmt(c['end'] + offset)}", c["text"], ""]
    return "\n".join(lines)


def parse_srt(text: str) -> list[dict]:
    cues = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.strip().splitlines()
        if len(lines) < 2:
            continue
        m = re.match(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)", lines[1] if "-->" in lines[1] else lines[0])
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        st = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        en = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        body = lines[2:] if "-->" in lines[1] else lines[1:]
        cues.append({"start": st, "end": en, "text": "\n".join(body)})
    return cues


def merge_srt_files(parts: list[tuple[str, float]]) -> str:
    """parts: [(srt_text, offset_seconds)] -> merged SRT."""
    all_cues = []
    for text, off in parts:
        for c in parse_srt(text):
            all_cues.append({"start": c["start"] + off, "end": c["end"] + off, "text": c["text"]})
    return cues_to_srt(all_cues)
