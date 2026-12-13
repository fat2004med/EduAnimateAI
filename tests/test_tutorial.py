"""Tutorial Voiceover Studio: script parsing, timeline planning and a full narrated render."""
import json
import subprocess
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from conftest import first_voice, needs_ffmpeg, needs_voice
from eduanimate_core import voiceover as vo


# ------------------------------------------------------------------ pure logic
def test_parse_script_formats():
    lines = vo.parse_script_text("00:00 Hello there.\n[0:05] Step one -\ncontinues here.\n1:02:03.5 - Late line\n\n0:10 | Ten")
    assert [ln["time"] for ln in lines] == [0.0, 5.0, 10.0, 3723.5]
    assert lines[1]["text"] == "Step one - continues here."
    assert lines[2]["text"] == "Ten"
    with pytest.raises(vo.VoiceoverError):
        vo.parse_script_text("no timestamp here")
    assert vo.parse_script_text(vo.script_to_text(lines))[3]["time"] == 3723.5


def test_plan_freezes_only_when_needed():
    lines = vo.normalise_lines([{"time": 0, "text": "a"}, {"time": 2, "text": "b"}, {"time": 10, "text": "c"}])
    d = {lines[0]["id"]: 4.0, lines[1]["id"]: 1.0, lines[2]["id"]: 1.0}
    p = vo.plan_timeline(lines, d, 12.0, fps=30, lead=0.15, gap=0.35, card_seconds=3)
    a, b, c = p["lines"]
    assert a["freeze"] == pytest.approx(2.5, abs=0.04)        # 4 s speech in a 2 s stretch
    assert b["freeze"] == 0 and c["freeze"] == 0
    assert b["out_start"] == pytest.approx(3 + 2 + 2.5 + 0.15, abs=0.04)  # card + slot + freeze + lead
    assert p["total"] == pytest.approx(3 + 12 + 2.5, abs=0.05)
    assert p["frames"] == sum(x["frames_src"] + x["freeze_f"] for x in p["pieces"])
    # every line has room for its speech before the next line starts
    for x, y in zip(p["lines"], p["lines"][1:]):
        assert y["out_start"] - x["out_start"] >= d[x["id"]]
    with pytest.raises(vo.VoiceoverError):
        vo.plan_timeline(lines, d, 9.0)  # line after the end of the recording
    with pytest.raises(vo.VoiceoverError):
        vo.plan_timeline(vo.normalise_lines([{"time": 1, "text": "x"}, {"time": 1.01, "text": "y"}]), {}, 5.0)


# ------------------------------------------------------------------ end to end through the API
@pytest.fixture(scope="module")
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c


