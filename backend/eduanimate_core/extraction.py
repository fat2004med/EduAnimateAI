"""Document extraction for PDF, DOCX, PPTX and TXT.

Produces a list of *blocks*, each carrying a source reference:

    {"type": "heading"|"paragraph"|"list_item"|"table"|"formula",
     "text": str, "level": int (headings), "rows": [[...]] (tables),
     "ref": {"document": name, "page"|"slide"|"line"|"paragraph": n},
     "keywords": [bold/emphasised words]}

Uploaded files are only ever *parsed*; they are never executed.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from collections import Counter
from pathlib import Path

from .utils import clean_text, sha256_file

SUPPORTED_TYPES = {".pdf": "pdf", ".docx": "docx", ".pptx": "pptx", ".txt": "txt"}
DEFAULT_MAX_MB = 50

_MATH_CHARS = set("=∑∫√≤≥±×÷πθλμσΔ∆∂αβγδεωΩ^²³≈≠∞→")
_FUNC_WORDS = {"sin", "cos", "tan", "log", "ln", "exp", "sqrt", "max", "min"}
_BULLET_RE = re.compile(r"^\s*(?:[•●▪■◦\-–*]|\(?\d{1,2}[.)]|\(?[a-hA-H][.)])\s+")
_PAGE_NUM_RE = re.compile(r"^\s*(?:page\s*)?\d{1,4}\s*(?:of\s*\d{1,4})?\s*$", re.I)


class ExtractionError(Exception):
    pass


# ---------------------------------------------------------------- validation
def validate_upload(path: str | os.PathLike, original_name: str, max_mb: int = DEFAULT_MAX_MB) -> str:
    """Return the canonical file type or raise ExtractionError."""
    ext = Path(original_name).suffix.lower()
    if ext not in SUPPORTED_TYPES:
        raise ExtractionError(f"Unsupported file type '{ext}'. Use PDF, DOCX, PPTX or TXT.")
    size = os.path.getsize(path)
    if size == 0:
        raise ExtractionError("The file is empty.")
    if size > max_mb * 1024 * 1024:
        raise ExtractionError(f"File is {size / 1e6:.1f} MB; the limit is {max_mb} MB.")
    with open(path, "rb") as f:
        head = f.read(8)
    kind = SUPPORTED_TYPES[ext]
    if kind == "pdf" and not head.startswith(b"%PDF"):
        raise ExtractionError("File has a .pdf extension but is not a valid PDF.")
    if kind in ("docx", "pptx"):
        if not head.startswith(b"PK"):
            raise ExtractionError(f"File has a .{kind} extension but is not a valid Office document.")
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
                if any(n.lower().endswith(("vbaproject.bin",)) for n in names):
                    raise ExtractionError("Macro-enabled documents are not accepted.")
                needed = "word/document.xml" if kind == "docx" else "ppt/presentation.xml"
                if needed not in names:
                    raise ExtractionError(f"Not a valid .{kind} file (missing {needed}).")
        except zipfile.BadZipFile as e:
            raise ExtractionError(f"Corrupted .{kind} file: {e}") from e
    if kind == "txt":
        with open(path, "rb") as f:
            sample = f.read(4096)
        if b"\x00" in sample:
            raise ExtractionError("The .txt file appears to be binary.")
    return kind


def is_formula(text: str) -> bool:
    t = text.strip()
    if not t or len(t) > 140:
        return False
    if sum(ch in _MATH_CHARS for ch in t) == 0:
        return False
    if "=" in t:
        lhs, _, rhs = t.partition("=")
        words = re.findall(r"[A-Za-z]{4,}", t)
        long_words = [w for w in words if w.lower() not in _FUNC_WORDS]
        return bool(lhs.strip()) and bool(rhs.strip()) and len(long_words) <= 3 and len(lhs.strip()) <= 30
    return len(re.findall(r"[A-Za-z]{4,}", t)) <= 2 and len(t) <= 60


def _classify_line(text: str) -> str:
    if _BULLET_RE.match(text):
        return "list_item"
    if is_formula(text):
        return "formula"
    return "paragraph"


def _strip_bullet(text: str) -> str:
    return _BULLET_RE.sub("", text, count=1).strip()


# ---------------------------------------------------------------- PDF
def _tesseract_available() -> str | None:
    exe = shutil.which("tesseract")
    if exe:
        return exe
    for cand in (r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
        if os.path.exists(cand):
            return cand
    return None


def _ocr_page(page, lang: str = "eng") -> str:
    exe = _tesseract_available()
    if not exe:
        raise ExtractionError("Tesseract OCR is not installed")
    pix = page.get_pixmap(dpi=200)
    with tempfile.TemporaryDirectory() as td:
        img = os.path.join(td, "page.png")
        pix.save(img)
        res = subprocess.run([exe, img, "stdout", "-l", lang], capture_output=True, timeout=180)
        if res.returncode != 0:
            raise ExtractionError(res.stderr.decode("utf-8", "replace")[:300])
        return res.stdout.decode("utf-8", "replace")


def extract_pdf(path: str, doc_name: str, ocr: bool = False, ocr_lang: str = "eng") -> dict:
    try:
        import pymupdf  # type: ignore
    except ImportError:  # older PyMuPDF
        import fitz as pymupdf  # type: ignore

    blocks: list[dict] = []
    failed_pages: list[dict] = []
    ocr_pages: list[int] = []
    try:
        doc = pymupdf.open(path)
    except Exception as e:  # noqa: BLE001
        raise ExtractionError(f"Could not open PDF: {e}") from e
    if doc.needs_pass:
        raise ExtractionError("The PDF is password protected.")

    # pass 1: collect lines with font info, find body font size and repeated header/footer lines
    pages_lines: list[list[dict]] = []
    size_counter: Counter = Counter()
    line_pages: Counter = Counter()
    for pno in range(doc.page_count):
        page = doc[pno]
        lines: list[dict] = []
        try:
            d = page.get_text("dict")
        except Exception as e:  # noqa: BLE001
            failed_pages.append({"page": pno + 1, "reason": f"text layer error: {e}"})
            pages_lines.append([])
            continue
        table_rects = []
        try:
            tabs = page.find_tables()
            for t in tabs.tables:
                rows = [[clean_text(c or "") for c in r] for r in t.extract()]
                rows = [r for r in rows if any(r)]
                if len(rows) >= 2:
                    table_rects.append(pymupdf.Rect(t.bbox))
                    lines.append({"table": rows, "y": t.bbox[1]})
        except Exception:  # noqa: BLE001 - table finder is best-effort
            pass
        for b in d.get("blocks", []):
            if b.get("type") != 0:
                continue
            for ln in b.get("lines", []):
                spans = [s for s in ln.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                bbox = pymupdf.Rect(ln["bbox"])
                if any(r.intersects(bbox) for r in table_rects):
                    continue
                text = "".join(s["text"] for s in spans)
                size = max(s["size"] for s in spans)
                bold = all(("Bold" in s.get("font", "")) or (s.get("flags", 0) & 16) for s in spans)
                bold_words = [s["text"].strip() for s in spans if (("Bold" in s.get("font", "")) or (s.get("flags", 0) & 16)) and len(s["text"].strip()) > 2]
                lines.append({"text": text, "size": round(size, 1), "bold": bold, "bold_words": bold_words, "y": ln["bbox"][1], "block": id(b)})
                size_counter[round(size, 1)] += len(text)
                line_pages[text.strip().lower()] += 1
        lines.sort(key=lambda l: l["y"])
        pages_lines.append(lines)

        has_text = any("text" in l for l in lines)
        if not has_text:
            has_images = bool(page.get_images())
            if ocr:
                try:
                    txt = _ocr_page(page, ocr_lang)
                    ocr_pages.append(pno + 1)
                    pages_lines[-1] = [{"text": t, "size": 0, "bold": False, "bold_words": [], "y": i, "block": i, "ocr": True}
                                       for i, t in enumerate(txt.splitlines()) if t.strip()]
                    if not pages_lines[-1]:
                        failed_pages.append({"page": pno + 1, "reason": "OCR found no text"})
                except Exception as e:  # noqa: BLE001
                    failed_pages.append({"page": pno + 1, "reason": f"scanned page; OCR failed: {e}"})
            else:
                reason = "scanned/image-only page; enable OCR (Tesseract) to extract" if has_images else "page has no text"
                failed_pages.append({"page": pno + 1, "reason": reason})

    body_size = size_counter.most_common(1)[0][0] if size_counter else 11.0
    n_pages = max(1, doc.page_count)
    repeated = {t for t, c in line_pages.items() if n_pages >= 3 and c >= max(3, int(n_pages * 0.5)) and len(t) < 80}

    for pno, lines in enumerate(pages_lines):
        page_no = pno + 1
        para: list[str] = []
        para_kw: list[str] = []
        last_block = None

        def flush():
            nonlocal para, para_kw
            if para:
                text = clean_text(" ".join(para))
                if text:
                    blocks.append({"type": _classify_line(text) if len(text) < 140 else "paragraph",
                                   "text": _strip_bullet(text) if _BULLET_RE.match(text) else text,
                                   "ref": {"document": doc_name, "page": page_no}, "keywords": para_kw[:10]})
            para, para_kw = [], []

        for ln in lines:
            if "table" in ln:
                flush()
                blocks.append({"type": "table", "rows": ln["table"], "text": " | ".join(" ".join(r) for r in ln["table"][:3]),
                               "ref": {"document": doc_name, "page": page_no}})
                continue
            text = ln["text"].strip()
            if text.lower() in repeated or _PAGE_NUM_RE.match(text):
                continue
            is_heading = (not ln.get("ocr")) and len(text) < 120 and not is_formula(text) and not _BULLET_RE.match(text) and (
                ln["size"] >= body_size + 1.5 or (ln["bold"] and ln["size"] >= body_size and len(text) < 80 and not text.endswith(".")))
            if ln.get("ocr") and len(text) < 60 and (text.isupper() or re.match(r"^(chapter|unit|section)\s+\d+", text, re.I)):
                is_heading = True
            if is_heading:
                flush()
                level = 1 if ln["size"] >= body_size + 5 else (2 if ln["size"] >= body_size + 1.5 else 3)
                if blocks and blocks[-1]["type"] == "heading" and blocks[-1]["ref"].get("page") == page_no and blocks[-1].get("level") == level and last_block == ln.get("block"):
                    blocks[-1]["text"] += " " + text  # multi-line heading
                else:
                    blocks.append({"type": "heading", "text": clean_text(text), "level": level,
                                   "ref": {"document": doc_name, "page": page_no}})
                last_block = ln.get("block")
                continue
            if _BULLET_RE.match(text) or is_formula(text):
                flush()
                para = [text]
                para_kw = list(ln["bold_words"])
                flush()
                last_block = ln.get("block")
                continue
            if last_block is not None and ln.get("block") != last_block:
                flush()
            para.append(ln["text"])
            para_kw.extend(ln["bold_words"])
            last_block = ln.get("block")
        flush()
    # join paragraphs that were split across text blocks mid-sentence
    joined: list[dict] = []
    for b in blocks:
        if (joined and b["type"] == "paragraph" and joined[-1]["type"] == "paragraph"
                and joined[-1]["ref"].get("page") == b["ref"].get("page")
                and not joined[-1]["text"].rstrip().endswith((".", "!", "?", ":", ";"))
                and (b["text"][:1].islower() or b["text"][:1].isdigit())):
            joined[-1]["text"] = joined[-1]["text"].rstrip() + " " + b["text"]
            joined[-1]["keywords"] = (joined[-1].get("keywords") or []) + (b.get("keywords") or [])
            continue
        joined.append(b)
    blocks = joined
    page_count = doc.page_count
    doc.close()
    return {"blocks": blocks, "page_count": page_count, "failed_pages": failed_pages, "ocr_pages": ocr_pages}


# ---------------------------------------------------------------- DOCX
def extract_docx(path: str, doc_name: str) -> dict:
    import docx  # python-docx
    from docx.oxml.ns import qn

    try:
        d = docx.Document(path)
    except Exception as e:  # noqa: BLE001
        raise ExtractionError(f"Could not open DOCX: {e}") from e
    blocks: list[dict] = []
    page = 1
    para_no = 0
    body = d.element.body
    tables = {t._tbl: t for t in d.tables}
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            p = docx.text.paragraph.Paragraph(child, d)
            # count page breaks (explicit and Word-rendered) for approximate page numbers
            xml = child.xml
            page += xml.count('w:type="page"') + xml.count("lastRenderedPageBreak")
            text = clean_text(p.text)
            if not text:
                continue
            para_no += 1
            style = (p.style.name if p.style is not None else "") or ""
            ref = {"document": doc_name, "paragraph": para_no, "page": page}
            kw = [r.text.strip() for r in p.runs if r.bold and len(r.text.strip()) > 2][:10]
            m = re.match(r"Heading\s*(\d)", style)
            if style == "Title":
                blocks.append({"type": "heading", "text": text, "level": 1, "ref": ref})
            elif m:
                blocks.append({"type": "heading", "text": text, "level": min(3, int(m.group(1))), "ref": ref})
            elif "List" in style or _BULLET_RE.match(text) or child.find(".//" + qn("w:numPr")) is not None:
                blocks.append({"type": "list_item", "text": _strip_bullet(text), "ref": ref, "keywords": kw})
            elif child.find(".//" + qn("m:oMath")) is not None or is_formula(text):
                blocks.append({"type": "formula", "text": text, "ref": ref})
            elif len(text) < 80 and kw and " ".join(kw).strip() == text.strip() and not text.endswith("."):
                blocks.append({"type": "heading", "text": text, "level": 3, "ref": ref})
            else:
                blocks.append({"type": "paragraph", "text": text, "ref": ref, "keywords": kw})
        elif child.tag == qn("w:tbl") and child in tables:
            t = tables[child]
            rows = [[clean_text(c.text) for c in r.cells] for r in t.rows]
            rows = [r for r in rows if any(r)]
            if rows:
                blocks.append({"type": "table", "rows": rows, "text": " | ".join(" ".join(r) for r in rows[:3]),
                               "ref": {"document": doc_name, "page": page}})
    return {"blocks": blocks, "page_count": page, "failed_pages": [], "ocr_pages": [],
            "notes": ["DOCX page numbers are approximate (based on page breaks saved by Word)."]}


# ---------------------------------------------------------------- PPTX
def extract_pptx(path: str, doc_name: str) -> dict:
    from pptx import Presentation

    try:
        prs = Presentation(path)
    except Exception as e:  # noqa: BLE001
        raise ExtractionError(f"Could not open PPTX: {e}") from e
    blocks: list[dict] = []
    failed: list[dict] = []
    for i, slide in enumerate(prs.slides, start=1):
        ref = {"document": doc_name, "slide": i}
        title_shape = slide.shapes.title
        got_text = False
        if title_shape is not None and title_shape.has_text_frame and title_shape.text_frame.text.strip():
            blocks.append({"type": "heading", "text": clean_text(title_shape.text_frame.text), "level": 1 if i == 1 else 2, "ref": ref})
            got_text = True
        shapes = sorted(slide.shapes, key=lambda s: ((s.top or 0), (s.left or 0)))
        for sh in shapes:
            if title_shape is not None and sh.shape_id == title_shape.shape_id:
                continue
            if sh.has_text_frame:
                for para in sh.text_frame.paragraphs:
                    text = clean_text("".join(r.text for r in para.runs))
                    if not text:
                        continue
                    got_text = True
                    kw = [r.text.strip() for r in para.runs if r.font.bold and len(r.text.strip()) > 2]
                    if is_formula(text):
                        blocks.append({"type": "formula", "text": text, "ref": ref})
                    elif para.level > 0 or _BULLET_RE.match(text) or len(text) < 120:
                        blocks.append({"type": "list_item", "text": _strip_bullet(text), "ref": ref, "keywords": kw, "indent": para.level})
                    else:
                        blocks.append({"type": "paragraph", "text": text, "ref": ref, "keywords": kw})
            elif getattr(sh, "has_table", False) and sh.has_table:
                rows = [[clean_text(c.text) for c in r.cells] for r in sh.table.rows]
                rows = [r for r in rows if any(r)]
                if rows:
                    got_text = True
                    blocks.append({"type": "table", "rows": rows, "text": " | ".join(" ".join(r) for r in rows[:3]), "ref": ref})
        if slide.has_notes_slide:
            notes = clean_text(slide.notes_slide.notes_text_frame.text if slide.notes_slide.notes_text_frame else "")
            if notes:
                got_text = True
                blocks.append({"type": "paragraph", "text": notes, "ref": {**ref, "notes": True}})
        if not got_text:
            failed.append({"slide": i, "reason": "slide has no extractable text (images only?)"})
    return {"blocks": blocks, "page_count": len(prs.slides), "failed_pages": failed, "ocr_pages": []}


# ---------------------------------------------------------------- TXT
def extract_txt(path: str, doc_name: str) -> dict:
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            if enc == "utf-16" and "\x00" in text:
                continue
            break
        except UnicodeDecodeError:
            continue
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[dict] = []
    para: list[str] = []
    para_start = 0
    page = 1

    def flush():
        nonlocal para
        if para:
            t = clean_text(" ".join(para))
            if t:
                blocks.append({"type": "paragraph", "text": t, "ref": {"document": doc_name, "line": para_start, "page": page}})
        para = []

    for i, line in enumerate(lines, start=1):
        if "\f" in line:
            page += line.count("\f")
            line = line.replace("\f", "")
        s = line.strip()
        if not s:
            flush()
            continue
        ref = {"document": doc_name, "line": i, "page": page}
        md = re.match(r"^(#{1,3})\s+(.*)$", s)
        nxt = lines[i].strip() if i < len(lines) else ""
        if md:
            flush()
            blocks.append({"type": "heading", "text": clean_text(md.group(2)), "level": len(md.group(1)), "ref": ref})
        elif re.match(r"^(chapter|unit|lesson|part)\s+[\dIVX]+\b", s, re.I) and len(s) < 100:
            flush()
            blocks.append({"type": "heading", "text": s, "level": 1, "ref": ref})
        elif (s.isupper() and 3 < len(s) < 70 and re.search(r"[A-Z]{3}", s)) or (
            re.match(r"^\d+(\.\d+)*\s+[A-Z]", s) and len(s) < 70 and not s.endswith(".") and not para):
            flush()
            level = 2 if re.match(r"^\d+\.\d+", s) else (1 if s.isupper() else 2)
            blocks.append({"type": "heading", "text": s.title() if s.isupper() else s, "level": level, "ref": ref})
        elif nxt and re.match(r"^(=+|-+)$", nxt):
            flush()
            blocks.append({"type": "heading", "text": s, "level": 1 if nxt.startswith("=") else 2, "ref": ref})
        elif re.match(r"^(=+|-+)$", s):
            continue
        elif _BULLET_RE.match(s):
            flush()
            blocks.append({"type": "list_item", "text": _strip_bullet(s), "ref": ref})
        elif is_formula(s) and not para:
            flush()
            blocks.append({"type": "formula", "text": s, "ref": ref})
        else:
            if not para:
                para_start = i
            para.append(s)
    flush()
    return {"blocks": blocks, "page_count": page, "failed_pages": [], "ocr_pages": []}


# ---------------------------------------------------------------- driver
def _dedupe_blocks(blocks: list[dict]) -> tuple[list[dict], int]:
    seen: set[str] = set()
    out, removed = [], 0
    for b in blocks:
        key = re.sub(r"\W+", "", b.get("text", "").lower())
        if b["type"] in ("paragraph", "list_item") and len(key) > 40:
            if key in seen:
                removed += 1
                continue
            seen.add(key)
        out.append(b)
    return out, removed


def chunk_blocks(blocks: list[dict], max_chars: int = 1800) -> list[dict]:
    """Group blocks into chunks (for AI prompts) while keeping source references."""
    chunks, cur, refs, size = [], [], [], 0
    for b in blocks:
        t = b.get("text", "")
        if cur and size + len(t) > max_chars:
            chunks.append({"text": "\n".join(cur), "refs": refs})
            cur, refs, size = [], [], 0
        cur.append(t)
        refs.append(b["ref"])
        size += len(t)
    if cur:
        chunks.append({"text": "\n".join(cur), "refs": refs})
    for i, c in enumerate(chunks):
        c["chunk_id"] = i
    return chunks


def extract_document(path: str, original_name: str, ocr: bool = False, ocr_lang: str = "eng",
                     max_mb: int = DEFAULT_MAX_MB) -> dict:
    kind = validate_upload(path, original_name, max_mb=max_mb)
    name = Path(original_name).name
    if kind == "pdf":
        res = extract_pdf(path, name, ocr=ocr, ocr_lang=ocr_lang)
    elif kind == "docx":
        res = extract_docx(path, name)
    elif kind == "pptx":
        res = extract_pptx(path, name)
    else:
        res = extract_txt(path, name)
    blocks, removed = _dedupe_blocks(res["blocks"])
    for i, b in enumerate(blocks):
        b["block_id"] = i
    stats = Counter(b["type"] for b in blocks)
    words = sum(len(b.get("text", "").split()) for b in blocks)
    warnings = list(res.get("notes", []))
    if removed:
        warnings.append(f"{removed} duplicate paragraph(s) were removed.")
    if not blocks:
        warnings.append("No text could be extracted from this document.")
    return {
        "document": name,
        "file_type": kind,
        "sha256": sha256_file(path),
        "page_count": res["page_count"],
        "blocks": blocks,
        "chunks": chunk_blocks(blocks),
        "failed_pages": res["failed_pages"],
        "ocr_pages": res["ocr_pages"],
        "ocr_available": bool(_tesseract_available()),
        "stats": {"blocks": len(blocks), "words": words, **dict(stats)},
        "warnings": warnings,
    }
