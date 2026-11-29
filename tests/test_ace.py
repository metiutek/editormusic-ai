"""Text to sing e text to music senza ComfyUI: ACE-Step 1.5 installato da medit (simulato),
la voce su una base con ComfyUI (simulato). Mai la GPU, mai la rete."""

import io
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from medit import ace, ai, comfy, separa, uvr
from medit.store import EditError


def _sine(path, seconds=4.0, f=330.0, sr=48000):
    t = np.arange(int(sr * seconds)) / sr
    x = 0.3 * np.sin(2 * np.pi * f * t)
    sf.write(str(path), np.stack([x, x], axis=1).astype(np.float32), sr)
    return Path(path)


@pytest.fixture
def ace_finto(tmp_path, monkeypatch):
    """Un ACE-Step "installato": il Python esiste, i lavori li fa una funzione."""
    py = tmp_path / "ace_python.exe"
    py.write_bytes(b"")
    monkeypatch.setenv("MEDIT_ACESTEP_PYTHON", str(py))
    lavori = []

    def esegui(model, params, outdir, timeout=0):
        lavori.append({"model": model, **params})
        return _sine(Path(outdir) / "out.wav", 4.0, 523.25), {"vram_gb": 4.0, "offload": True, "lm": None}

    monkeypatch.setattr(ace, "esegui", esegui)
    return lavori


def _canzone(store):
    store.structure([{"name": "verse", "bars": 2, "lyrics": "under neon rain"},
                     {"name": "chorus", "bars": 2, "lyrics": "we never sleep"}])
    store.add_track(kind="midi", name="Keys", sound="piano", role="chords")
    store.add_chords("Am F C G", track="Keys", bar=1)


# ---- scelta del motore ---------------------------------------------------


def test_auto_uses_acestep_without_comfyui(ace_finto):
    assert ai.scegli("auto", "song") == "acestep"
    assert ai.scegli("auto", "vocals") == "acestep"
    assert ai.status()["acestep"]["ok"] is True


def test_online_services_cannot_sing_over_a_backing():
    with pytest.raises(ai.AIError, match="local engine"):
        ai.scegli("elevenlabs", "vocals")


def test_acestep_not_installed_says_how():
    with pytest.raises(ai.AIError, match="install"):
        ai.scegli("acestep", "song")
    st = ace.stato()
    assert st["ok"] is False and "medit acestep install" in st["hint"]


# ---- parametri e processo ------------------------------------------------


def test_lego_parameters():
    p = ace.parametri_vocals("b.wav", "male soul vocal", "[Verse]\nla", 92.4, "A minor", 4, "it", 5, 32)
    assert p["task_type"] == "lego" and p["src_audio"] == "b.wav"
    assert p["instruction"] == "Generate the VOCALS track based on the audio context:"
    assert p["bpm"] == 92 and p["vocal_language"] == "it" and p["inference_steps"] == 32
    assert ace.parametri_vocals("b.wav", "x", "", 90, "C major", 4, "xx", 1, 8, "guitar")["vocal_language"] == "unknown"
    with pytest.raises(ace.AceError):
        ace.parametri_vocals("b.wav", "x", "", 90, "C major", 4, "en", 1, 8, "kazoo")
    s = ace.parametri_song("pop", "", 30, 120, "C major", 4, "en", -1)
    assert s["task_type"] == "text2music" and s["lyrics"] == "[Instrumental]" and s["duration"] == 30.0


def test_runner_script_compiles():
    compile(ace._SCRIPT, "acestep_runner", "exec")


