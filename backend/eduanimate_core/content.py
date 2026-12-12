"""Rule-based (LLM-free) educational script generator for LOCAL mode.

It never invents facts about the subject. Everything that is not taken from
the uploaded source is marked origin="supplementary" (generic study guidance,
computed worked examples, revision questions) and sections that need a human
or the cloud AI to complete are flagged needs_review=True.
"""
from __future__ import annotations

import re
from collections import Counter

from . import SCHEMA_VERSION
from .formula import analyse_formula, split_formula
from .utils import dedupe_keep_order, estimate_duration, merge_refs, split_sentences, truncate

LANGUAGES = {"en": "English", "ur": "Urdu", "roman_ur": "Roman Urdu", "hi": "Hindi"}

# Connective phrases used by the templates. Body text stays in the language of the source:
# local mode does not translate. Cloud mode (LLM) can generate fully translated scripts.
PHRASES = {
    "en": {
        "welcome": "Welcome to this lesson on {title}.",
        "overview": "In this chapter we will go step by step, starting with the basic idea and then moving to the details.",
        "objectives": "By the end of this chapter, you should be able to:",
        "prereq": "Before we start, it helps to be comfortable with the following:",
        "basic": "Let's start with the basic idea, in simple words.",
        "terms": "Here are the important terms you will meet in this chapter.",
        "def_intro": "Definition of {term}:",
        "formula_intro": "Now let's look at an important formula: {expr}.",
        "formula_why": "This formula connects {lhs} to {rhs_syms}. We use it whenever we know {rhs_syms} and want to find {lhs}.",
        "symbols": "Let's understand what every symbol means.",
        "symbol_line": "{sym} stands for {meaning}.",
        "symbol_missing": "{sym} is used in this formula; its meaning is not stated in the source, so check your notes.",
        "example_intro": "Let's practise with a worked example using simple numbers.",
        "example_given": "Suppose {given}.",
        "example_sub": "Step one: write the formula. Step two: substitute the values: {sub}.",
        "example_result": "Step three: calculate. The answer is {res}.",
        "derivation": "Let's follow the steps from the source one by one.",
        "practical": "Here is an example from the material that shows the idea in practice.",
        "mistakes": "Here are some common mistakes students make, so you can avoid them.",
        "summary": "Let's summarise what we learned in this chapter.",
        "questions": "Now test yourself with these revision questions. Pause the video and try to answer each one.",
        "detail_intro": "Now let's go through {topic} in detail.",
    },
    "roman_ur": {
        "welcome": "{title} ke is sabaq mein khush aamdeed.",
        "overview": "Is chapter mein hum qadam ba qadam chalenge, pehle bunyadi baat aur phir tafseel.",
        "objectives": "Is chapter ke aakhir tak aap yeh kar sakenge:",
        "prereq": "Shuru karne se pehle in cheezon ka pata hona madadgar hai:",
        "basic": "Chaliye bunyadi baat aasan alfaaz mein samajhte hain.",
        "terms": "Yeh is chapter ki aham istelahat hain.",
        "def_intro": "{term} ki tareef:",
        "formula_intro": "Ab ek aham formula dekhte hain: {expr}.",
        "formula_why": "Yeh formula {lhs} ko {rhs_syms} se jorta hai. Jab {rhs_syms} maloom hon aur {lhs} nikalna ho to yeh istemal hota hai.",
        "symbols": "Ab har symbol ka matlab samajhte hain.",
        "symbol_line": "{sym} ka matlab hai {meaning}.",
        "symbol_missing": "{sym} is formula mein istemal hua hai; source mein iska matlab nahi likha, apne notes check karein.",
        "example_intro": "Ab aasan numbers ke saath ek misaal hal karte hain.",
        "example_given": "Farz karein {given}.",
        "example_sub": "Pehla qadam: formula likhein. Doosra qadam: values rakhein: {sub}.",
        "example_result": "Teesra qadam: hisaab lagayen. Jawab hai {res}.",
        "derivation": "Source ke steps ek ek kar ke dekhte hain.",
        "practical": "Yeh material se ek misaal hai jo is khayal ko amal mein dikhati hai.",
        "mistakes": "Yeh kuch aam ghaltiyan hain jo students karte hain.",
        "summary": "Chaliye is chapter ka khulasa karte hain.",
        "questions": "Ab in sawalaat se apna imtihan lein. Video rokein aur har sawal ka jawab dene ki koshish karein.",
        "detail_intro": "Ab {topic} ko tafseel se dekhte hain.",
    },
    "ur": {
        "welcome": "{title} کے اس سبق میں خوش آمدید۔",
        "overview": "اس باب میں ہم قدم بہ قدم چلیں گے، پہلے بنیادی بات اور پھر تفصیل۔",
        "objectives": "اس باب کے آخر تک آپ یہ کر سکیں گے:",
        "prereq": "شروع کرنے سے پہلے ان چیزوں کا علم مددگار ہے:",
        "basic": "آئیے بنیادی بات آسان الفاظ میں سمجھتے ہیں۔",
        "terms": "یہ اس باب کی اہم اصطلاحات ہیں۔",
        "def_intro": "{term} کی تعریف:",
        "formula_intro": "اب ایک اہم فارمولا دیکھتے ہیں: {expr}۔",
        "formula_why": "یہ فارمولا {lhs} کو {rhs_syms} سے جوڑتا ہے۔",
        "symbols": "اب ہر علامت کا مطلب سمجھتے ہیں۔",
        "symbol_line": "{sym} کا مطلب ہے {meaning}۔",
        "symbol_missing": "{sym} اس فارمولے میں استعمال ہوا ہے؛ ماخذ میں اس کا مطلب درج نہیں۔",
        "example_intro": "اب آسان اعداد کے ساتھ ایک مثال حل کرتے ہیں۔",
        "example_given": "فرض کریں {given}۔",
        "example_sub": "پہلا قدم: فارمولا لکھیں۔ دوسرا قدم: قیمتیں رکھیں: {sub}۔",
        "example_result": "تیسرا قدم: حساب لگائیں۔ جواب ہے {res}۔",
        "derivation": "ماخذ کے مراحل ایک ایک کر کے دیکھتے ہیں۔",
        "practical": "یہ مواد سے ایک مثال ہے۔",
        "mistakes": "یہ کچھ عام غلطیاں ہیں جو طلبہ کرتے ہیں۔",
        "summary": "آئیے اس باب کا خلاصہ کرتے ہیں۔",
        "questions": "اب ان سوالات سے اپنا امتحان لیں۔",
        "detail_intro": "اب {topic} کو تفصیل سے دیکھتے ہیں۔",
    },
    "hi": {
        "welcome": "{title} के इस पाठ में आपका स्वागत है।",
        "overview": "इस अध्याय में हम कदम दर कदम चलेंगे, पहले मूल बात और फिर विस्तार।",
        "objectives": "इस अध्याय के अंत तक आप यह कर पाएँगे:",
        "prereq": "शुरू करने से पहले इन बातों की जानकारी मददगार है:",
        "basic": "आइए मूल बात सरल शब्दों में समझें।",
        "terms": "ये इस अध्याय के महत्वपूर्ण शब्द हैं।",
        "def_intro": "{term} की परिभाषा:",
        "formula_intro": "अब एक महत्वपूर्ण सूत्र देखते हैं: {expr}।",
        "formula_why": "यह सूत्र {lhs} को {rhs_syms} से जोड़ता है।",
        "symbols": "अब हर चिह्न का अर्थ समझते हैं।",
        "symbol_line": "{sym} का अर्थ है {meaning}।",
        "symbol_missing": "{sym} इस सूत्र में है; स्रोत में इसका अर्थ नहीं दिया गया।",
        "example_intro": "अब आसान संख्याओं के साथ एक उदाहरण हल करते हैं।",
        "example_given": "मान लीजिए {given}।",
        "example_sub": "पहला कदम: सूत्र लिखें। दूसरा कदम: मान रखें: {sub}।",
        "example_result": "तीसरा कदम: गणना करें। उत्तर है {res}।",
        "derivation": "स्रोत के चरण एक-एक करके देखते हैं।",
        "practical": "यह सामग्री से एक उदाहरण है।",
        "mistakes": "ये कुछ आम गलतियाँ हैं जो छात्र करते हैं।",
        "summary": "आइए इस अध्याय का सारांश करें।",
        "questions": "अब इन प्रश्नों से स्वयं को जाँचें।",
        "detail_intro": "अब {topic} को विस्तार से देखते हैं।",
    },
}

