"""Personal-voice synthesis worker (runs inside the OPTIONAL .venv-voice environment).

The main EduAnimate environment never imports PyTorch; this worker is started as a
subprocess with a job JSON file and prints a JSON result on its last stdout line.

    python voice_clone_worker.py --probe
    python voice_clone_worker.py job.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from eduanimate_core.clone_engines import CloneError, CloneSynth, probe  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--probe":
        print(json.dumps(probe()))
        sys.exit(0)
    with open(sys.argv[1], encoding="utf-8") as f:
        job = json.load(f)
    try:
        synth = CloneSynth(job["engine"], job["reference"], job["language"],
                           xtts_license_accepted=bool(job.get("xtts_license_accepted")))
        durs = [synth(it["text"], it["out"]) for it in job["items"]]
        print(json.dumps({"durations": durs, "device": synth.dev}))
    except CloneError as e:
        print(json.dumps({"error": str(e)}))
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": f"{e.__class__.__name__}: {e}"}))