def test_esegui_reads_the_runner_output(tmp_path, monkeypatch):
    py = tmp_path / "py.exe"
    py.write_bytes(b"")
    monkeypatch.setenv("MEDIT_ACESTEP_PYTHON", str(py))
    visto = {}

    def run(cmd, cwd=None, capture_output=True, timeout=0, check=False, env=None):
        job = json.loads(Path(cmd[3]).read_text(encoding="utf-8"))
        visto.update(job=job, cwd=cwd)
        f = _sine(Path(job["out"]) / "a.wav", 1.0)

        class R:
            returncode = 0
            stdout = ('MEDIT_INFO {"vram_gb": 4.0, "offload": true, "lm": null}\n'
                      f"MEDIT_OUT {json.dumps([str(f)])}\n").encode()
            stderr = b"loading..."
        return R()

    monkeypatch.setattr(ace.subprocess, "run", run)
    f, info = ace.esegui(ace.MODELLO_VOCALS, {"task_type": "lego"}, tmp_path / "out")
    assert f.is_file() and info["vram_gb"] == 4.0
    assert visto["job"]["model"] == "acestep-v15-base" and visto["job"]["lm"] == "auto"
    assert not list((tmp_path / "out").glob("job_*.json"))   # il file del lavoro non resta


def test_esegui_reports_the_error(tmp_path, monkeypatch):
    py = tmp_path / "py.exe"
    py.write_bytes(b"")
    monkeypatch.setenv("MEDIT_ACESTEP_PYTHON", str(py))

    class R:
        returncode, stdout, stderr = 1, b"", b"torch.OutOfMemoryError: CUDA out of memory"

    monkeypatch.setattr(ace.subprocess, "run", lambda *a, **k: R())
    with pytest.raises(ace.AceError, match="shorter section"):
        ace.esegui(ace.MODELLO_SONG, {}, tmp_path / "out")


def test_install_runs_uv_sync_in_the_source(tmp_path, monkeypatch):
    comandi = []
    root = tmp_path / "home" / "acestep" / "ACE-Step-1.5"

    def esegui(cmd, stampa, cwd=None):
        comandi.append((cmd, cwd))
        if "clone" in cmd:
            root.mkdir(parents=True)
            (root / "pyproject.toml").write_text("[project]", encoding="utf-8")
        if cmd[-1] == "sync":
            v = root / ".venv" / ("Scripts" if sys.platform == "win32" else "bin")
            v.mkdir(parents=True)
            (v / ("python.exe" if sys.platform == "win32" else "python")).write_bytes(b"")

    monkeypatch.delenv("MEDIT_ACESTEP_PYTHON")
    monkeypatch.setattr(ace, "_esegui", esegui)
    monkeypatch.setattr(ace.shutil, "which", lambda n: f"/bin/{n}")
    st = ace.installa(stampa=lambda r: None)
    assert st["ok"] is True
    assert comandi[0][0][1] == "clone" and comandi[1][0] == ["/bin/uv", "sync"] and comandi[1][1] == root
    assert comandi[2][0][1:] == ["-m", "acestep.model_downloader"]


# ---- text to music --------------------------------------------------------


def test_generate_song_with_acestep(store, ace_finto):
    store.structure([{"name": "verse", "bars": 4, "lyrics": "hello"}])
    r = store.generate_song("synthwave, male vocal")
    assert r["backend"] == "acestep" and r["lyrics_used"]
    j = ace_finto[0]
    assert j["model"] == "acestep-v15-turbo" and j["lyrics"] == "[Verse]\nhello" and j["keyscale"] == "A minor"
    assert store.project.tracks[0].kind == "audio"
    assert not list((store.assets_dir() / "ai_tmp").glob("*/out.wav"))   # niente avanzi


def test_generate_audio_with_acestep_is_instrumental(store, ace_finto):
    r = store.generate_audio("lofi piano loop", bars=2, backend="acestep")
    assert r["backend"] == "acestep" and r["bars"] == 2
    assert ace_finto[0]["instrumental"] is True and ace_finto[0]["duration"] >= 10


# ---- text to sing ---------------------------------------------------------