_DEF_PATTERNS = [
    re.compile(r"^(?:An?\s+|The\s+)?(?P<term>[A-Z][\w'\- ]{1,40}?)\s+(?:is|are)\s+(?:defined as|called|known as)?\s*(?P<def>(?:an?|the)\s.+)$"),
    re.compile(r"^(?:An?\s+|The\s+)?(?P<term>[A-Za-z][\w'\- ]{1,40}?)\s+(?:refers to|means|is defined as|can be defined as|describes)\s+(?P<def>.+)$"),
    re.compile(r"^(?:Definition\s*[:\-]\s*)(?P<term>[A-Za-z][\w'\- ]{1,40}?)\s*(?:is|:|-)\s*(?P<def>.+)$", re.I),
    re.compile(r"^(?P<term>[A-Z][\w'\- ]{1,30}?)\s*:\s+(?P<def>[A-Za-z].{15,})$"),
]
_EXAMPLE_RE = re.compile(r"\b(for example|for instance|e\.g\.|example\s*\d*\s*[:.]|suppose|imagine|consider)\b", re.I)
_STEP_RE = re.compile(r"^(?:step\s*\d+|first(?:ly)?|second(?:ly)?|then|next|finally)\b", re.I)
_PRONOUNS = {"it", "this", "that", "these", "they", "there", "he", "she", "we", "you", "which", "what", "one", "each"}


