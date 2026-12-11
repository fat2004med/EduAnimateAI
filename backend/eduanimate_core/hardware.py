"""Hardware / environment compatibility checks (Windows-first, works on Linux/Colab/Kaggle)."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _gpu_names() -> list[str]:
    names: list[str] = []
    try:
        if os.name == "nt":
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"],
                                 capture_output=True, timeout=20, creationflags=_NO_WINDOW)
            names = [l.strip() for l in out.stdout.decode("utf-8", "replace").splitlines() if l.strip()]
        else:
            if shutil.which("nvidia-smi"):
                out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                                     capture_output=True, timeout=20)
                names = [l.strip() for l in out.stdout.decode().splitlines() if l.strip()]
            elif shutil.which("lspci"):
                out = subprocess.run(["lspci"], capture_output=True, timeout=20)
                names = [l.split(":", 2)[-1].strip() for l in out.stdout.decode().splitlines() if "VGA" in l or "3D" in l]
    except Exception:  # noqa: BLE001
        pass
    return names


def _cpu_name() -> str:
    try:
        if os.name == "nt":
            out = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name"],
                                 capture_output=True, timeout=20, creationflags=_NO_WINDOW)
            n = out.stdout.decode("utf-8", "replace").strip()
            if n:
                return n
        elif os.path.exists("/proc/cpuinfo"):
            for line in open("/proc/cpuinfo", encoding="utf-8", errors="replace"):
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except Exception:  # noqa: BLE001
        pass
    return platform.processor() or platform.machine()


def disk_info(path: str) -> dict:
    p = path
    while p and not os.path.exists(p):
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    try:
        u = shutil.disk_usage(p or ".")
        return {"path": path, "total_gb": round(u.total / 1e9, 1), "free_gb": round(u.free / 1e9, 1),
                "used_pct": round(100 * (u.total - u.free) / u.total, 1)}
    except OSError as e:
        return {"path": path, "error": str(e)}


def system_report(data_dir: str, extra_paths: list[str] | None = None) -> dict:
    try:
        import psutil
        vm = psutil.virtual_memory()
        ram = {"total_gb": round(vm.total / 1e9, 1), "available_gb": round(vm.available / 1e9, 1), "used_pct": vm.percent}
        cores = {"physical": psutil.cpu_count(logical=False), "logical": psutil.cpu_count(logical=True)}
    except ImportError:
        ram = {"total_gb": None, "available_gb": None, "used_pct": None}
        cores = {"physical": None, "logical": os.cpu_count()}
    gpus = _gpu_names()
    nvidia = any("nvidia" in g.lower() for g in gpus)
    disks = [disk_info(data_dir)]
    for p in extra_paths or []:
        disks.append(disk_info(p))
    from .fonts import font_status
    from .tts import piper_status
    from .video import ffmpeg_status
    from .extraction import _tesseract_available
    report = {
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "python": {"version": sys.version.split()[0], "executable": sys.executable, "ok": sys.version_info >= (3, 10)},
        "cpu": {"name": _cpu_name(), **cores},
        "ram": ram,
        "gpu": {"names": gpus or ["Unknown / integrated"], "nvidia_cuda": nvidia,
                "note": "GPU is not required. Rendering runs on the CPU."},
        "disks": disks,
        "ffmpeg": ffmpeg_status(),
        "tts": piper_status(),
        "ocr": {"available": bool(_tesseract_available()), "path": _tesseract_available()},
        "fonts": font_status(),
    }
    try:
        from .voice_engines import engines_status
        report["voice_engines"] = [{"id": e["id"], "name": e["name"], "available": e["available"], "detail": e["detail"]}
                                   for e in engines_status(os.path.join(data_dir, "Voices"))]
    except Exception:  # noqa: BLE001
        report["voice_engines"] = []
    rec = []
    if ram["total_gb"] and ram["total_gb"] < 7.5:
        rec.append("Less than 8 GB RAM: keep 'Supersampling' at 1 and render one chapter at a time.")
    if not report["ffmpeg"]["available"]:
        rec.append("Install FFmpeg to enable video rendering (see README).")
    if not any(e["available"] for e in report["voice_engines"] if e["id"] != "profile"):
        rec.append("No narration voice is ready: run setup.bat (Piper + Kokoro) and install a voice in Voice Studio. "
                   "Real spoken narration is required for narrated videos.")
    free = disks[0].get("free_gb")
    if free is not None and free < 5:
        rec.append(f"Only {free} GB free on the data drive. Keep at least 5 GB free; use cloud rendering for long lectures.")
    report["recommendations"] = rec
    return report
