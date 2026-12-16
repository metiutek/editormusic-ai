"""API della UI: stesse operazioni dello Store, audio WAV, stato."""

import io

import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from medit import api


@pytest.fixture
def client(tmp_path):
    c = TestClient(api.app)
    r = c.post("/api/project/create", json={"name": "t", "bpm": 120, "key": "C", "path": str(tmp_path / "s.json")})
    assert r.status_code == 200
    return c


def test_state_lists_everything(client):
    s = client.get("/api/state").json()
    assert s["project"]["bpm"] == 120
    assert any(e["name"] == "reverb" for e in s["effects"])
    assert any(x["name"] == "808" for x in s["sounds"])
    assert "trap" in s["theory"]["drum_genres"]


def test_ops_and_errors(client):
    r = client.post("/api/op/add_chords", json={"progression": "C Am F G"})
    assert r.status_code == 200 and r.json()["project"]["tracks"][0]["name"] == "Chords"
    r = client.post("/api/op/set_track", json={"track": "nope", "volume_db": 1})
    assert r.status_code == 400 and "tracks:" in r.json()["detail"]
    assert client.post("/api/op/save", json={}).status_code == 404
    r = client.post("/api/op/undo", json={})
    assert r.json()["project"]["tracks"] == []


def test_audio_is_a_wav(client):
    client.post("/api/op/add_drums", json={"genre": "pop", "bars": 1})
    r = client.get("/api/audio")
    assert r.headers["content-type"] == "audio/wav"
    x, sr = sf.read(io.BytesIO(r.content))
    assert sr == 44100 and x.shape[1] == 2 and abs(x).max() > 0.05
    r = client.get("/api/note", params={"track": "Drums", "pitch": 38})
    assert r.status_code == 200 and len(r.content) > 1000


def test_peaks_of_audio_clip(client, tone_wav):
    r = client.post("/api/op/add_audio", json={"path": tone_wav})
    asset = r.json()["result"]["asset"]
    p = client.get(f"/api/peaks/{asset}").json()
    assert len(p["peaks"]) > 100 and max(p["peaks"]) > 0.4


def test_export_endpoint(client, tmp_path):
    client.post("/api/op/add_chords", json={"progression": "C"})
    r = client.post("/api/export", json={"path": str(tmp_path / "o.wav")})
    assert r.status_code == 200 and (tmp_path / "o.wav").exists()


def test_non_local_host_refused(client):
    api._consenti("127.0.0.1")
    try:
        r = client.get("/api/state", headers={"host": "evil.example"})
        assert r.status_code == 403
    finally:
        api._host_consentiti.clear()


def test_client_disconnects_are_silent():
    chiamate = []

    class Loop:
        def default_exception_handler(self, ctx):
            chiamate.append(ctx)

    api._connessioni_chiuse(Loop(), {"exception": ConnectionResetError(10054, "reset")})
    api._connessioni_chiuse(Loop(), {"exception": ConnectionAbortedError()})
    assert chiamate == []
    api._connessioni_chiuse(Loop(), {"exception": ValueError("vero errore")})
    assert len(chiamate) == 1