def _extract_definitions(blocks: list[dict]) -> list[dict]:
    defs: list[dict] = []
    for b in blocks:
        if b["type"] not in ("paragraph", "list_item"):
            continue
        for sent in split_sentences(b["text"])[:6]:
            for pat in _DEF_PATTERNS:
                m = pat.match(sent.strip())
                if not m:
                    continue
                term = m.group("term").strip(" -:")
                if _STEP_RE.match(term) or re.match(r"^(step|note|example|answer|question|chapter|figure|table)\b", term, re.I):
                    continue
                if term.lower() in _PRONOUNS or term.split()[0].lower() in _PRONOUNS or len(term.split()) > 5:
                    continue
                if any(d["term"].lower() == term.lower() for d in defs):
                    continue
                defs.append({"term": term, "definition": sent.strip(), "ref": b["ref"]})
                break
    return defs[:8]


def _keywords(blocks: list[dict], defs: list[dict]) -> list[str]:
    kws = [d["term"] for d in defs]
    bold = Counter()
    for b in blocks:
        for k in b.get("keywords", []) or []:
            k = k.strip(" .,:;")
            if 2 < len(k) < 40 and not is_number(k):
                bold[k] += 1
    kws += [k for k, _ in bold.most_common(10)]
    return dedupe_keep_order(kws)[:10]


def is_number(s: str) -> bool:
    try:
        float(s.replace(",", ""))
        return True
    except ValueError:
        return False


def _display(sentence: str, n: int = 200) -> str:
    """A complete line for the screen (no half sentences); only very long sentences are shortened."""
    return truncate(sentence.strip(), n)


