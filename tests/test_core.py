"""Unit tests for the processing engine (extraction, chapters, scripts, scenes, audio, video, packaging)."""
import json
import wave
import zipfile
from pathlib import Path

import pytest

from conftest import VOICES_DIR, first_voice, needs_ffmpeg, needs_voice
from eduanimate_core.chapters import detect_chapters
from eduanimate_core.content import generate_chapter_script, rewrite_simple
from eduanimate_core.extraction import ExtractionError, extract_document, validate_upload
from eduanimate_core.formula import analyse_formula, safe_eval, FormulaError
from eduanimate_core.packaging import PackageError, inspect_zip, RESULT_ALLOWED_EXT, check_member_name
from eduanimate_core.rasterizer import render_still
from eduanimate_core.scenes import build_chapter_scenes, TEMPLATE_INFO, build_scene
from eduanimate_core.script_schema import validate_script
from eduanimate_core.subtitles import cues_to_srt, parse_srt, section_cues
from eduanimate_core.svg_export import scene_to_svg
from eduanimate_core.tts import speakable, write_silence, wav_duration


@pytest.mark.parametrize("ext", ["pdf", "docx", "pptx", "txt"])
def test_extraction_all_formats(samples, ext):
    res = extract_document(str(samples / f"sample_lecture.{ext}"), f"sample_lecture.{ext}")
    assert res["file_type"] == ext
    assert res["stats"]["words"] > 300
    assert res["stats"].get("heading", 0) >= 3
    assert res["failed_pages"] == []
    # every block keeps a source reference
    for b in res["blocks"]:
        assert b["ref"]["document"] == f"sample_lecture.{ext}"
        assert any(k in b["ref"] for k in ("page", "slide", "line", "paragraph"))
    if ext in ("pdf", "docx", "pptx"):
        assert any(b["type"] == "table" for b in res["blocks"]), "table should be detected"
    assert any(b["type"] == "formula" for b in res["blocks"])


def test_page_and_slide_numbers(samples):
    pdf = extract_document(str(samples / "sample_lecture.pdf"), "s.pdf")
    pages = {b["ref"]["page"] for b in pdf["blocks"]}
    assert pages == {1, 2, 3}
    pptx = extract_document(str(samples / "sample_lecture.pptx"), "s.pptx")
    assert max(b["ref"]["slide"] for b in pptx["blocks"]) >= 4


def test_chapter_detection(samples):
    for ext in ("pdf", "docx", "pptx", "txt"):
        res = extract_document(str(samples / f"sample_lecture.{ext}"), f"s.{ext}")
        chs = detect_chapters([res])
        assert [c["title"] for c in chs] == ["Chapter 1: Speed", "Chapter 2: Acceleration", "Chapter 3: Newton's Second Law"], ext
        assert all(c["source_references"] for c in chs)


def test_upload_validation(tmp_path):
    bad = tmp_path / "x.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(ExtractionError):
        validate_upload(str(bad), "x.pdf")
    exe = tmp_path / "x.exe"
    exe.write_bytes(b"MZ")
    with pytest.raises(ExtractionError):
        validate_upload(str(exe), "x.exe")
    empty = tmp_path / "e.txt"
    empty.write_bytes(b"")
    with pytest.raises(ExtractionError):
        validate_upload(str(empty), "e.txt")


def test_scanned_pdf_is_reported(tmp_path):
    import pymupdf
    from PIL import Image
    img = tmp_path / "scan.png"
    Image.new("RGB", (400, 300), "white").save(img)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, filename=str(img))
    pdf = tmp_path / "scan.pdf"
    doc.save(pdf)
    res = extract_document(str(pdf), "scan.pdf", ocr=False)
    assert res["failed_pages"] and res["failed_pages"][0]["page"] == 1
    assert "OCR" in res["failed_pages"][0]["reason"]


def test_formula_tools():
    fd = analyse_formula("v = d / t", "where v is the speed, d is the distance and t is the time taken.")
    meanings = {s["symbol"]: s["meaning"] for s in fd["symbols"]}
    assert meanings == {"v": "speed", "d": "distance", "t": "time taken"}
    assert fd["example"]["result"] == "v = 2"
    assert analyse_formula("F = m × a")["example"]["value"] == 8.0
    with pytest.raises(FormulaError):
        safe_eval("__import__('os').system('echo hi')", {})


