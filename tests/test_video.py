"""Video come sorgente audio: se ne estrae la prima traccia audio in un WAV (serve ffmpeg)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from medit import api, audio_io
from medit.store import EditError

FF = audio_io.ffmpeg()
pytestmark = pytest.mark.skipif(not FF, reason="serve ffmpeg")


def _video(dest: Path, audio: bool = True, secondi: float = 2.0) -> Path:
    cmd = [FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s=64x64:d={secondi}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={secondi}", "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "mpeg4", str(dest)]
    subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    return dest


def test_video_diventa_wav(store, tmp_path):
    v = _video(tmp_path / "clip.mp4")
    r = store.add_audio(str(v), bar=1, detect=False)
    a = store.project.assets[-1]
    assert a.path.endswith(".wav") and a.name == "clip"
    assert abs(a.duration - 2.0) < 0.1
    assert r["track_id"] and store.project.track(r["track_id"]).clips
    assert v.is_file()                      # l'originale non si tocca


def test_video_senza_audio(store, tmp_path):
    v = _video(tmp_path / "muto.mkv", audio=False)
    with pytest.raises(EditError, match="no audio track"):
        store.add_audio(str(v), bar=1, detect=False)


def test_upload_video_tiene_solo_l_audio(tmp_path):
    c = TestClient(api.app)
    assert c.post("/api/project/create", json={"name": "t", "bpm": 120, "key": "C",
                                               "path": str(tmp_path / "s.json")}).status_code == 200
    v = _video(tmp_path / "girato.mov")
    with v.open("rb") as f:
        r = c.post("/api/upload", files={"files": ("girato.mov", f, "video/quicktime")}, data={"bar": "1"})
    assert r.status_code == 200, r.text
    s = r.json()
    assert any(a["path"].endswith(".wav") and a["name"].endswith("girato") for a in s["project"]["assets"])
    assert any(t["kind"] == "audio" and t["clips"] for t in s["project"]["tracks"])
    # la copia caricata del video non resta negli asset
    assert [p for p in tmp_path.rglob("*girato.mov")] == [v]


def test_browse_mostra_i_video(tmp_path):
    _video(tmp_path / "a.mp4")
    c = TestClient(api.app)
    voci = c.get("/api/browse", params={"path": str(tmp_path)}).json()["entries"]
    assert any(e["name"] == "a.mp4" and e["kind"] == "video" for e in voci)
