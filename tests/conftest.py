import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

# isolated data folder for the whole test session (must be set before importing the app)
_DATA = tempfile.mkdtemp(prefix="eduanimate_test_")
os.environ["EDUANIMATE_DATA_DIR"] = _DATA

SAMPLES = ROOT / "samples"

# Real voices for speech tests: point EDUANIMATE_TEST_VOICES at a folder containing a Piper voice
# (*.onnx + *.onnx.json) and/or kokoro/ (model files). Defaults to <data dir>/Voices of a normal install.
_TV = os.environ.get("EDUANIMATE_TEST_VOICES")
if _TV and os.path.isdir(_TV):
    import shutil
    shutil.copytree(_TV, os.path.join(_DATA, "Voices"), dirs_exist_ok=True)
VOICES_DIR = os.path.join(_DATA, "Voices")


def first_voice():
    """A real installed voice id for English, or None."""
    try:
        from eduanimate_core.voice_engines import list_standard_voices
        vs = [v for v in list_standard_voices(VOICES_DIR) if v["language_family"] == "en"]
        piper = [v for v in vs if v["engine"] == "piper"]
        return (piper or vs or [None])[0]["id"] if (piper or vs) else None
    except Exception:  # noqa: BLE001
        return None


@pytest.fixture(scope="session")
def samples():
    if not (SAMPLES / "sample_lecture.pdf").exists():
        import runpy
        runpy.run_path(str(SAMPLES / "make_samples.py"), run_name="__main__")
    return SAMPLES


@pytest.fixture(scope="session")
def data_dir():
    return Path(_DATA)


def ffmpeg_available():
    from eduanimate_core.video import tool
    return bool(tool("ffmpeg") and tool("ffprobe"))


needs_ffmpeg = pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg/ffprobe not installed")

needs_voice = pytest.mark.skipif(first_voice() is None, reason="no real TTS voice installed (set EDUANIMATE_TEST_VOICES)")