def _script(samples, idx=0):
    res = extract_document(str(samples / "sample_lecture.docx"), "sample_lecture.docx")
    ch = detect_chapters([res])[idx]
    return validate_script(generate_chapter_script("p1", ch, f"ch{idx + 1}"))


def test_script_generation_structure(samples):
    s = _script(samples, 0)
    kinds = [x["kind"] for x in s["sections"]]
    for k in ("introduction", "objectives", "prerequisites", "basic_explanation", "terminology", "definition",
              "detailed_explanation", "formula", "worked_example", "practical_example", "common_mistakes",
              "summary", "revision_questions"):
        assert k in kinds, k
    for sec in s["sections"]:
        assert sec["origin"] in ("source", "supplementary", "mixed")
        assert sec["estimated_duration"] > 0
        if sec["origin"] == "source":
            assert sec["source_references"], sec["kind"]
    formula = next(x for x in s["sections"] if x["kind"] == "formula")
    assert "v stands for speed" in formula["narration"]
    # the derivation-steps chapter produces a flowchart
    s2 = _script(samples, 1)
    assert any(x["animation_instructions"]["template"] == "flowchart" for x in s2["sections"])


def test_script_validation_rejects_bad_json():
    with pytest.raises(ValueError):
        validate_script({"project_id": "p", "chapter_id": "c", "chapter_title": "t", "sections": []})
    with pytest.raises(ValueError):
        validate_script({"project_id": "p", "chapter_id": "c", "chapter_title": "t",
                         "sections": [{"section_id": "a", "narration": ""}]})
    with pytest.raises(ValueError):
        validate_script({"project_id": "p", "chapter_id": "c", "chapter_title": "t",
                         "sections": [{"section_id": "a", "narration": "x"}, {"section_id": "a", "narration": "y"}]})


def test_rewrite_simple():
    sec = {"narration": "Acceleration is the rate of change of velocity, which means it tells us how quickly an object speeds up or slows down when a force acts on it over time.", "origin": "source"}
    out = rewrite_simple(sec)
    assert out["narration"].count(".") >= 2


def test_all_templates_render(samples):
    s = _script(samples, 0)
    for tpl in TEMPLATE_INFO:
        sec = dict(s["sections"][3])
        sec["animation_instructions"] = {"template": tpl, "params": {}}
        for aspect, size in (("16:9", (640, 360)), ("9:16", (360, 640))):
            scene = build_scene(sec, 6.0, "ch1", "Chapter", aspect=aspect)
            img = render_still(scene, 3.0, *size, supersample=1)
            assert img.size == size
            assert scene_to_svg(scene).startswith("<svg")


def test_scene_fields(samples):
    s = _script(samples, 0)
    scenes = build_chapter_scenes(s)
    assert len(scenes) == len(s["sections"]) + 1
    for sc in scenes:
        for k in ("scene_id", "chapter_id", "duration", "narration", "visual_type", "on_screen_text", "shapes",
                  "animation_instructions", "source_reference"):
            assert k in sc


def test_subtitles_roundtrip():
    cues = section_cues("First sentence here. Second sentence is a bit longer than the first one.", 2.0, 6.0)
    assert cues[0]["start"] == 2.0 and cues[-1]["end"] <= 8.0
    parsed = parse_srt(cues_to_srt(cues))
    assert len(parsed) == len(cues)


def test_speakable_and_silence(tmp_path):
    assert "equals" in speakable("v = d / t") and "divided by" in speakable("v = d / t")
    assert "metres per second squared" in speakable("2 m/s²")
    p = tmp_path / "s.wav"
    write_silence(p, 1.5)
    assert abs(wav_duration(p) - 1.5) < 0.01


def test_zip_safety(tmp_path):
    for bad in ("../evil.json", "/abs.json", "C:/x.json", "a/../../b.json"):
        with pytest.raises(PackageError):
            check_member_name(bad)
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("result_manifest.json", "{}")
        zf.writestr("videos/run.exe", "MZ")
    with pytest.raises(PackageError, match="Executable"):
        inspect_zip(str(z), RESULT_ALLOWED_EXT)
    z2 = tmp_path / "trav.zip"
    with zipfile.ZipFile(z2, "w") as zf:
        zf.writestr("../../outside.json", "{}")
    with pytest.raises(PackageError, match="traversal"):
        inspect_zip(str(z2), RESULT_ALLOWED_EXT)