def test_vocals_over_the_song(store, ace_finto):
    _canzone(store)
    passi = len(store._undo)
    r = store.generate_vocals("airy female pop vocal", bar=3, bars=2)
    j = ace_finto[0]
    assert j["model"] == "acestep-v15-base" and j["task_type"] == "lego"
    assert j["lyrics"] == "[Chorus]\nwe never sleep"          # solo le sezioni in quel tratto
    sf_info = sf.info(j["src_audio"]) if Path(j["src_audio"]).exists() else None
    assert sf_info is None                                       # la base temporanea e' stata pulita
    assert r["backend"] == "acestep" and r["bar"] == 3 and r["isolated"] is False and "warning" not in r
    t = store.project.track(r["track_id"])
    assert t.role == "vocal" and t.clips[0].start == pytest.approx(8.0)
    assert t.clips[0].length <= 8.0 + 1e-6
    assert store.project.tracks[0].name == "Keys"               # la base non si tocca
    assert len(store._undo) == passi + 1


def test_vocals_over_an_audio_clip(store, ace_finto, tmp_path):
    c = store.add_audio(path=str(_sine(tmp_path / "beat.wav", 6.0, 220)), bar=2)
    r = store.generate_vocals("rap vocal", lyrics="[Verse]\nyo", clip=c["id"])
    assert r["over"] and store.project.track(r["track_id"]).clips[0].start == pytest.approx(4.0)
    assert ace_finto[0]["lyrics"] == "[Verse]\nyo"


def test_other_parts_over_the_backing(store, ace_finto):
    _canzone(store)
    r = store.generate_vocals("funky clean electric guitar", part="guitar")
    assert ace_finto[0]["instruction"].startswith("Generate the GUITAR track")
    assert r["part"] == "guitar" and store.project.track(r["track_id"]).role == ""


def test_vocals_need_lyrics_and_a_backing(store, ace_finto):
    with pytest.raises(EditError, match="silent|empty"):
        store.generate_vocals("soul vocal", lyrics="la la")
    store.add_track(kind="midi", name="Keys", sound="piano", role="chords")
    store.add_chords("Am F C G", track="Keys", bar=1)
    with pytest.raises(EditError, match="no lyrics"):
        store.generate_vocals("soul vocal")
    assert not ace_finto


def test_result_that_doubles_the_backing_is_isolated(store, tmp_path, monkeypatch):
    """Se il risultato contiene ancora la base, si separa la voce (qui con UVR simulato)."""
    py = tmp_path / "ace_python.exe"
    py.write_bytes(b"")
    monkeypatch.setenv("MEDIT_ACESTEP_PYTHON", str(py))

    def esegui(model, params, outdir, timeout=0):
        f = Path(outdir) / "mix.wav"
        shutil.copyfile(params["src_audio"], f)                 # "rifa'" la base
        return f, {}

    monkeypatch.setattr(ace, "esegui", esegui)
    _canzone(store)
    r = store.generate_vocals("pop vocal", backend="acestep")
    assert r["isolated"] is False and r["backing_similarity"] > 0.9 and "warning" in r

    uvr_py = tmp_path / "uvr_python.exe"
    uvr_py.write_bytes(b"")
    monkeypatch.setenv("MEDIT_UVR_PYTHON", str(uvr_py))

    def separa_finto(src, outdir, model=None, timeout=0):
        outdir.mkdir(parents=True, exist_ok=True)
        return {"Vocals": _sine(outdir / "v.wav", 2.0, 880), "Instrumental": _sine(outdir / "i.wav", 2.0, 110)}

    monkeypatch.setattr(uvr, "separa", separa_finto)
    r2 = store.generate_vocals("pop vocal", backend="acestep")
    assert r2["isolated"] is True and "warning" not in r2


# ---- ComfyUI ----------------------------------------------------------------


