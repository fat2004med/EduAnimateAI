"""API tests using FastAPI's TestClient (projects, documents, scripts, export/import, security)."""
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from conftest import first_voice, needs_ffmpeg, needs_voice


@pytest.fixture(scope="module")
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c


def wait_job(client, jid, timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("completed", "failed", "cancelled", "interrupted"):
            return j
        time.sleep(0.5)
    raise TimeoutError(jid)


@pytest.fixture(scope="module")
def project(client, samples):
    p = client.post("/api/projects", json={"name": "API test", "language": "en"}).json()
    for ext, mime in (("pdf", "application/pdf"), ("txt", "text/plain")):
        r = client.post(f"/api/projects/{p['id']}/documents",
                        files={"file": (f"sample_lecture.{ext}", open(samples / f"sample_lecture.{ext}", "rb"), mime)})
        assert r.status_code == 200, r.text
    return p


def test_health_and_settings(client):
    assert client.get("/api/health").json()["status"] == "ok"
    s = client.get("/api/settings").json()["settings"]
    assert s["video"]["resolution"] == "720p"
    r = client.put("/api/settings", json={"settings": {"speaking_wpm": 130}})
    assert r.json()["settings"]["speaking_wpm"] == 130
    assert client.put("/api/settings", json={"settings": {"max_upload_mb": 9999}}).status_code == 400


def test_upload_rules(client, project, samples, tmp_path):
    pid = project["id"]
    dup = client.post(f"/api/projects/{pid}/documents", files={"file": ("again.pdf", open(samples / "sample_lecture.pdf", "rb"), "application/pdf")})
    assert dup.status_code == 409
    bad = client.post(f"/api/projects/{pid}/documents", files={"file": ("virus.exe", b"MZ....", "application/octet-stream")})
    assert bad.status_code == 400
    fake = client.post(f"/api/projects/{pid}/documents", files={"file": ("fake.pdf", b"hello", "application/pdf")})
    assert fake.status_code == 422


def test_chapters_and_scripts(client, project):
    pid = project["id"]
    chs = client.post(f"/api/projects/{pid}/chapters/detect", params={"replace": True}).json()
    assert len(chs) >= 3
    g = client.post(f"/api/projects/{pid}/scripts/generate").json()
    assert g["generated"] == len(chs)
    cid = chs[0]["id"]
    sc = client.get(f"/api/projects/{pid}/chapters/{cid}/script").json()
    sc["sections"][0]["narration"] = "My own introduction."
    r = client.put(f"/api/projects/{pid}/chapters/{cid}/script", json=sc)
    assert r.status_code == 200 and r.json()["sections"][0]["narration"] == "My own introduction."
    bad = dict(sc)
    bad["sections"] = []
    assert client.put(f"/api/projects/{pid}/chapters/{cid}/script", json=bad).status_code == 422
    n = len(r.json()["sections"])
    r = client.post(f"/api/projects/{pid}/chapters/{cid}/script/section", json={"op": "add_example", "section_id": sc["sections"][0]["section_id"]})
    assert len(r.json()["sections"]) == n + 1
    # cannot narrate/render unapproved
    assert client.post(f"/api/projects/{pid}/render", json={"chapter_ids": [cid]}).status_code == 400
    assert client.post(f"/api/projects/{pid}/chapters/{cid}/script/approve").json()["status"] == "approved"
    # rename keeps script title in sync
    client.patch(f"/api/projects/{pid}/chapters/{cid}", json={"title": "Speed basics"})
    assert client.get(f"/api/projects/{pid}/chapters/{cid}/script").json()["chapter_title"] == "Speed basics"


def test_scene_preview(client, project):
    pid = project["id"]
    cid = client.get(f"/api/projects/{pid}/chapters").json()[0]["id"]
    scenes = client.get(f"/api/projects/{pid}/chapters/{cid}/scenes").json()
    assert scenes[0]["visual_type"] == "title"
    assert client.get(f"/api/projects/{pid}/chapters/{cid}/scenes/1/svg").text.startswith("<svg")
    png = client.get(f"/api/projects/{pid}/chapters/{cid}/scenes/1/still.png")
    assert png.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_file_access_is_sandboxed(client):
    assert client.get("/api/files", params={"path": "../../../etc/passwd"}).status_code in (403, 404)
    assert client.get("/api/files", params={"path": "/etc/hostname"}).status_code == 403


def test_export_requires_confirmation_and_contents(client, project):
    pid = project["id"]
    assert client.post(f"/api/projects/{pid}/cloud/export", json={}).status_code == 400
    r = client.post(f"/api/projects/{pid}/cloud/export", json={"confirm_upload_privacy": True}).json()
    with zipfile.ZipFile(r["absolute_path"]) as z:
        names = z.namelist()
        for need in ("project_manifest.json", "project_settings.json", "document_content.json", "source_references.json"):
            assert need in names
        assert any(n.startswith("chapter_scripts/") for n in names)
        man = json.loads(z.read("project_manifest.json"))
        assert man["contains_voice_samples"] is False and man["contains_credentials"] is False
        assert "voice" not in json.loads(z.read("project_settings.json"))


def _fake_result(pid, cid, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        man = {"format": "eduanimate-result", "format_version": "1.0", "job_id": "job_x", "project_id": pid,
               "chapters": [{"chapter_id": cid, "status": "completed"}], "final": None}
        man.update(extra or {})
        z.writestr("result_manifest.json", json.dumps(man))
    return buf.getvalue()


def test_import_rejects_bad_packages(client, project):
    pid = project["id"]
    cid = client.get(f"/api/projects/{pid}/chapters").json()[0]["id"]
    up = lambda data: client.post(f"/api/projects/{pid}/cloud/import", files={"file": ("r.zip", data, "application/zip")})
    assert up(b"not a zip").status_code == 422
    assert "belongs to project" in up(_fake_result("other_project", cid)).json()["detail"]
    assert "Unknown chapter" in up(_fake_result(pid, "ch_unknown")).json()["detail"]
    r = up(_fake_result(pid, cid, {"chapters": [{"chapter_id": cid, "status": "completed", "video": "videos/x.mp4"}]}))
    assert r.status_code == 422 and "missing file" in r.json()["detail"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("result_manifest.json", "{}")
        z.writestr("payload.bat", "del *")
    assert up(buf.getvalue()).status_code == 422


@needs_ffmpeg
def test_render_job_and_resume(client, project):
    pid = project["id"]
    ch = client.get(f"/api/projects/{pid}/chapters").json()[0]
    cid = ch["id"]
    sc = client.get(f"/api/projects/{pid}/chapters/{cid}/script").json()
    sc["sections"] = sc["sections"][:2]
    client.put(f"/api/projects/{pid}/chapters/{cid}/script", json=sc)
    client.post(f"/api/projects/{pid}/chapters/{cid}/script/approve")
    # no voice -> refused (silent narration must be explicit)
    assert client.post(f"/api/projects/{pid}/narration", json={"chapter_ids": [cid]}).status_code == 400
    assert client.post(f"/api/projects/{pid}/render", json={"chapter_ids": [cid]}).status_code == 400
    voice = first_voice()
    body = {"chapter_ids": [cid], "voice_id": voice} if voice else {"chapter_ids": [cid], "silent_mode": True}
    j = wait_job(client, client.post(f"/api/projects/{pid}/narration", json=body).json()["job_id"])
    assert j["status"] == "completed", j
    jid = client.post(f"/api/projects/{pid}/render", json={"chapter_ids": [cid], "settings": {"supersample": 1}, "silent_mode": voice is None}).json()["job_id"]
    j = wait_job(client, jid)
    assert j["status"] == "completed", j["error"]
    ch = client.get(f"/api/projects/{pid}/chapters/{cid}").json()
    assert ch["render_status"] == "completed" and ch["video"]
    assert client.get("/api/files", params={"path": ch["video"]}).headers["content-type"] == "video/mp4"
    # resume a completed job is refused, re-running render reuses the checkpoint
    assert client.post(f"/api/jobs/{jid}/resume").status_code == 400
    j2 = wait_job(client, client.post(f"/api/projects/{pid}/render", json={"chapter_ids": [cid], "settings": {"supersample": 1}, "silent_mode": voice is None}).json()["job_id"])
    assert "reusing checkpoint" in j2["log"]
    vtt = client.get("/api/files/vtt", params={"path": ch["subtitles"]})
    assert vtt.text.startswith("WEBVTT")


def test_backup_and_delete(client, samples):
    p = client.post("/api/projects", json={"name": "To delete"}).json()
    client.post(f"/api/projects/{p['id']}/documents", files={"file": ("a.txt", open(samples / "sample_lecture.txt", "rb"), "text/plain")})
    b = client.post(f"/api/projects/{p['id']}/backup").json()
    assert b["size_mb"] > 0
    assert client.delete(f"/api/projects/{p['id']}", params={"confirm": "wrong"}).status_code == 400
    r = client.delete(f"/api/projects/{p['id']}", params={"confirm": "To delete", "delete_files": True})
    assert r.status_code == 200
    assert client.get(f"/api/projects/{p['id']}").status_code == 404


def test_dashboard_and_system(client):
    d = client.get("/api/dashboard").json()
    assert d["total_projects"] >= 1 and "storage" in d
    s = client.get("/api/system/check").json()
    for k in ("cpu", "ram", "gpu", "disks", "ffmpeg", "tts", "python"):
        assert k in s


# ------------------------------------------------------------------ voices & personal voice profiles
def _speech_like_wav(path, seconds=14):
    import math, random, struct, wave
    r = 16000
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(r)
        fr = bytearray()
        for i in range(seconds * r):
            on = (i // 4000) % 3 != 2
            v = (0.3 * math.sin(2 * math.pi * 170 * i / r) if on else 0) + random.uniform(-0.0005, 0.0005)
            fr += struct.pack("<h", int(v * 32767))
        w.writeframes(bytes(fr))


def test_voice_overview(client):
    d = client.get("/api/voices").json()
    assert {e["id"] for e in d["engines"]} == {"piper", "kokoro", "windows", "profile"}
    assert set(d["languages"]) == {"en", "hi", "ur", "roman_ur"}
    assert d["languages"]["ur"]["cloning"]["engines"] == []


@needs_voice
def test_voice_preview_and_language_guard(client):
    r = client.post("/api/voices/preview", json={"voice_id": first_voice(), "language": "en"})
    assert r.status_code == 200 and r.content[:4] == b"RIFF"
    r = client.post("/api/voices/preview", json={"voice_id": first_voice(), "language": "ur"})
    assert r.status_code == 422 and "will not substitute" in r.json()["detail"]


def test_voice_profile_consent_lifecycle(client, tmp_path, data_dir):
    wav = tmp_path / "me.wav"
    _speech_like_wav(wav)
    files = lambda: {"file": ("me.wav", open(wav, "rb"), "audio/wav")}
    base = {"name": "Teacher voice", "language": "en", "speaker_name": "Test Teacher", "consent_type": "self"}
    assert client.post("/api/voice-profiles", files=files(), data=base).status_code == 400          # no consent
    assert client.post("/api/voice-profiles", files=files(), data={**base, "language": "ur", "consent_confirmed": "true"}).status_code == 400
    assert client.post("/api/voice-profiles", files=files(), data={**base, "consent_type": "authorized", "consent_confirmed": "true"}).status_code == 400
    q = client.post("/api/voice-profiles/analyze", files=files()).json()
    assert q["acceptable"] and q["duration"] >= 13
    vp = client.post("/api/voice-profiles", files=files(), data={**base, "consent_confirmed": "true"}).json()
    sample = data_dir / "Voices" / "profiles" / vp["id"] / "sample.wav"
    assert sample.exists()
    consent = client.get(f"/api/voice-profiles/{vp['id']}/consent").json()
    assert consent["consent_type"] == "self" and "my own voice" in consent["statement"]
    # samples are not reachable through the generic file endpoint
    assert client.get("/api/files", params={"path": str(sample)}).status_code == 403
    assert client.get(f"/api/voice-profiles/{vp['id']}/sample").content[:4] == b"RIFF"
    # cloud export needs the profile's cloud permission AND per-export confirmation
    pid = client.get("/api/projects").json()[0]["id"]
    body = {"confirm_upload_privacy": True, "include_voice_profile": vp["id"], "confirm_voice_upload": True}
    assert "does not allow cloud" in client.post(f"/api/projects/{pid}/cloud/export", json=body).json()["detail"]
    client.patch(f"/api/voice-profiles/{vp['id']}", json={"allow_cloud": True})
    assert client.post(f"/api/projects/{pid}/cloud/export", json={**body, "confirm_voice_upload": False}).status_code == 400
    r = client.post(f"/api/projects/{pid}/cloud/export", json=body).json()
    with zipfile.ZipFile(r["absolute_path"]) as z:
        assert f"voice_profiles/{vp['id']}/sample.wav" in z.namelist()
        assert json.loads(z.read("project_manifest.json"))["contains_voice_samples"] is True
    # without the profile, no sample is packaged
    r2 = client.post(f"/api/projects/{pid}/cloud/export", json={"confirm_upload_privacy": True}).json()
    with zipfile.ZipFile(r2["absolute_path"]) as z:
        assert not any(n.startswith("voice_profiles/") for n in z.namelist())
    # personal voice without the cloning add-on -> clear explanation, never a generic voice
    assert client.post(f"/api/voice-profiles/{vp['id']}/preview").status_code == 409
    # deletion removes the sample and keeps an audit entry
    client.delete(f"/api/voice-profiles/{vp['id']}")
    assert not sample.exists()
    assert client.get("/api/voice-profiles/consent-log").json()[-1]["event"] == "profile_and_sample_deleted"


def test_interrupted_job_can_be_dismissed(client):
    from app.database import Job, SessionLocal
    from eduanimate_core.utils import new_id
    jid = new_id("job_")
    with SessionLocal() as db:
        db.add(Job(id=jid, project_id=None, kind="narration", status="interrupted", params="{}", message="x"))
        db.commit()
    assert any(j["id"] == jid for j in client.get("/api/jobs").json())
    assert client.post(f"/api/jobs/{jid}/dismiss").status_code == 200
    assert not any(j["id"] == jid for j in client.get("/api/jobs").json())
