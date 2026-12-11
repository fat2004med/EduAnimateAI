"""End-to-end demonstration with a REAL server process:

1. start the local application   2. upload the sample PDF   3. extract text   4. organise chapters
5. create a script   6. edit & approve it   7. narration (Piper voice if installed, else silent track)
8. generate animated scenes   9. render a short MP4   10. save   11. close the app (kill the process)
12. reopen the app   13. verify that the project and output are still available.
Also: interrupt a render by killing the server, restart, and resume from the checkpoint.
Run:  pytest tests/test_e2e.py -s
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

from conftest import ROOT, VOICES_DIR, first_voice, needs_ffmpeg, needs_voice


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Server:
    def __init__(self, data_dir: str):
        self.data_dir, self.port, self.proc = data_dir, free_port(), None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        env = {**os.environ, "EDUANIMATE_DATA_DIR": self.data_dir, "PYTHONUTF8": "1"}
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", str(ROOT / "backend"),
                                      "--host", "127.0.0.1", "--port", str(self.port)], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                if httpx.get(self.url + "/api/health", timeout=1).status_code == 200:
                    return self
            except httpx.HTTPError:
                time.sleep(0.2)
        raise RuntimeError("server did not start")

    def kill(self):
        if self.proc:
            self.proc.kill()  # hard stop, like closing the window or a crash
            self.proc.wait(10)
            self.proc = None

    def c(self):
        return httpx.Client(base_url=self.url, timeout=120)


def wait(c, jid, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("completed", "failed", "cancelled", "interrupted"):
            return j
        time.sleep(0.5)
    raise TimeoutError


@needs_ffmpeg
@needs_voice
def test_end_to_end_demo(samples):
    data = tempfile.mkdtemp(prefix="eduanimate_e2e_")
    import shutil
    shutil.copytree(VOICES_DIR, os.path.join(data, "Voices"), dirs_exist_ok=True)
    srv = Server(data).start()                                                             # 1
    try:
        c = srv.c()
        p = c.post("/api/projects", json={"name": "E2E demo", "language": "en"}).json()
        pid = p["id"]
        r = c.post(f"/api/projects/{pid}/documents",
                   files={"file": ("sample_lecture.pdf", open(samples / "sample_lecture.pdf", "rb"), "application/pdf")})  # 2
        assert r.status_code == 200 and r.json()["status"] == "extracted"                  # 3
        chs = c.post(f"/api/projects/{pid}/chapters/detect").json()                        # 4
        assert len(chs) == 3
        cid = chs[0]["id"]
        sc = c.post(f"/api/projects/{pid}/chapters/{cid}/script/generate").json()          # 5
        sc["sections"] = [s for s in sc["sections"] if s["kind"] in ("introduction", "definition", "formula", "worked_example")][:4]
        sc["sections"][0]["narration"] = "Welcome! In this short demo we learn what speed is and how to calculate it."
        assert c.put(f"/api/projects/{pid}/chapters/{cid}/script", json=sc).status_code == 200   # 6
        assert c.post(f"/api/projects/{pid}/chapters/{cid}/script/approve").json()["status"] == "approved"
        voice_id = first_voice()
        j = wait(c, c.post(f"/api/projects/{pid}/narration", json={"chapter_ids": [cid], "voice_id": voice_id}).json()["job_id"])  # 7
        assert j["status"] == "completed", j["error"]
        print("\nnarration voice:", voice_id)
        scenes = c.get(f"/api/projects/{pid}/chapters/{cid}/scenes").json()               # 8
        assert len(scenes) == len(sc["sections"]) + 1
        assert c.get(f"/api/projects/{pid}/chapters/{cid}/scenes/2/svg").text.startswith("<svg")
        j = wait(c, c.post(f"/api/projects/{pid}/render", json={"chapter_ids": [cid]}).json()["job_id"])  # 9
        assert j["status"] == "completed", j["error"]
        ch = c.get(f"/api/projects/{pid}/chapters/{cid}").json()
        video = Path(data) / ch["video"]
        assert video.exists() and video.stat().st_size > 10_000
        from eduanimate_core.video import probe
        info = probe(video)
        assert info["video"]["codec_name"] == "h264" and info["audio"] and info["duration"] > 10
        import subprocess
        from eduanimate_core.audio_quality import speech_stats
        from eduanimate_core.video import tool
        wav = Path(data) / "e2e_check.wav"
        subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-i", str(video), "-ac", "1", "-ar", "16000", str(wav)], check=True)
        assert speech_stats(str(wav))["speech_ratio"] > 0.3, "the final MP4 must contain audible narration"
        print("rendered:", video, f"{info['duration']:.1f}s", f"{video.stat().st_size / 1e6:.2f} MB")
        assert (Path(data) / "Projects" / pid / "project.json").exists()                  # 10 (saved)
    finally:
        srv.kill()                                                                         # 11
    srv2 = Server(data).start()                                                            # 12
    try:
        c = srv2.c()
        proj = c.get(f"/api/projects/{pid}").json()                                        # 13
        assert proj["name"] == "E2E demo" and len(proj["chapters_list"]) == 3
        ch = next(x for x in proj["chapters_list"] if x["id"] == cid)
        assert ch["script_status"] == "approved" and ch["render_status"] == "completed" and ch["video"]
        assert c.get("/api/files", params={"path": ch["video"]}).status_code == 200
        lib = c.get("/api/videos").json()
        assert any(v["project_id"] == pid and v["chapters"] for v in lib)
    finally:
        srv2.kill()


@needs_ffmpeg
def test_interrupt_and_resume(samples):
    data = tempfile.mkdtemp(prefix="eduanimate_resume_")
    srv = Server(data).start()
    c = srv.c()
    pid = c.post("/api/projects", json={"name": "Resume demo"}).json()["id"]
    c.post(f"/api/projects/{pid}/documents", files={"file": ("s.txt", open(samples / "sample_lecture.txt", "rb"), "text/plain")})
    chs = c.post(f"/api/projects/{pid}/chapters/detect").json()
    c.post(f"/api/projects/{pid}/scripts/generate")
    for ch in chs:
        c.post(f"/api/projects/{pid}/chapters/{ch['id']}/script/approve")
    j = wait(c, c.post(f"/api/projects/{pid}/narration", json={"silent_mode": True}).json()["job_id"])
    assert j["status"] == "completed"
    jid = c.post(f"/api/projects/{pid}/render", json={"settings": {"supersample": 1}, "silent_mode": True}).json()["job_id"]
    # wait until at least the first chapter is finished, then "close the laptop"
    for _ in range(600):
        chs_now = c.get(f"/api/projects/{pid}/chapters").json()
        if any(x["render_status"] == "completed" for x in chs_now):
            break
        time.sleep(0.5)
    done_before = [x["id"] for x in chs_now if x["render_status"] == "completed"]
    assert done_before
    srv.kill()
    srv2 = Server(data).start()
    try:
        c = srv2.c()
        j = c.get(f"/api/jobs/{jid}").json()
        assert j["status"] == "interrupted"
        assert c.post(f"/api/jobs/{jid}/resume").status_code == 200
        j = wait(c, jid)
        assert j["status"] == "completed", j["error"]
        for cid in done_before:
            assert f"{cid}: already rendered — reusing checkpoint" in j["log"]
        proj = c.get(f"/api/projects/{pid}").json()
        assert proj["final_video"], "all chapters done -> final lecture combined"
        print("\nresumed; final lecture:", proj["final_video"])
    finally:
        srv2.kill()