def test_comfy_vocals_workflow_starts_from_the_backing():
    wf = comfy.workflow_vocals("ace.safetensors", "medit/b.wav", "soul, vocals", "[Verse]\nla", 20, 90, "C major", 4,
                               "en", 3, denoise=0.6)
    tipi = {v["class_type"] for v in wf.values()}
    assert {"LoadAudio", "VAEEncodeAudio", "ReferenceTimbreAudio", "TextEncodeAceStepAudio1.5"} <= tipi
    assert "EmptyAceStep1.5LatentAudio" not in tipi
    k = wf["6"]["inputs"]
    assert k["latent_image"] == ["10", 0] and k["denoise"] == 0.6 and k["positive"] == ["11", 0]
    assert wf["3"]["inputs"]["generate_audio_codes"] is False and wf["9"]["inputs"]["audio"] == "medit/b.wav"
    senza = comfy.workflow_vocals("a", "b.wav", "x", "y", 10, 90, "C major", 4, "en", 1, timbre=False)
    assert "11" not in senza and senza["6"]["inputs"]["positive"] == ["3", 0]


def _comfy_acceso(monkeypatch):
    monkeypatch.setattr(comfy, "available", lambda timeout=1.5: True)
    monkeypatch.setattr(comfy, "status", lambda: {"ok": True, "url": "x", "song_model": "ace.safetensors",
                                                  "audio_model": None})


def test_comfy_vocals_need_a_separator(store, monkeypatch):
    _comfy_acceso(monkeypatch)
    monkeypatch.setattr(comfy, "generate_vocals", lambda backing, *a, **k: backing)
    _canzone(store)
    with pytest.raises(EditError, match="stem separator"):
        store.generate_vocals("pop vocal")
    assert all(t.name == "Keys" for t in store.project.tracks)


def test_comfy_vocals_keep_only_the_voice(store, tmp_path, monkeypatch):
    _comfy_acceso(monkeypatch)
    preso = {}

    def genera(backing, tags, lyrics, seconds, bpm, keyscale, time_sig=4, language="en", s=None):
        preso.update(tags=tags, lyrics=lyrics, seconds=seconds, wav=sf.info(io.BytesIO(backing)).frames)
        return backing

    monkeypatch.setattr(comfy, "generate_vocals", genera)
    dpy = tmp_path / "demucs.exe"
    dpy.write_bytes(b"")
    monkeypatch.setenv("MEDIT_DEMUCS_PYTHON", str(dpy))

    def demucs(src, outdir, two_stems=False, model="htdemucs", timeout=0):
        assert two_stems
        outdir.mkdir(parents=True, exist_ok=True)
        return {"vocals": _sine(outdir / "vocals.wav", 2.0, 660), "no_vocals": _sine(outdir / "nv.wav", 2.0, 110)}

    monkeypatch.setattr(separa, "separa", demucs)
    _canzone(store)
    r = store.generate_vocals("pop vocal")
    assert r["backend"] == "comfyui" and r["isolated"] is True
    assert preso["tags"].endswith("vocals") and preso["seconds"] > 3
    assert "[Verse]\nunder neon rain" in preso["lyrics"]


# ---- dalla UI ----------------------------------------------------------------


def test_api_installs_acestep_in_the_background(tmp_path, monkeypatch):
    import time

    from fastapi.testclient import TestClient
    from medit import api

    def installa(stampa=print, scarica_modelli=True):
        stampa("$ uv sync")
        stampa("Resolved 180 packages")
        return ace.stato()

    monkeypatch.setattr(ace, "installa", installa)
    c = TestClient(api.app)
    assert c.post("/api/ai/acestep/vocals").status_code == 400          # prima va installato
    r = c.post("/api/ai/acestep/install").json()
    assert r["job"]["action"] == "install"
    for _ in range(50):
        st = c.get("/api/ai/acestep").json()
        if not st["job"]["running"]:
            break
        time.sleep(0.05)
    assert st["job"]["done"] and "Resolved 180 packages" in st["job"]["log"]
    assert c.post("/api/ai/acestep/nope").status_code == 404
    c.post("/api/project/create", json={"name": "t", "path": str(tmp_path / "s.json")})
    assert c.post("/api/op/generate_vocals", json={"prompt": "pop vocal"}).status_code == 400