def _lc_article(term: str) -> str:
    return re.sub(r"^(A|An|The)\s", lambda m: m.group(1).lower() + " ", term)


def _key_phrase(sentence: str, n: int = 70) -> str:
    s = re.sub(r"^(however|therefore|thus|so|also|in addition|moreover|for example),?\s+", "", sentence.strip(), flags=re.I)
    s = re.split(r"[;:]|, (?:which|that|and|but|because)\b", s)[0]
    return truncate(s.rstrip("."), n)


def simplify_text(text: str, max_words: int = 22) -> str:
    """Rule-based simplification: split long sentences at natural joints."""
    out = []
    for sent in split_sentences(text):
        words = sent.split()
        if len(words) <= max_words:
            out.append(sent)
            continue
        parts = re.split(r";\s+|,\s+(?=(?:which|and|but|because|so|while|whereas)\b)", sent)
        for p in parts:
            p = p.strip().rstrip(",")
            if not p:
                continue
            p = re.sub(r"^(?:which|and|but|so|while|whereas)\s+", "", p)
            p = re.sub(r"^because\s+", "This is because ", p)
            p = p[0].upper() + p[1:]
            if not p.endswith((".", "!", "?")):
                p += "."
            out.append(p)
    return " ".join(out)


def _P(lang: str) -> dict:
    return PHRASES.get(lang, PHRASES["en"])


class _Builder:
    def __init__(self, chapter_id: str, wpm: int):
        self.chapter_id = chapter_id
        self.wpm = wpm
        self.sections: list[dict] = []

    def add(self, kind: str, title: str, narration: str, on_screen: list[str], template: str,
            refs: list[dict], origin: str = "source", params: dict | None = None,
            formula: dict | None = None, needs_review: bool = False, scene: str = "") -> dict:
        sid = f"{self.chapter_id}_s{len(self.sections) + 1:02d}"
        sec = {
            "section_id": sid, "kind": kind, "title": title, "narration": narration.strip(),
            "scene_description": scene or f"{template.replace('_', ' ')} scene: {title}",
            "on_screen_text": [truncate(t, 90) for t in on_screen if t and t.strip()][:7],
            "animation_instructions": {"template": template, "params": params or {}},
            "source_references": merge_refs(refs, limit=8),
            "estimated_duration": estimate_duration(narration, self.wpm),
            "origin": origin, "needs_review": needs_review,
        }
        if formula:
            sec["formula_data"] = formula
        self.sections.append(sec)
        return sec


def _pick_visual(text: str, blocks: list[dict]) -> tuple[str, dict]:
    low = text.lower()
    if re.search(r"neural network|neuron|perceptron|hidden layer", low):
        return "neural_network", {}
    if re.search(r"\b(array|list|stack|queue|index)\b", low) and re.search(r"\b(element|index|data structure)\b", low):
        return "array", {}
    if any(b["type"] == "table" for b in blocks):
        tbl = next(b for b in blocks if b["type"] == "table")
        series = _numeric_series(tbl.get("rows", []))
        if series:
            return "bar_chart", {"series": series}
    steps = [b for b in blocks if b["type"] == "list_item" and _STEP_RE.match(b["text"])]
    if len(steps) >= 3 or re.search(r"\b(algorithm|process|procedure|cycle|flow)\b", low):
        return "flowchart", {}
    return "bullets", {}


def _numeric_series(rows: list[list[str]]) -> list[dict] | None:
    if len(rows) < 3:
        return None
    header, body = rows[0], rows[1:]
    for col in range(1, len(header)):
        vals = []
        for r in body:
            if col < len(r) and is_number(re.sub(r"[^\d.\-]", "", r[col]) or "x"):
                vals.append({"label": truncate(r[0], 14), "value": float(re.sub(r"[^\d.\-]", "", r[col]))})
        if len(vals) >= 2 and len(vals) == len(body):
            return {"title": f"{header[col]} by {header[0]}", "items": vals[:8]}  # type: ignore[return-value]
    return None


