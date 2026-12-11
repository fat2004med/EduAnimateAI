"""Print the hardware/software compatibility report (used by check_system.bat)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import DATA_DIR  # noqa: E402
from eduanimate_core.hardware import system_report  # noqa: E402


def mark(ok):
    return "[ OK ]" if ok else "[MISS]"


if __name__ == "__main__":
    r = system_report(str(DATA_DIR), ["C:\\"] if os.name == "nt" else [])
    print("=" * 64)
    print(" EduAnimate AI - system check")
    print("=" * 64)
    print(f" OS        : {r['os']}")
    print(f" {mark(r['python']['ok'])} Python : {r['python']['version']}  ({r['python']['executable']})")
    print(f" CPU       : {r['cpu']['name']}  [{r['cpu']['physical']} cores / {r['cpu']['logical']} threads]")
    print(f" RAM       : {r['ram']['total_gb']} GB total, {r['ram']['available_gb']} GB available")
    print(f" GPU       : {', '.join(r['gpu']['names'])}  (not required)")
    for d in r["disks"]:
        print(f" {mark((d.get('free_gb') or 0) >= 5)} Disk {d['path']}: {d.get('free_gb')} GB free of {d.get('total_gb')} GB")
    print(f" {mark(r['ffmpeg']['available'])} FFmpeg : {r['ffmpeg']['detail']}")
    print(f" {mark(r['tts']['available'])} Piper TTS : {r['tts']['detail']}")
    print(f" {mark(r['ocr']['available'])} Tesseract OCR (optional) : {r['ocr']['path'] or 'not installed'}")
    print(f" {mark(bool(r['fonts']['latin']))} Fonts : {r['fonts']['latin']}")
    print(f" Data folder : {DATA_DIR}")
    if r["recommendations"]:
        print("-" * 64)
        for rec in r["recommendations"]:
            print(" * " + rec)
    print("=" * 64)