def _wav(sec=1.0, sr=44100):
    import numpy as np

    buf = io.BytesIO()
    t = np.arange(int(sr * sec)) / sr
    sf.write(buf, np.sin(2 * np.pi * 220 * t) * 0.3, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def test_record_creates_vocal_track_then_adds_takes(client):
    r = client.post("/api/record", files={"file": ("take.wav", _wav(), "audio/wav")}, data={"bar": "2.5"})
    assert r.status_code == 200, r.text
    s = r.json()
    t = s["project"]["tracks"][0]
    assert t["name"] == "Vocals" and t["kind"] == "audio"
    c = t["clips"][0]
    assert c["name"] == "Take 1" and abs(c["bar"] - 2.5) < 1e-6
    assert s["result"]["track_id"] == t["id"]
    # seconda ripresa sulla stessa traccia
    r = client.post("/api/record", files={"file": ("take.wav", _wav(), "audio/wav")}, data={"bar": "1", "track": t["id"]})
    t = r.json()["project"]["tracks"][0]
    assert sorted(c["name"] for c in t["clips"]) == ["Take 1", "Take 2"] and len(r.json()["project"]["tracks"]) == 1
    # un solo undo toglie la ripresa (e la prima volta anche la traccia nuova)
    client.post("/api/op/undo", json={})
    client.post("/api/op/undo", json={})
    assert client.get("/api/state").json()["project"]["tracks"] == []


def test_record_on_midi_track_makes_a_new_audio_track(client):
    client.post("/api/op/add_chords", json={"progression": "C"})
    midi = client.get("/api/state").json()["project"]["tracks"][0]["id"]
    r = client.post("/api/record", files={"file": ("take.wav", _wav(), "audio/wav")}, data={"track": midi})
    kinds = [t["kind"] for t in r.json()["project"]["tracks"]]
    assert kinds == ["midi", "audio"]


def test_overlapping_take_goes_on_a_new_track_below(client):
    r = client.post("/api/record", files={"file": ("take.wav", _wav(4.0), "audio/wav")}, data={"bar": "1"})
    v = r.json()["result"]["track_id"]
    client.post("/api/op/add_chords", json={"progression": "C"})
    r = client.post("/api/record", files={"file": ("take.wav", _wav(2.0), "audio/wav")}, data={"bar": "2", "track": v})
    tr = r.json()["project"]["tracks"]
    assert [t["name"] for t in tr] == ["Vocals", "Vocals 2", "Chords"]
    assert len(tr[0]["clips"]) == 1 and tr[1]["clips"][0]["name"] == "Take 2"
    assert r.json()["result"]["track_id"] == tr[1]["id"]
    # niente sovrapposizione: stessa traccia
    r = client.post("/api/record", files={"file": ("take.wav", _wav(1.0), "audio/wav")}, data={"bar": "5", "track": v})
    assert len(r.json()["project"]["tracks"][0]["clips"]) == 2


def test_il_primo_pezzo_non_rilancia_il_prerender(client, monkeypatch):
    # la frequenza del play e' quella della canzone: niente pre-render rifatto da capo
    client.post("/api/op/add_drums", json={"genre": "pop", "bars": 1})
    api.S.sr_play = None
    chiamate = []
    monkeypatch.setattr(api.S, "prerender", lambda: chiamate.append(1))
    assert client.get("/api/chunk?start=0&dur=0.5").status_code == 200
    assert chiamate == []
    assert client.get("/api/chunk?start=0&dur=0.5&sr=22050").status_code == 200
    assert chiamate == [1]


def test_il_play_non_aspetta_i_render_lunghi(client):
    # prima /api/chunk prendeva il render_lock di analisi, export e /api/audio: un'analisi di
    # 22 s dava 13 s di silenzio col cursore che andava avanti (misurato)
    import threading

    client.post("/api/op/add_drums", json={"genre": "pop", "bars": 1})
    risposta = {}
    with api.S.render_lock:          # come un'analisi in corso
        t = threading.Thread(target=lambda: risposta.update(r=client.get("/api/chunk?start=0&dur=0.5")))
        t.start()
        t.join(30)
        assert not t.is_alive(), "il pezzo aspetta il render lungo"
    assert risposta["r"].status_code == 200


def test_progetti_e_raccolte_dalla_ui(client, tmp_path):
    # la schermata dei progetti: raccolta nuova, canzone dentro, rinomina della canzone aperta,
    # cestino e ripristino. La canzone aperta segue i suoi file.
    r = client.post("/api/raccolte", json={"name": "EP", "folder": str(tmp_path / "EP"), "description": "lo-fi"})
    assert r.status_code == 200 and r.json()["collections"][0]["name"] == "EP"
    r = client.post("/api/raccolta/canzone", json={"collection": str(tmp_path / "EP"), "bpm": 85})
    assert r.status_code == 200
    path = r.json()["path"]
    assert path.endswith(("Song 1.json")) and r.json()["project"]["bpm"] == 85
    client.post("/api/op/add_drums", json={"genre": "pop", "bars": 1})
    r = client.post("/api/progetti/rinomina", json={"path": path, "name": "Rain"})
    assert r.status_code == 200, r.text
    nuovo = r.json()["result"]["path"]
    assert nuovo.endswith(("Rain.json")) and client.get("/api/project").json()["path"] == nuovo
    assert client.get("/api/project").json()["project"]["name"] == "Rain"
    assert [s["name"] for s in client.get("/api/progetti").json()["recent"]][:1] == ["Rain"]
    info = client.get("/api/raccolta", params={"path": str(tmp_path / "EP")}).json()
    assert [s["name"] for s in info["songs"]] == ["Rain"] and info["description"] == "lo-fi"
    r = client.post("/api/raccolta/modifica", json={"path": str(tmp_path / "EP"), "memory": "# x\n\n## mix\n- dusty drums\n"})
    assert r.status_code == 200
    from medit import raccolte
    assert "dusty drums" in raccolte.contesto(nuovo)
    # eliminare la canzone aperta: l'editor passa a una canzone nuova, il ripristino la riporta
    r = client.post("/api/progetti/elimina", json={"path": nuovo})
    assert r.status_code == 200 and r.json()["path"] is None
    voce = client.get("/api/progetti/cestino").json()[0]
    assert voce["name"] == "Rain"
    r = client.post("/api/progetti/cestino/ripristina", json={"id": voce["id"]})
    assert r.status_code == 200 and r.json()["result"]["path"] == nuovo
    assert client.post("/api/progetti/rinomina", json={"path": str(tmp_path / "nope.json"), "name": "x"}).status_code == 400


def test_sfoglia_nasconde_i_file_compagni(client, tmp_path):
    (tmp_path / "a.json").write_text('{"tracks": []}', encoding="utf-8")
    (tmp_path / "a.chat.json").write_text("{}", encoding="utf-8")
    (tmp_path / "a.versions").mkdir()
    nomi = [e["name"] for e in client.get("/api/browse", params={"path": str(tmp_path)}).json()["entries"]]
    assert "a.json" in nomi and "a.chat.json" not in nomi and "a.versions" not in nomi


def test_il_pezzo_non_aspetta_la_voce_lenta(client, monkeypatch):
    # un motore di canto lento: il pezzo arriva subito con la guida (e non resta in cache), poi
    # l'evento "voice" dice al player di rifarlo e il pezzo nuovo ha la voce vera
    import numpy as np

    from medit import canto

    monkeypatch.setitem(canto.MOTORI, "lento",
                        lambda pt, par, sr, seme=0: np.full(int(len(pt["f0"]) * canto.FRAME * sr), 0.25))
    monkeypatch.setattr(canto, "ASINCRONI", {"lento"})
    canto._CACHE.clear()
    api.S._cache.clear()
    eventi = []
    monkeypatch.setattr(api.S, "publish", lambda ev: eventi.append(ev))
    assert client.post("/api/op/sing", json={"text": "1 | can-to | A3:1 C4:2"}).status_code == 200
    t = next(t for t in api.S.store.project.tracks if t.instrument and t.instrument.type == "voice")
    t.instrument.params["engine"] = "lento"
    r = client.get("/api/chunk?start=0&dur=2")
    assert r.status_code == 200 and int(r.headers["X-Voice-Pending"]) > 0
    assert not any(k[0] == "chunk" for k in api.S._cache)
    assert canto.attendi_coda(10)
    assert any(ev["type"] == "voice" and ev["t0"] == 0.0 for ev in eventi)
    r = client.get("/api/chunk?start=0&dur=2")
    assert r.headers["X-Voice-Pending"] == "0" and any(k[0] == "chunk" for k in api.S._cache)
    canto._CACHE.clear()


def test_la_voce_si_sceglie_dai_modelli_di_applio(client, monkeypatch):
    # nel pannello del suono "Voice" elenca la voce del voicebank, auto e i modelli RVC dell'utente;
    # i parametri a testo della voce non mostrano piu' le forme d'onda del synth
    from medit import voce
    monkeypatch.setattr(voce, "modelli", lambda: [{"name": "paolo", "pth": "p.pth", "index": ""}])
    v = client.get("/api/state").json()["instruments"]["voice"]
    assert v["timbre"]["choices"] == ["", "auto", "paolo"]
    assert v["engine"]["choices"][0] == "auto" and "guide" in v["engine"]["choices"]
    assert "saw" not in v["language"]["choices"]
    assert client.get("/api/state").json()["instruments"]["synth"]["osc1"]["choices"][0] == "saw"


def test_browse_disco_illeggibile(client, tmp_path, monkeypatch):
    """Un'unita' con file system sconosciuto (WinError 1005) non deve rompere il file browser."""
    import pathlib

    vero = pathlib.Path.exists

    def exists(self, *a, **k):
        if len(str(self)) <= 3 and str(self).endswith(":\\"):
            raise OSError(1005, "The volume does not contain a recognized file system")
        return vero(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "exists", exists)
    r = client.get(f"/api/browse?path={tmp_path}")
    assert r.status_code == 200
    assert r.json()["roots"]