@needs_ffmpeg
@needs_voice
def test_local_mp4_render_with_real_speech(samples, tmp_path):
    from eduanimate_core.audio_quality import speech_stats
    from eduanimate_core.pipeline import combine_lecture, narrate_chapter, render_chapter
    from eduanimate_core.video import probe
    from eduanimate_core.voice_engines import EngineContext
    s = _script(samples, 0)
    s["sections"] = s["sections"][:3]
    man = narrate_chapter(s, str(tmp_path), first_voice(), "en", engine_ctx=EngineContext(VOICES_DIR))
    for sec in s["sections"]:
        m = man[sec["section_id"]]
        assert m["engine"] != "silent" and speech_stats(m["path"])["has_speech"]
        assert m["segments"] and m["segments"][-1]["end"] <= m["duration"] + 0.01
    settings = {"resolution": "720p", "aspect": "16:9", "fps": 25, "supersample": 1}
    res = render_chapter(s, str(tmp_path), settings, log=lambda m: None)
    info = probe(res["video"])
    assert info["video"]["width"] == 1280 and info["video"]["height"] == 720
    assert info["video"]["codec_name"] == "h264" and info["audio"] is not None
    assert abs(info["duration"] - res["duration"]) < 0.5
    # the audio inside the MP4 really contains speech
    wav = tmp_path / "check.wav"
    import subprocess
    from eduanimate_core.video import tool
    subprocess.run([tool("ffmpeg"), "-y", "-v", "error", "-i", res["video"], "-ac", "1", "-ar", "16000", str(wav)], check=True)
    assert speech_stats(str(wav))["speech_ratio"] > 0.3
    # subtitles follow the real sentence timing
    srt = Path(res["subtitles"]).read_text(encoding="utf-8")
    assert "Welcome to this lesson" in srt
    logs = []
    render_chapter(s, str(tmp_path), settings, log=logs.append)
    assert all("reused from checkpoint" in l for l in logs)
    final = combine_lecture([res], str(tmp_path))
    assert probe(final["video"])["duration"] > 5


@needs_ffmpeg
def test_render_refuses_without_narration_and_silent_mode_is_explicit(samples, tmp_path):
    from eduanimate_core.pipeline import NarrationError, narrate_chapter, render_chapter
    s = _script(samples, 0)
    s["sections"] = s["sections"][:2]
    with pytest.raises(NarrationError, match="cannot be rendered as a narrated video"):
        render_chapter(s, str(tmp_path), {"supersample": 1}, log=lambda m: None)
    with pytest.raises(NarrationError, match="No voice selected"):
        narrate_chapter(s, str(tmp_path), None, "en")
    narrate_chapter(s, str(tmp_path), None, "en", silent_mode=True)
    with pytest.raises(NarrationError, match="silent track"):
        render_chapter(s, str(tmp_path), {"supersample": 1}, log=lambda m: None)
    res = render_chapter(s, str(tmp_path), {"supersample": 1, "silent_mode": True}, log=lambda m: None)
    assert res["silent_mode"] is True and res["audio_engine"] == "silent"


def test_silent_engine_output_is_rejected(samples, tmp_path):
    """A voice engine that returns silence must make narration fail (no fake 'completed')."""
    from eduanimate_core.pipeline import NarrationError, narrate_chapter
    from eduanimate_core.tts import write_silence
    s = _script(samples, 0)
    s["sections"] = s["sections"][:1]

    def broken_engine(text, out):
        write_silence(out, 2.0)
        return 2.0
    with pytest.raises(NarrationError, match="no audible speech"):
        narrate_chapter(s, str(tmp_path), None, "en", synth=broken_engine)


def test_language_rules():
    from eduanimate_core.languages import check_voice_language, normalise_urdu, prepare_tts_text, split_for_tts
    assert check_voice_language("en", "en")[0]
    ok, msg = check_voice_language("en", "ur")
    assert not ok and "will not substitute" in msg
    assert not check_voice_language("en", "roman_ur")[0]           # needs acknowledgement
    assert check_voice_language("en", "roman_ur", True)[0]
    assert check_voice_language("hi", "hi")[0] and not check_voice_language("en", "hi")[0]
    u = normalise_urdu("يہ ايک مثال ہے. كيا آپ تيار ہيں?")
    assert "۔" in u and "؟" in u and "ي" not in u and "ك" not in u
    assert split_for_tts("یہ پہلا جملہ ہے۔ کیا یہ دوسرا جملہ ہے؟ यह तीसरा वाक्य है।", "ur") == [
        "یہ پہلا جملہ ہے۔", "کیا یہ دوسرا جملہ ہے؟", "यह तीसरा वाक्य है।"]
    # number-only pieces such as "2." are attached to the next sentence (voice-cloning models crash on them)
    assert split_for_tts("You will learn: 1. Explain chunking well. 2. Use the formula correctly.", "en") == [
        "You will learn: 1.", "Explain chunking well.", "2. Use the formula correctly."]
    assert "hay" in prepare_tts_text("Yeh formula hai.", "roman_ur")
    assert "equals" in prepare_tts_text("v = d / t", "en")