def _wait(client, jid, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/jobs/{jid}").json()
        if j["status"] in ("completed", "failed", "cancelled", "interrupted"):
            return j
        time.sleep(0.5)
    raise TimeoutError(jid)


@needs_ffmpeg
@needs_voice
def test_tutorial_voiceover_end_to_end(client, tmp_path, data_dir):
    from eduanimate_core.audio_quality import speech_stats
    from eduanimate_core.video import probe
    rec = tmp_path / "screen.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=12",
                    "-f", "lavfi", "-i", "sine=f=300:duration=12", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(rec)], check=True)
    assert client.post("/api/tutorials", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 400
    assert client.post("/api/tutorials", files={"file": ("fake.mp4", b"not a video" * 100, "video/mp4")}).status_code == 422
    t = client.post("/api/tutorials", files={"file": ("screen.mp4", open(rec, "rb"), "video/mp4")}, data={"name": "App tour"}).json()
    tid = t["id"]
    assert t["video"]["duration"] == pytest.approx(12, abs=0.2) and t["lines"] == []
    voice = first_voice()
    script = ("00:00 This is EduAnimate AI. It turns study material into narrated, animated lectures.\n"
              "00:02 First, I upload my document.\n"
              "00:09 Here is the finished video.")
    t = client.put(f"/api/tutorials/{tid}", json={"script_text": script, "voice_id": voice,
                                                  "disclosure": {"enabled": True, "text": vo.DEFAULT_DISCLOSURE, "seconds": 3}}).json()
    assert len(t["lines"]) == 3 and t["plan"]["warnings"]  # no audio yet
    assert client.post(f"/api/tutorials/{tid}/render").status_code == 400  # refuses before the voice exists
    j = _wait(client, client.post(f"/api/tutorials/{tid}/narrate", json={}).json()["job_id"])
    assert j["status"] == "completed", j
    t = client.get(f"/api/tutorials/{tid}").json()
    assert all(ln["has_audio"] for ln in t["plan"]["lines"])
    assert t["plan"]["lines"][0]["freeze"] > 0          # the long first line needs a pause
    lid = t["lines"][1]["id"]
    assert client.get(f"/api/tutorials/{tid}/lines/{lid}/audio").content[:4] == b"RIFF"
    j = _wait(client, client.post(f"/api/tutorials/{tid}/render").json()["job_id"])
    assert j["status"] == "completed", j
    t = client.get(f"/api/tutorials/{tid}").json()
    res = t["result"]
    assert res and not res["stale"]
    mp4 = data_dir / res["video"]
    info = probe(mp4)
    assert info["audio"] and abs(info["duration"] - t["plan"]["total"]) < 0.2
    # the recording's own audio (a sine tone) is gone; the track contains real speech
    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-ac", "1", "-ar", "24000", str(wav)], check=True)
    st = speech_stats(str(wav))
    assert st["has_speech"]
    srt = (data_dir / res["subtitles"]).read_text(encoding="utf-8")
    assert "AI-generated" in srt and "upload my document" in srt
    # editing one line marks the video stale and keeps the other lines' audio
    lines = t["lines"]
    lines[2]["text"] = "Here is the finished video, ready to share."
    t = client.put(f"/api/tutorials/{tid}", json={"lines": lines}).json()
    assert t["result"]["stale"]
    assert sum(1 for ln in t["plan"]["lines"] if ln["has_audio"]) == 2

    # cloud round trip: only text travels; a Piper voice must be generated locally
    r = client.post(f"/api/tutorials/{tid}/cloud/export", json={})
    assert r.status_code == 400 and "laptop" in r.json()["detail"]
    # simulate the notebook: build a job for this voice and run the cloud runner with the local engine
    tut = json.loads((data_dir / "Tutorials" / tid / "tutorial.json").read_text())
    job = tmp_path / "x_voiceover_job.zip"
    man = vo.create_voiceover_job(str(job), tut, voice, 1.0)
    with zipfile.ZipFile(job) as z:
        assert z.namelist() == ["voiceover_manifest.json"] and not man["contains_video"]
    assert vo.is_voiceover_job(str(job))
    info = vo.load_voiceover_job(str(job), str(tmp_path / "ex"))
    assert info["settings"]["narration"]["voice"] == voice
    from eduanimate_core.tts import synthesize_piper
    from eduanimate_core.voice_engines import list_standard_voices
    from conftest import VOICES_DIR
    path = next(v["path"] for v in list_standard_voices(VOICES_DIR) if v["id"] == voice)
    out_dir = tmp_path / "cloud_audio"
    vo.generate_line_audio(info["manifest"]["lines"], out_dir, voice, 1.0,
                           lambda items: [synthesize_piper(t_, path, o, sentence_silence=0) for t_, o in items])
    result_zip = tmp_path / "r_voiceover_result.zip"
    keys = [ln["key"] for ln in man["lines"]]
    with zipfile.ZipFile(result_zip, "w") as z:
        z.writestr("voiceover_result.json", json.dumps({"format": vo.VOICEOVER_RESULT_FORMAT, "format_version": "1.0",
                                                        "tutorial_id": tid, "voice": voice, "engine": "test", "keys": keys}))
        for k in keys:
            z.write(out_dir / f"{k}.wav", f"audio/{k}.wav")
            z.write(out_dir / f"{k}.json", f"audio/{k}.json")
    r = client.post(f"/api/tutorials/{tid}/cloud/import", files={"file": ("r.zip", open(result_zip, "rb"), "application/zip")})
    assert r.status_code == 200, r.text
    assert all(ln["has_audio"] for ln in r.json()["tutorial"]["plan"]["lines"])
    # a result for another tutorial is refused
    other = client.post("/api/tutorials", files={"file": ("s.mp4", open(rec, "rb"), "video/mp4")}).json()["id"]
    r = client.post(f"/api/tutorials/{other}/cloud/import", files={"file": ("r.zip", open(result_zip, "rb"), "application/zip")})
    assert r.status_code == 422
    assert client.delete(f"/api/tutorials/{other}").status_code == 400
    assert client.delete(f"/api/tutorials/{other}", params={"confirm": True}).status_code == 200
    assert any(x["id"] == tid for x in client.get("/api/tutorials").json())


def test_plan_keep_sound_holds_before_the_sound():
    ls = vo.normalise_lines([{"time": 0, "text": "a"}, {"time": 20, "text": "b"}])
    p = vo.plan_timeline(ls, {ls[0]["id"]: 8.0, ls[1]["id"]: 1.0}, 30, keep_sound=[{"start": 5, "end": 15}])
    k = p["keep_sound"][0]
    assert k["out"][0][0] >= 8.0 + 0.15            # the long line finishes before the kept sound starts
    assert k["out"][0][1] - k["out"][0][0] == pytest.approx(10, abs=0.05)
    assert not p["warnings"]
    parsed = vo.parse_script("00:00 a\n00:05 - 00:15 [original sound]\n00:20 b")
    assert len(parsed["lines"]) == 2 and parsed["keep_sound"][0]["end"] == 15
    with pytest.raises(vo.VoiceoverError):
        vo.normalise_keep([{"start": 1, "end": 5}, {"start": 4, "end": 6}])


@needs_ffmpeg
@needs_voice
def test_keep_sound_and_combine(client, tmp_path, data_dir):
    import numpy as np, wave
    rec = tmp_path / "s.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=10",
                    "-f", "lavfi", "-i", "sine=f=440:duration=10", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(rec)], check=True)
    ids = []
    for n in (2, 1):
        t = client.post("/api/tutorials", files={"file": ("s.mp4", open(rec, "rb"), "video/mp4")}, data={"name": f"Part {n}"}).json()
        r = client.put(f"/api/tutorials/{t['id']}", json={"voice_id": first_voice(), "disclosure": {"enabled": n == 1, "seconds": 2},
                       "script_text": "00:00 Here is my voice sample.\n00:02 - 00:06 [original sound]\n00:07 That was it."})
        assert r.status_code == 200 and r.json()["keep_sound"][0]["end"] == 6
        assert _wait(client, client.post(f"/api/tutorials/{t['id']}/narrate", json={}).json()["job_id"])["status"] == "completed"
        jj = _wait(client, client.post(f"/api/tutorials/{t['id']}/render").json()["job_id"]); assert jj["status"] == "completed", jj.get("error") or jj.get("message")
        ids.append(t["id"])
    t1 = client.get(f"/api/tutorials/{ids[1]}").json()
    assert t1["result"]["original_sound_seconds"] == 4.0
    # the tone is audible inside the kept stretch and absent in the line before it
    out = tmp_path / "o.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(data_dir / t1["result"]["video"]), "-ac", "1", "-ar", "24000", str(out)], check=True)
    w = wave.open(str(out)); a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(float)
    ks = t1["plan"]["keep_sound"][0]["out"][0]
    def tone(t0):
        x = a[int(t0 * 24000):int(t0 * 24000) + 12000]
        f = np.abs(np.fft.rfft(x)); hz = np.fft.rfftfreq(len(x), 1 / 24000)
        return f[(hz > 430) & (hz < 450)].max() / (f.sum() + 1)
    assert tone(ks[0] + 1.0) > 10 * tone(ks[0] - 1.5)
    # combine in name order (Part 1 first)
    assert client.post("/api/tutorials-combine", json={"ids": ids[:1]}).status_code == 400
    j = _wait(client, client.post("/api/tutorials-combine", json={"ids": [ids[1], ids[0]], "name": "Full"}).json()["job_id"])
    assert j["status"] == "completed", j
    c = client.get("/api/tutorials-combined").json()[0]
    from eduanimate_core.video import probe
    t0 = client.get(f"/api/tutorials/{ids[0]}").json()
    assert abs(probe(data_dir / c["video"])["duration"] - (t0["result"]["duration"] + t1["result"]["duration"])) < 0.5
    srt = (data_dir / c["subtitles"]).read_text(encoding="utf-8")
    assert srt.count("That was it") == 2 and srt.count("AI-generated") == 1
