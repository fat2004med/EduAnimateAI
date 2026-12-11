"""Projects, documents, chapters and lecture scripts."""
from __future__ import annotations

import os
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from eduanimate_core.chapters import detect_chapters
from eduanimate_core.content import LANGUAGES, generate_chapter_script, make_example_section, rewrite_simple
from eduanimate_core.extraction import ExtractionError, extract_document
from eduanimate_core.utils import atomic_write_json, estimate_duration, new_id, read_json, safe_filename, sha256_file

from ..config import DATA_DIR, load_settings
from ..database import Chapter, Document, Job, Project, SessionLocal, jdump, jload, log_activity, now
from ..services import (chapter_dict, get_chapter, get_project, project_dict, save_script, touch, write_project_snapshot)
from ..storage import folder_size, project_paths, rel

router = APIRouter(prefix="/api", tags=["projects"])


def db_dep():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    language: str = "en"


class ProjectPatch(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    language: Optional[str] = None
    settings: Optional[dict] = None


# ------------------------------------------------------------------ projects
@router.get("/projects")
def list_projects(db=Depends(db_dep)):
    return [project_dict(db, p) for p in db.query(Project).order_by(Project.updated_at.desc()).all()]


@router.post("/projects")
def create_project(body: ProjectIn, db=Depends(db_dep)):
    if body.language not in LANGUAGES:
        raise HTTPException(400, f"Unsupported language. Choose one of {list(LANGUAGES)}")
    p = Project(id=new_id("prj_"), name=body.name.strip(), description=body.description, language=body.language)
    db.add(p)
    db.commit()
    for k, path in project_paths(p.id).items():
        if k in ("project", "uploads", "extracted", "scripts"):
            path.mkdir(parents=True, exist_ok=True)
    write_project_snapshot(db, p)
    log_activity(db, "project_created", f"Created project '{p.name}'", p.id)
    return project_dict(db, p)


@router.get("/projects/{pid}")
def get_project_api(pid: str, db=Depends(db_dep)):
    p = get_project(db, pid)
    d = project_dict(db, p)
    d["documents_list"] = [doc_dict(x) for x in db.query(Document).filter(Document.project_id == pid).order_by(Document.order).all()]
    d["chapters_list"] = [chapter_dict(c) for c in db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()]
    return d


@router.patch("/projects/{pid}")
def patch_project(pid: str, body: ProjectPatch, db=Depends(db_dep)):
    p = get_project(db, pid)
    if body.name is not None:
        p.name = body.name.strip() or p.name
    if body.description is not None:
        p.description = body.description
    if body.language is not None:
        if body.language not in LANGUAGES:
            raise HTTPException(400, "Unsupported language")
        p.language = body.language
    if body.settings is not None:
        cur = jload(p.settings, {})
        cur.update(body.settings)
        p.settings = jdump(cur)
    touch(db, p)
    return project_dict(db, p)


@router.delete("/projects/{pid}")
def delete_project(pid: str, confirm: str = "", delete_files: bool = False, db=Depends(db_dep)):
    p = get_project(db, pid)
    if confirm != p.name:
        raise HTTPException(400, "To delete, pass confirm=<exact project name>.")
    if db.query(Job).filter(Job.project_id == pid, Job.status.in_(["processing", "pending"])).count():
        raise HTTPException(409, "A job for this project is running. Cancel it first.")
    name = p.name
    db.query(Chapter).filter(Chapter.project_id == pid).delete()
    db.query(Document).filter(Document.project_id == pid).delete()
    db.delete(p)
    db.commit()
    freed = 0
    if delete_files:
        for sub in ("Projects", "Uploads", "Extracted", "Scripts", "Audio", "Animations", "Videos", "Temp"):
            target = DATA_DIR / sub / pid
            if target.exists():
                freed += folder_size(target)
                shutil.rmtree(target, ignore_errors=True)
    log_activity(db, "project_deleted", f"Deleted project '{name}' ({freed / 1e6:.1f} MB freed)")
    return {"deleted": pid, "freed_mb": round(freed / 1e6, 1)}


@router.post("/projects/{pid}/backup")
def backup_project(pid: str, db=Depends(db_dep)):
    """Back up project metadata, extracted content, scripts and original documents (not rendered videos)."""
    p = get_project(db, pid)
    write_project_snapshot(db, p)
    pp = project_paths(pid)
    out = DATA_DIR / "Backups" / f"{safe_filename(p.name)}_{pid}_{time.strftime('%Y%m%d_%H%M%S')}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for key in ("project", "extracted", "scripts", "uploads"):
            root = pp[key]
            if not root.exists():
                continue
            for f in root.rglob("*"):
                if f.is_file() and "imports" not in f.parts:
                    z.write(f, f"{key}/{f.relative_to(root)}")
        chapters = db.query(Chapter).filter(Chapter.project_id == pid).all()
        z.writestr("chapters.json", jdump([{**chapter_dict(c, full=True)} for c in chapters]))
    log_activity(db, "backup", f"Backup created: {out.name}", pid)
    return {"backup": rel(out), "size_mb": round(out.stat().st_size / 1e6, 3)}


# ------------------------------------------------------------------ documents
def doc_dict(d: Document) -> dict:
    return {"id": d.id, "project_id": d.project_id, "filename": d.filename, "file_type": d.file_type,
            "size_bytes": d.size_bytes, "page_count": d.page_count, "status": d.status, "error": d.error,
            "warnings": jload(d.warnings, []), "failed_pages": jload(d.failed_pages, []), "stats": jload(d.stats, {}),
            "sha256": d.sha256, "created_at": d.created_at, "order": d.order}


@router.get("/documents")
def all_documents(db=Depends(db_dep)):
    out = []
    names = {p.id: p.name for p in db.query(Project).all()}
    for d in db.query(Document).order_by(Document.created_at.desc()).all():
        out.append({**doc_dict(d), "project_name": names.get(d.project_id, "")})
    return out


@router.post("/projects/{pid}/documents")
async def upload_document(pid: str, file: UploadFile = File(...), ocr: bool = Form(False), db=Depends(db_dep)):
    p = get_project(db, pid)
    s = load_settings()
    name = Path(file.filename or "document").name
    ext = Path(name).suffix.lower()
    if ext not in (".pdf", ".docx", ".pptx", ".txt"):
        raise HTTPException(400, "Unsupported file type. Upload PDF, DOCX, PPTX or TXT.")
    pp = project_paths(pid)
    pp["uploads"].mkdir(parents=True, exist_ok=True)
    max_bytes = s["max_upload_mb"] * 1024 * 1024
    fd, tmp = tempfile.mkstemp(dir=str(DATA_DIR / "Temp"), suffix=ext)
    size = 0
    try:
        with os.fdopen(fd, "wb") as f:
            while chunk := await file.read(1 << 20):
                size += len(chunk)
                if size > max_bytes:
                    raise HTTPException(413, f"File exceeds the {s['max_upload_mb']} MB limit (change it in Settings).")
                f.write(chunk)
        digest = sha256_file(tmp)
        dup = db.query(Document).filter(Document.project_id == pid, Document.sha256 == digest).first()
        if dup:
            raise HTTPException(409, f"This document is already in the project ('{dup.filename}').")
        other = db.query(Document).filter(Document.sha256 == digest).first()
        try:
            res = extract_document(tmp, name, ocr=ocr or s["ocr_enabled"], ocr_lang=s["ocr_language"], max_mb=s["max_upload_mb"])
        except ExtractionError as e:
            raise HTTPException(422, f"Could not read the document: {e}") from e
        did = new_id("doc_")
        stored = pp["uploads"] / f"{did}_{safe_filename(name)}"
        shutil.move(tmp, stored)
        tmp = None
        xpath = pp["extracted"] / f"{did}.json"
        atomic_write_json(xpath, res)
        warnings = list(res["warnings"])
        if other:
            warnings.append(f"The same file also exists in another project ('{other.filename}').")
        status = "extracted" if res["blocks"] and not res["failed_pages"] else ("partial" if res["blocks"] else "failed")
        order = db.query(Document).filter(Document.project_id == pid).count()
        d = Document(id=did, project_id=pid, filename=name, stored_path=str(stored), extraction_path=str(xpath), sha256=digest,
                     file_type=res["file_type"], size_bytes=size, page_count=res["page_count"], status=status,
                     error="" if res["blocks"] else "No text could be extracted", warnings=jdump(warnings),
                     failed_pages=jdump(res["failed_pages"]), stats=jdump(res["stats"]), order=order)
        db.add(d)
        db.commit()
        touch(db, p)
        log_activity(db, "document_uploaded", f"Uploaded '{name}' ({res['stats'].get('words', 0)} words, status {status})", pid)
        return doc_dict(d)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


@router.get("/documents/{did}/analysis")
def document_analysis(did: str, db=Depends(db_dep)):
    d = db.get(Document, did)
    if not d:
        raise HTTPException(404, "Document not found")
    res = read_json(d.extraction_path, None)
    if res is None:
        raise HTTPException(404, "Extraction data missing")
    return {"document": doc_dict(d), "blocks": res["blocks"], "chunks": len(res.get("chunks", [])),
            "ocr_available": res.get("ocr_available"), "ocr_pages": res.get("ocr_pages", [])}


@router.post("/documents/{did}/reextract")
def reextract(did: str, ocr: bool = False, db=Depends(db_dep)):
    d = db.get(Document, did)
    if not d:
        raise HTTPException(404, "Document not found")
    s = load_settings()
    try:
        res = extract_document(d.stored_path, d.filename, ocr=ocr, ocr_lang=s["ocr_language"], max_mb=10_000)
    except ExtractionError as e:
        raise HTTPException(422, str(e)) from e
    atomic_write_json(d.extraction_path, res)
    d.status = "extracted" if res["blocks"] and not res["failed_pages"] else ("partial" if res["blocks"] else "failed")
    d.failed_pages, d.warnings, d.stats = jdump(res["failed_pages"]), jdump(res["warnings"]), jdump(res["stats"])
    db.commit()
    return doc_dict(d)


@router.delete("/documents/{did}")
def delete_document(did: str, delete_file: bool = False, db=Depends(db_dep)):
    d = db.get(Document, did)
    if not d:
        raise HTTPException(404, "Document not found")
    if delete_file and os.path.exists(d.stored_path):
        os.remove(d.stored_path)
    if os.path.exists(d.extraction_path):
        os.remove(d.extraction_path)
    pid = d.project_id
    db.delete(d)
    db.commit()
    log_activity(db, "document_removed", f"Removed document '{d.filename}'" + (" and its file" if delete_file else " (original file kept)"), pid)
    return {"deleted": did, "original_file_deleted": delete_file}


# ------------------------------------------------------------------ chapters
@router.post("/projects/{pid}/chapters/detect")
def detect(pid: str, replace: bool = False, db=Depends(db_dep)):
    p = get_project(db, pid)
    existing = db.query(Chapter).filter(Chapter.project_id == pid).all()
    if existing and not replace:
        if any(c.script_status != "none" for c in existing):
            raise HTTPException(409, "Chapters with scripts already exist. Pass replace=true to rebuild (scripts will be lost).")
    docs = db.query(Document).filter(Document.project_id == pid).order_by(Document.order).all()
    results = [r for r in (read_json(d.extraction_path) for d in docs) if r]
    if not results:
        raise HTTPException(400, "Upload at least one document with extractable text first.")
    chapters = detect_chapters(results)
    for c in existing:
        db.delete(c)
    db.commit()
    out = []
    for c in chapters:
        ch = Chapter(id=new_id("ch_"), project_id=pid, order=c["order"], title=c["title"], blocks=jdump(c["blocks"]),
                     source_refs=jdump(c["source_references"]), word_count=c["word_count"])
        db.add(ch)
        out.append(ch)
    db.commit()
    touch(db, p)
    log_activity(db, "chapters_detected", f"Organised material into {len(out)} chapter(s)", pid)
    return [chapter_dict(c) for c in out]


@router.get("/projects/{pid}/chapters")
def list_chapters(pid: str, db=Depends(db_dep)):
    get_project(db, pid)
    return [chapter_dict(c) for c in db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()]


@router.get("/projects/{pid}/chapters/{cid}")
def chapter_detail(pid: str, cid: str, db=Depends(db_dep)):
    return chapter_dict(get_chapter(db, pid, cid), full=True)


class ChapterPatch(BaseModel):
    title: Optional[str] = None
    order: Optional[int] = None


@router.patch("/projects/{pid}/chapters/{cid}")
def patch_chapter(pid: str, cid: str, body: ChapterPatch, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    if body.title:
        c.title = body.title.strip()[:300]
        sc = jload(c.script, None)
        if sc:
            sc["chapter_title"] = c.title
            save_script(db, c, sc)
    if body.order is not None:
        chs = db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()
        chs.remove(c)
        chs.insert(max(0, min(body.order, len(chs))), c)
        for i, x in enumerate(chs):
            x.order = i
    c.updated_at = now()
    db.commit()
    return chapter_dict(c)


@router.post("/projects/{pid}/chapters/{cid}/merge-next")
def merge_next(pid: str, cid: str, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    nxt = db.query(Chapter).filter(Chapter.project_id == pid, Chapter.order > c.order).order_by(Chapter.order).first()
    if not nxt:
        raise HTTPException(400, "There is no next chapter to merge")
    c.blocks = jdump(jload(c.blocks, []) + jload(nxt.blocks, []))
    c.source_refs = jdump((jload(c.source_refs, []) + jload(nxt.source_refs, []))[:40])
    c.word_count += nxt.word_count
    c.script, c.script_status = "", "none"
    db.delete(nxt)
    db.commit()
    for i, x in enumerate(db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()):
        x.order = i
    db.commit()
    return chapter_dict(c)


@router.delete("/projects/{pid}/chapters/{cid}")
def delete_chapter(pid: str, cid: str, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    db.delete(c)
    db.commit()
    for i, x in enumerate(db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()):
        x.order = i
    db.commit()
    return {"deleted": cid}


# ------------------------------------------------------------------ scripts
def _gen(db, p: Project, c: Chapter) -> dict:
    prev = [x.title for x in db.query(Chapter).filter(Chapter.project_id == p.id, Chapter.order < c.order).order_by(Chapter.order)]
    ch = {"title": c.title, "blocks": jload(c.blocks, []), "source_references": jload(c.source_refs, [])}
    script = generate_chapter_script(p.id, ch, c.id, p.language, prev, wpm=load_settings()["speaking_wpm"])
    return save_script(db, c, script, status="draft")


@router.post("/projects/{pid}/scripts/generate")
def generate_all(pid: str, overwrite_approved: bool = False, db=Depends(db_dep)):
    p = get_project(db, pid)
    chs = db.query(Chapter).filter(Chapter.project_id == pid).order_by(Chapter.order).all()
    if not chs:
        raise HTTPException(400, "Detect chapters first")
    n = 0
    for c in chs:
        if c.script_status == "approved" and not overwrite_approved:
            continue
        _gen(db, p, c)
        n += 1
    touch(db, p)
    log_activity(db, "scripts_generated", f"Generated {n} chapter script(s) (local rule-based mode)", pid)
    return {"generated": n, "chapters": [chapter_dict(c) for c in chs]}


@router.post("/projects/{pid}/chapters/{cid}/script/generate")
def regenerate(pid: str, cid: str, db=Depends(db_dep)):
    p = get_project(db, pid)
    c = get_chapter(db, pid, cid)
    return _gen(db, p, c)


@router.get("/projects/{pid}/chapters/{cid}/script")
def get_script(pid: str, cid: str, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    sc = jload(c.script, None)
    if not sc:
        raise HTTPException(404, "No script yet. Generate it first.")
    return sc


@router.put("/projects/{pid}/chapters/{cid}/script")
def put_script(pid: str, cid: str, script: dict, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    try:
        return save_script(db, c, script, status="draft")
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/projects/{pid}/chapters/{cid}/script/approve")
def approve(pid: str, cid: str, approved: bool = True, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    sc = jload(c.script, None)
    if not sc:
        raise HTTPException(400, "No script to approve")
    out = save_script(db, c, sc, status="approved" if approved else "draft")
    log_activity(db, "script_approved" if approved else "script_unapproved", f"Script '{c.title}' {'approved' if approved else 'returned to draft'}", pid)
    return out


class SectionOp(BaseModel):
    op: str  # simplify | add_example | delete | move_up | move_down | duplicate
    section_id: Optional[str] = None
    formula: Optional[str] = None


@router.post("/projects/{pid}/chapters/{cid}/script/section")
def section_op(pid: str, cid: str, body: SectionOp, db=Depends(db_dep)):
    c = get_chapter(db, pid, cid)
    sc = jload(c.script, None)
    if not sc:
        raise HTTPException(400, "No script yet")
    secs = sc["sections"]
    idx = next((i for i, s in enumerate(secs) if s["section_id"] == body.section_id), None)
    if body.op != "add_example" and idx is None:
        raise HTTPException(404, "Section not found")
    if body.op == "simplify":
        secs[idx] = rewrite_simple(secs[idx])
    elif body.op == "delete":
        if len(secs) == 1:
            raise HTTPException(400, "A script needs at least one section")
        secs.pop(idx)
    elif body.op in ("move_up", "move_down"):
        j = idx - 1 if body.op == "move_up" else idx + 1
        if 0 <= j < len(secs):
            secs[idx], secs[j] = secs[j], secs[idx]
    elif body.op == "duplicate":
        cp = dict(secs[idx])
        cp["section_id"] = make_example_section(cid, [s["section_id"] for s in secs])["section_id"]
        secs.insert(idx + 1, cp)
    elif body.op == "add_example":
        formula = body.formula
        if not formula and idx is not None and secs[idx].get("formula_data"):
            formula = secs[idx]["formula_data"]["expression"]
        context = " ".join(b.get("text", "") for b in jload(c.blocks, []))
        new = make_example_section(cid, [s["section_id"] for s in secs], formula, context)
        secs.insert((idx + 1) if idx is not None else len(secs), new)
    else:
        raise HTTPException(400, "Unknown operation")
    try:
        return save_script(db, c, sc, status="draft")
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/tools/estimate-duration")
def est(text: dict):
    return {"seconds": estimate_duration(text.get("text", ""), load_settings()["speaking_wpm"])}