def test_clone_engine_language_policy():
    from eduanimate_core.clone_engines import CloneError, check_supported
    assert check_supported("chatterbox", "en") == "en"
    assert check_supported("xtts", "hi") == "hi"
    assert check_supported("chatterbox", "roman_ur") == "en"
    with pytest.raises(CloneError, match="Urdu"):
        check_supported("chatterbox", "ur")


def test_voice_sample_quality(tmp_path):
    import math
    import random
    import struct
    import wave as wv
    from eduanimate_core.audio_quality import assess_voice_sample

    def make(path, seconds, noise, tone=0.3):
        r = 16000
        with wv.open(str(path), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(r)
            frames = bytearray()
            for i in range(int(seconds * r)):
                on = (i // 4000) % 3 != 2  # speech-like on/off pattern
                v = (tone * math.sin(2 * math.pi * 180 * i / r) if on else 0) + random.uniform(-noise, noise)
                frames += struct.pack("<h", int(max(-1, min(1, v)) * 32767))
            w.writeframes(bytes(frames))
    make(tmp_path / "good.wav", 15, 0.0005)
    make(tmp_path / "short.wav", 3, 0.0005)
    make(tmp_path / "noisy.wav", 15, 0.25)
    assert assess_voice_sample(str(tmp_path / "good.wav"))["acceptable"]
    assert not assess_voice_sample(str(tmp_path / "short.wav"))["acceptable"]
    noisy = assess_voice_sample(str(tmp_path / "noisy.wav"))
    assert any("noise" in w for w in noisy["warnings"])


@needs_ffmpeg
def test_cancel_render(samples, tmp_path):
    from eduanimate_core.pipeline import narrate_chapter, render_chapter
    from eduanimate_core.video import RenderCancelled
    s = _script(samples, 0)
    narrate_chapter(s, str(tmp_path), None, "en", silent_mode=True)
    with pytest.raises(RenderCancelled):
        render_chapter(s, str(tmp_path), {"resolution": "720p", "fps": 25, "supersample": 1, "silent_mode": True}, cancel=lambda: True, log=lambda m: None)
    assert not list((tmp_path / "videos").glob("*.mp4")) if (tmp_path / "videos").exists() else True


def test_llm_output_conversion(samples):
    """The cloud LLM path converts model JSON into a validated script (model stubbed)."""
    from eduanimate_core.cloud_pipeline import llm_chapter_script
    res = extract_document(str(samples / "sample_lecture.docx"), "sample_lecture.docx")
    ch = detect_chapters([res])[0]
    ch["chapter_id"] = "ch1"

    class Stub:
        choice = {"model_id": "stub"}

        def generate(self, system, user, n):
            if "introduction" in user and "whole chapter" in user:
                return 'Sure! [{"kind":"introduction","title":"Welcome","narration":"Welcome to speed.","template":"classroom","origin":"supplementary"},' \
                       '{"kind":"summary","title":"Summary","narration":"Speed is distance over time.","on_screen_text":["v = d / t"],"template":"summary","pages":[1]}]'
            return '[{"kind":"formula","title":"Speed formula","narration":"v equals d over t.","formula":"v = d / t",' \
                   '"symbols":[{"symbol":"v","meaning":"speed"}],"template":"formula","pages":[1],"origin":"source"}]'

    s = llm_chapter_script(Stub(), "p1", ch, "en", {"max_new_tokens": 100}, log=lambda m: None)
    assert [x["kind"] for x in s["sections"]] == ["introduction", "formula", "summary"]
    assert s["sections"][1]["formula_data"]["symbols"][0]["meaning"] == "speed"


# ------------------------------------------------------------------ sync, full lines, icons, cleanup
def test_visuals_follow_the_spoken_sentences():
    from eduanimate_core.scenes import build_scene, match_cues
    cues = [{"text": "Now let's look at the steps.", "start": 0.2, "end": 2.0},
            {"text": "Step 1: Load the documents from their sources.", "start": 2.3, "end": 5.0},
            {"text": "Step 2: Split the documents into small chunks.", "start": 5.3, "end": 8.0},
            {"text": "Step 3: Store every chunk in the vector database.", "start": 8.3, "end": 11.0}]
    items = ["Load the documents from their sources.", "Split the documents into small chunks.",
             "Store every chunk in the vector database."]
    assert match_cues(items, cues) == [1, 2, 3]
    sec = {"section_id": "s1", "kind": "detailed_explanation", "title": "Steps", "narration": " ".join(c["text"] for c in cues),
           "on_screen_text": items, "animation_instructions": {"template": "flowchart", "params": {"steps": items}}}
    sc = build_scene(sec, 12.0, "c", "Chapter", cues=cues)
    starts = sorted(sh["anim"]["start"] for sh in sc["shapes"] if sh["type"] == "text" and sh["lines"] and sh["lines"][0][:2] in ("1.", "2.", "3."))
    assert [round(x, 1) for x in starts] == [2.6, 5.6, 8.6]      # each step is written when it is spoken
    token = next(sh for sh in sc["shapes"] if sh["type"] == "token")
    assert token["times"] == [2.3, 5.3, 8.3]


def test_full_lines_instead_of_half_lines():
    from eduanimate_core.scenes import expand_items
    narr = "Speed is the distance an object travels in a given amount of time, so a fast car covers a long distance."
    assert expand_items(["Speed is the distance an object travels in a given amount of time"], narr) == [narr]
    assert expand_items(["Speed is the distance an object travels…"], narr) == [narr]
    assert expand_items(["My own custom text"], narr) == ["My own custom text"]


def test_icons_and_new_shapes_render():
    from eduanimate_core.icons import ICONS, icon_for
    from eduanimate_core.rasterizer import render_still
    from eduanimate_core.svg_export import scene_to_svg
    assert icon_for("Store the chunks in the vector database") == "database"
    assert icon_for("Retrieve the most similar chunks") == "search"
    shapes = [{"type": "icon", "name": n, "x": 20 + (i % 8) * 140, "y": 40 + (i // 8) * 160, "size": 100, "color": "#2563EB",
               "accent": "#F59E0B", "anim": {"type": "pop", "start": 0, "duration": 0.3}} for i, n in enumerate(ICONS)]
    shapes.append({"type": "token", "points": [[100, 600], [600, 600]], "times": [0.5, 2.0], "r": 10, "color": "#F59E0B",
                   "anim": {"type": "fade", "start": 0.5, "duration": 0.3}})
    shapes.append({"type": "text", "x": 10, "y": 680, "lines": ["page 1"], "size": 20, "color": "#000000", "hide_at": 1.0,
                   "anim": {"type": "none"}})
    scene = {"width": 1280, "height": 720, "background": "#FAFAF7", "duration": 3.0, "shapes": shapes}
    a, b = render_still(scene, 0.8, 640, 360, 1), render_still(scene, 2.5, 640, 360, 1)
    assert a.tobytes() != b.tobytes()   # token moved and the hidden text disappeared
    assert "<set attributeName=\"visibility\"" in scene_to_svg(scene)


@needs_ffmpeg
def test_voice_cleanup_keeps_length_and_lowers_noise(tmp_path):
    import math, random, struct, wave as wv
    from eduanimate_core.audio_quality import assess_voice_sample, clean_voice
    r = 24000
    src = tmp_path / "n.wav"
    with wv.open(str(src), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(r)
        fr = bytearray()
        for i in range(8 * r):
            on = (i // 6000) % 3 != 2
            v = (0.3 * math.sin(2 * math.pi * 190 * i / r) if on else 0) + random.uniform(-0.02, 0.02)
            fr += struct.pack("<h", int(max(-1, min(1, v)) * 32767))
        w.writeframes(bytes(fr))
    out = tmp_path / "c.wav"
    clean_voice(str(src), str(out))
    a, b = assess_voice_sample(str(src)), assess_voice_sample(str(out))
    assert a["duration"] == b["duration"]
    assert b["noise_floor_dbfs"] < a["noise_floor_dbfs"] - 6
