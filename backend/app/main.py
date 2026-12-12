"""EduAnimate AI — FastAPI application entry point.

Run (development):  uvicorn app.main:app --reload --port 8000   (from the backend folder)
The built React UI (frontend/dist) is served at http://127.0.0.1:8000/
"""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from eduanimate_core import __version__

from .config import DATA_DIR, ROOT_DIR, apply_runtime_settings, ensure_dirs
from .database import init_db
from .jobs import manager
from . import services  # noqa: F401  (registers job handlers)
from .routers import cloud, media, projects, system, tutorials, voice

ensure_dirs()
_handler = RotatingFileHandler(DATA_DIR / "Logs" / "eduanimate.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
logging.getLogger().addHandler(_handler)
logging.getLogger().setLevel(logging.INFO)
log = logging.getLogger("eduanimate")

app = FastAPI(title="EduAnimate AI", version=__version__)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])

for r in (system.router, projects.router, voice.router, media.router, cloud.router, tutorials.router):
    app.include_router(r)


@app.on_event("startup")
def _startup():
    init_db()
    apply_runtime_settings()
    manager.recover_interrupted()
    manager.start()
    log.info("EduAnimate AI %s started; data dir %s", __version__, DATA_DIR)


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": f"Internal error: {exc}"})


DIST = ROOT_DIR / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        f = (DIST / full_path).resolve()
        if full_path and f.is_file() and DIST.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
else:
    @app.get("/", include_in_schema=False)
    def no_ui():
        return JSONResponse({"message": "Backend is running. Build the UI with 'npm run build' in the frontend folder "
                                        "(setup.bat does this), or run the Vite dev server on port 5173."})