def generate_chapter_script(project_id: str, chapter: dict, chapter_id: str, language: str = "en",
                            previous_titles: list[str] | None = None, wpm: int = 140) -> dict:
    P = _P(language)
    blocks = chapter.get("blocks", [])
    title = chapter.get("title", "Chapter")
    all_text = " ".join(b.get("text", "") for b in blocks)
    chap_refs = chapter.get("source_references") or [b["ref"] for b in blocks]
    B = _Builder(chapter_id, wpm)
    notes: list[str] = []

    paragraphs = [b for b in blocks if b["type"] == "paragraph"]
    list_items = [b for b in blocks if b["type"] == "list_item"]
    formulas_blocks = [b for b in blocks if b["type"] == "formula"]
    subheads = [b for b in blocks if b["type"] == "heading"]
    defs = _extract_definitions(blocks)
    keywords = _keywords(blocks, defs)
    first_sents = [split_sentences(p["text"])[0] for p in paragraphs if split_sentences(p["text"])]

    # inline formulas inside paragraphs ("... is given by v = d / t, where ...")
    inline_formulas = []
    for p in paragraphs:
        for m in re.finditer(r"(?<![\w])([A-Za-zΔ∆θλμσρ][\w]{0,3}\s*=\s*[^,;.]{1,50}?)(?=,|;|\.\s|\.$| where|$)", p["text"]):
            expr = m.group(1).strip()
            if split_formula(expr) and re.search(r"[A-Za-z]", expr.split("=")[1]) and len(expr) < 50:
                inline_formulas.append({"type": "formula", "text": expr, "ref": p["ref"]})
    seen_f, formula_items = set(), []
    for fb in formulas_blocks + inline_formulas:
        key = re.sub(r"\s", "", fb["text"])
        if key not in seen_f:
            seen_f.add(key)
            formula_items.append(fb)
    formula_items = formula_items[:4]

    # 1. Introduction (classroom cartoon)
    intro_src = first_sents[0] if first_sents else ""
    intro = f"{P['welcome'].format(title=title)} {P['overview']}"
    if intro_src:
        intro += f" {intro_src}"
    B.add("introduction", title, intro, [title] + ([_key_phrase(intro_src, 90)] if intro_src else []), "classroom",
          chap_refs[:2], origin="mixed",
          params={"speech": truncate(P["welcome"].format(title=title), 60), "board": title},
          scene="Teacher character greets the class; chapter title written on the board.")

    # 2. Learning objectives (supplementary, derived from detected structure)
    objectives = []
    for d in defs[:3]:
        objectives.append(f"Explain what {_lc_article(d['term'])} means")
    for f in formula_items[:2]:
        parts = split_formula(f["text"])
        if parts:
            objectives.append(f"Use the formula {f['text'].strip()} to find {parts[0]}")
    for h in subheads[:3]:
        objectives.append(f"Describe {h['text'].rstrip('.').lower() if not h['text'].isupper() else h['text'].title()}")
    if not objectives:
        objectives = [f"Understand the main ideas of {title}", "Recall the key points from the summary"]
    objectives = dedupe_keep_order(objectives)[:5]
    B.add("objectives", "Learning objectives",
          P["objectives"] + " " + " ".join(f"{i + 1}) {o}." for i, o in enumerate(objectives)),
          objectives, "bullets", chap_refs[:3], origin="supplementary",
          params={"heading": "Learning objectives", "icon": "target"})

    # 3. Prerequisites (supplementary)
    prereqs = []
    if previous_titles:
        prereqs += [f"Chapter: {t}" for t in previous_titles[-2:]]
    if formula_items:
        prereqs.append("Basic algebra: substituting numbers into a formula")
        prereqs.append("Units of measurement used in this topic")
    if prereqs:
        B.add("prerequisites", "Before we begin", P["prereq"] + " " + "; ".join(prereqs) + ".",
              prereqs, "classroom", [], origin="supplementary",
              params={"speech": "Quick check before we start!", "board": "Prerequisites"})

    # 4. Basic explanation (simplified source sentences)
    basic_src = first_sents[:3] if first_sents else [truncate(all_text, 300)]
    basic_refs = [p["ref"] for p in paragraphs[:3]]
    if any(basic_src):
        B.add("basic_explanation", "The basic idea", P["basic"] + " " + simplify_text(" ".join(basic_src)),
              [_display(s) for s in basic_src], "bullets", basic_refs, origin="mixed",
              params={"heading": "The basic idea", "style": "whiteboard"})

    # 5. Terminology & definitions
    if keywords:
        B.add("terminology", "Key terms", P["terms"] + " " + ", ".join(keywords) + ".", keywords[:7],
              "concept_map", [d["ref"] for d in defs] or chap_refs[:2], origin="source",
              params={"heading": "Key terms", "center": title.split(":")[-1].strip()})
    for d in defs[:5]:
        B.add("definition", d["term"], f"{P['def_intro'].format(term=d['term'])} {d['definition']}",
              [d["term"], truncate(d["definition"], 160)], "definition", [d["ref"]], origin="source",
              params={"term": d["term"], "definition": truncate(d["definition"], 200)})

    # 6. Detailed explanation: source paragraphs grouped by sub-heading, max ~170 words each
    groups: list[dict] = []
    cur = {"heading": title, "blocks": []}
    for b in blocks:
        if b["type"] == "heading":
            if cur["blocks"]:
                groups.append(cur)
            cur = {"heading": b["text"], "blocks": []}
        elif b["type"] in ("paragraph", "list_item", "table"):
            cur["blocks"].append(b)
    if cur["blocks"]:
        groups.append(cur)
    for g in groups:
        chunk: list[dict] = []
        words = 0
        part = 0

        def emit(chunk_blocks: list[dict]):
            nonlocal part
            part += 1
            text = " ".join(b["text"] for b in chunk_blocks if b["type"] != "table")
            if not text.strip():
                return
            tmpl, params = _pick_visual(text, chunk_blocks)
            heading = g["heading"] if part == 1 else f"{g['heading']} (cont.)"
            params.setdefault("heading", truncate(heading, 60))
            bullets = [_display(b["text"]) for b in chunk_blocks if b["type"] == "list_item"] or \
                      [_display(s) for s in split_sentences(text)[:5]]
            if tmpl == "flowchart":
                raw = [b["text"] for b in chunk_blocks if b["type"] == "list_item"] or split_sentences(text)
                params["steps"] = [truncate(re.sub(r"^(?:step\s*\d+|\d+)\s*[:.)\-]\s*", "", x, flags=re.I), 110) for x in raw[:6]]
            narration = (P["detail_intro"].format(topic=g["heading"]) + " " if part == 1 else "") + text
            B.add("detailed_explanation", heading, narration, bullets, tmpl,
                  [b["ref"] for b in chunk_blocks], origin="source", params=params)

        for b in g["blocks"]:
            w = len(b.get("text", "").split())
            if chunk and words + w > 170:
                emit(chunk)
                chunk, words = [], 0
            chunk.append(b)
            words += w
        if chunk:
            emit(chunk)

    # 7. Formulas, symbols, derivation, worked examples
    for fb in formula_items:
        fd = analyse_formula(fb["text"], all_text)
        lhs = fd.get("lhs", fb["text"])
        rhs_syms = [s["symbol"] for s in fd.get("symbols", []) if s["symbol"] != lhs]
        narr = P["formula_intro"].format(expr=fb["text"].strip())
        if fd.get("lhs") and rhs_syms:
            narr += " " + P["formula_why"].format(lhs=lhs, rhs_syms=", ".join(rhs_syms))
        missing = [s for s in fd.get("symbols", []) if not s["meaning"]]
        sym_lines = []
        for s in fd.get("symbols", []):
            sym_lines.append(P["symbol_line"].format(sym=s["symbol"], meaning=s["meaning"]) if s["meaning"]
                             else P["symbol_missing"].format(sym=s["symbol"]))
        narr += " " + P["symbols"] + " " + " ".join(sym_lines)
        B.add("formula", f"Formula: {fb['text'].strip()}", narr,
              [fb["text"].strip()] + [f"{s['symbol']} = {s['meaning'] or '?'}" for s in fd.get("symbols", [])],
              "formula", [fb["ref"]], origin="mixed" if fd.get("lhs") else "source", formula=fd,
              needs_review=bool(missing),
              params={"expression": fb["text"].strip(), "symbols": fd.get("symbols", [])})
        ex = fd.get("example")
        if ex:
            given = ", ".join(f"{k} = {v}" for k, v in ex["given"].items())
            narr = " ".join([P["example_intro"], P["example_given"].format(given=given),
                             P["example_sub"].format(sub=ex["substituted"]), P["example_result"].format(res=ex["result"])])
            B.add("worked_example", f"Worked example: {lhs}", narr,
                  [fb["text"].strip(), f"Given: {given}", ex["substituted"], ex["result"]], "worked_example",
                  [fb["ref"]], origin="supplementary", formula=fd, needs_review=False,
                  params={"steps": [fb["text"].strip(), f"Given: {given}", ex["substituted"], ex["result"]]},
                  scene="Step-by-step substitution written on the board; final answer highlighted.")
    if len(formulas_blocks) >= 2:
        steps = [f["text"].strip() for f in formulas_blocks[:6]]
        B.add("derivation", "Step by step", P["derivation"] + " " + " ".join(f"Step {i + 1}: {s}." for i, s in enumerate(steps)),
              steps, "flowchart", [f["ref"] for f in formulas_blocks[:6]], origin="source",
              params={"steps": steps, "heading": "Step by step", "vertical": True})
    elif formula_items:
        notes.append("No multi-step derivation found in the source. Use Cloud AI mode or the editor to add one.")

    # 8. Practical examples from the source
    examples = []
    for b in paragraphs + list_items:
        for s in split_sentences(b["text"]):
            if _EXAMPLE_RE.search(s):
                examples.append((s, b["ref"]))
    for s, ref in examples[:2]:
        B.add("practical_example", "Example", P["practical"] + " " + s, [_display(s, 160)], "classroom",
              [ref], origin="source", params={"speech": "Here's an example!", "board": _key_phrase(s, 60)})

    # 9. Common mistakes (generic, supplementary, triggered by content)
    mistakes = []
    if formula_items:
        mistakes.append("Mixing up units — always convert values to the same units before using a formula")
        mistakes.append("Substituting a value for the wrong symbol — write down what each symbol means first")
        mistakes.append("Ignoring the order of operations (brackets, powers, then multiply/divide, then add/subtract)")
    if len(defs) >= 2:
        mistakes.append(f"Confusing similar terms such as {defs[0]['term']} and {defs[1]['term']}")
    if any(_STEP_RE.match(b["text"]) for b in list_items):
        mistakes.append("Skipping steps in a process — follow the steps in order")
    if mistakes:
        B.add("common_mistakes", "Common mistakes", P["mistakes"] + " " + ". ".join(mistakes) + ".",
              [truncate(m, 70) for m in mistakes], "classroom", [], origin="supplementary",
              params={"speech": "Watch out for these!", "board": "Common mistakes", "items": [truncate(m, 50) for m in mistakes]})

    # 10. Summary
    summary_sents = first_sents[:5] or [title]
    summary_pts = [_display(s, 150) for s in summary_sents]
    B.add("summary", "Summary", P["summary"] + " " + " ".join(s.rstrip(".") + "." for s in summary_sents),
          summary_pts, "summary", chap_refs[:5], origin="source")

    # 11. Revision questions
    qs = [f"What is {_lc_article(d['term'])}?" for d in defs[:3]]
    for fb in formula_items[:2]:
        fd = analyse_formula(fb["text"], all_text)
        qs.append(f"What does each symbol in {fb['text'].strip()} represent?")
        if fd.get("example"):
            vals = {k: str(float(v) * 2).rstrip("0").rstrip(".") for k, v in fd["example"]["given"].items()}
            ex2 = None
            try:
                from .formula import worked_example
                ex2 = worked_example(fd["lhs"], fd["rhs"], {k: float(v) for k, v in vals.items()})
            except Exception:  # noqa: BLE001
                ex2 = None
            if ex2:
                qs.append(f"If {', '.join(f'{k} = {v}' for k, v in vals.items())}, find {fd['lhs']}. (Answer: {ex2['result']})")
    for h in subheads[:2]:
        qs.append(f"Explain {h['text'].rstrip('.')} in your own words.")
    if not qs:
        qs = [f"What are the main ideas of {title}?", "Which part of this chapter did you find hardest, and why?"]
    qs = dedupe_keep_order(qs)[:6]
    B.add("revision_questions", "Revision questions", P["questions"] + " " + " ".join(f"Question {i + 1}: {q}" for i, q in enumerate(qs)),
          qs, "quiz", chap_refs[:3], origin="supplementary", params={"questions": qs})

    if not defs:
        notes.append("No explicit definitions were detected; consider adding definitions in the editor.")
    return {
        "schema_version": SCHEMA_VERSION,
        "project_id": project_id,
        "chapter_id": chapter_id,
        "chapter_title": title,
        "language": language,
        "generator": "local-rules-1.0",
        "status": "draft",
        "sections": B.sections,
        "notes": notes,
    }


# ---------------------------------------------------------------- editor helpers
def rewrite_simple(section: dict) -> dict:
    s = dict(section)
    s["narration"] = simplify_text(s["narration"], max_words=16)
    s["estimated_duration"] = estimate_duration(s["narration"])
    s["origin"] = "mixed" if s.get("origin") == "source" else s.get("origin", "mixed")
    return s


def make_example_section(chapter_id: str, existing_ids: list[str], formula: str | None = None, context: str = "") -> dict:
    n = len(existing_ids) + 1
    sid = f"{chapter_id}_s{n:02d}"
    while sid in existing_ids:
        n += 1
        sid = f"{chapter_id}_s{n:02d}"
    if formula:
        fd = analyse_formula(formula, context)
        ex = fd.get("example")
        if ex:
            given = ", ".join(f"{k} = {v}" for k, v in ex["given"].items())
            narr = f"Let's practise. Suppose {given}. Substitute into the formula: {ex['substituted']}. The answer is {ex['result']}."
            return {"section_id": sid, "kind": "worked_example", "title": "Worked example", "narration": narr,
                    "on_screen_text": [formula, f"Given: {given}", ex["substituted"], ex["result"]],
                    "animation_instructions": {"template": "worked_example", "params": {"steps": [formula, f"Given: {given}", ex["substituted"], ex["result"]]}},
                    "formula_data": fd, "source_references": [], "estimated_duration": estimate_duration(narr),
                    "origin": "supplementary", "needs_review": False, "scene_description": "Worked example"}
    narr = "Here is an example. Replace this text with an example that fits your topic."
    return {"section_id": sid, "kind": "practical_example", "title": "Example", "narration": narr,
            "on_screen_text": ["Example"], "animation_instructions": {"template": "classroom", "params": {"speech": "Example time!", "board": "Example"}},
            "source_references": [], "estimated_duration": estimate_duration(narr), "origin": "supplementary",
            "needs_review": True, "scene_description": "Teacher presents an example"}
