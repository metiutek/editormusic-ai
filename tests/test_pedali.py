"""Wah-wah, octaver e plugin VST3. I plugin sono finti: un ``pedalboard`` di prova, ma il processo a parte e' quello vero."""

from __future__ import annotations

import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from medit import analyze, effects, render, vst
from medit.store import EditError

SR = 22050
CTX = {"bpm": 120, "sr": SR, "seed": 1, "t0": 0}


def fx(nome, x, curve=None, ctx=CTX, **p):
    return effects.apply(nome, x, SR, effects.validate(nome, p), ctx, curve)


def tono(hz, s=1.0, amp=0.2):
    return np.stack([amp * np.sin(2 * np.pi * hz * np.arange(int(s * SR)) / SR)] * 2)


def ricco(hz=110.0, s=2.0, amp=0.1):
    return sum(tono(hz * k, s, amp / k) for k in range(1, 40))


def centro(x):
    a = np.abs(np.fft.rfft(x.mean(0) * np.hanning(x.shape[1])))
    return float((a * np.fft.rfftfreq(x.shape[1], 1 / SR)).sum() / a.sum())


def livello(x, hz):
    n = np.arange(x.shape[1]) / SR
    return 2 * abs(np.mean(x.mean(0) * np.hanning(len(n)) * 2 * np.exp(-2j * np.pi * hz * n)))


# ---- wah -------------------------------------------------------------------

def test_wah_a_pedale_si_apre():
    x = ricco()
    tacco, punta = fx("wah", x, mode="pedal", position=0.0), fx("wah", x, mode="pedal", position=1.0)
    assert centro(punta) > 1.6 * centro(tacco)
    mosso = fx("wah", x, {"position": np.linspace(0, 1, x.shape[1])}, mode="pedal")
    q = x.shape[1] // 4
    assert centro(mosso[:, -q:]) > 1.5 * centro(mosso[:, :q])


def test_wah_col_tocco_segue_la_forza():
    piano, forte = ricco(amp=0.004), ricco(amp=0.15)
    assert centro(fx("wah", forte)) > 1.4 * centro(fx("wah", piano))


@pytest.mark.parametrize("p", [{"mode": "auto"}, {"mode": "tempo"}, {"mode": "pedal", "position": 0.0}, {"mode": "pedal", "position": 1.0}])
def test_wah_non_abbassa_la_chitarra(p):
    x = ricco(165.0)
    lufs = lambda y: analyze.loudness(y, SR)["lufs"]  # noqa: E731
    assert abs(lufs(fx("wah", x, **p)) - lufs(x)) < 5


def test_wah_a_tempo_resta_a_tempo_anche_a_pezzi():
    x = ricco(s=4.0)
    intero, meta = fx("wah", x, mode="tempo"), SR * 2
    pezzo = fx("wah", x[:, meta:], ctx={**CTX, "t0": meta}, mode="tempo")
    assert np.corrcoef(intero[0, meta + 2000:], pezzo[0, 2000:])[0, 1] > 0.99


def test_l_ascolto_parte_sulla_griglia_dell_export(store):
    t = store.add_track("midi", "G", "pluck")["id"]
    store.add_melody("E3:0.5 G3:0.5 A3:1 B3:1 E4:1 " * 5, t)
    store.add_effect(t, "wah")
    store.add_effect(t, "compressor", {"threshold_db": -30.0, "ratio": 6.0})
    sr = store.project.sample_rate
    a, n = 4 * sr + 1237, sr
    pezzo = render.render_window(store.project, None, a, n)
    intero = render.render(store.project, None)[:, a:a + n]
    assert np.std(pezzo - intero) < 1e-3 * np.std(intero)


# ---- octaver ---------------------------------------------------------------

@pytest.mark.parametrize("modo", ["clean", "analog"])
def test_octaver_aggiunge_l_ottava_sotto_e_sopra(modo):
    x = tono(220, 2.0)
    sotto = fx("octaver", x, mode=modo, down=1.0)
    assert livello(sotto, 110) > 0.25 * livello(x, 220) and livello(sotto, 220) > 0.5 * livello(x, 220)
    assert livello(x, 110) < 1e-3
    sopra = fx("octaver", x, mode=modo, down=0.0, up=1.0)
    assert livello(sopra, 440) > 0.25 * livello(x, 220)
    assert livello(fx("octaver", x, mode=modo, down=0.0, down2=1.0), 55) > 0.1 * livello(x, 220)


def test_octaver_analogico_riparte_uguale_dopo_un_silenzio():
    x = np.concatenate([tono(196, 0.7), np.zeros((2, SR)), tono(147, 0.7)], axis=1)
    k = int(1.2 * SR) // 32 * 32                          # l'inviluppo lavora a blocchi di 32
    a, b = fx("octaver", x, mode="analog"), fx("octaver", x[:, k:], mode="analog")
    assert np.abs(a[:, k + 200:] - b[:, 200:]).max() < 1e-3


@pytest.mark.parametrize("catena", ["guitar funk wah", "guitar lead amp", "guitar octave fuzz"])
def test_catene_nuove(store, catena):
    t = store.add_track("midi", "G", "pluck")["id"]
    store.add_melody("E3:1 G3:1 A3:1 B3:1", t)
    store.apply_chain(t, catena)
    x = store.render()
    assert np.isfinite(x).all() and -45 < analyze.loudness(x, store.project.sample_rate)["lufs"] < -5


# ---- VST3 ------------------------------------------------------------------

FINTO = '''
import os, sys, time
class P:
    def __init__(s, name, type, label="", range=(None, None, None), valid_values=()):
        s.name, s.type, s.label, s.range, s.valid_values = name, type, label, range, list(valid_values)
class Plugin:
    is_effect = True
    def __init__(s):
        s.__dict__["parameters"] = {"gain": P("Gain", float, "x", (0.0, 4.0, 0.1)), "invert": P("Invert", bool), "voice": P("Voice", str, valid_values=["a", "b"]), "mix_db": P("Mix", float, "dB", (float("-inf"), 6.0, None))}
        s.__dict__.update(gain=1.0, invert=False, voice="a", mix_db=float("-inf"))
    def __setattr__(s, k, v):
        if k == "gain" and not 0 <= v <= 4: raise ValueError("out of range")
        s.__dict__[k] = v
    def __call__(s, x, sr, reset=True):
        print("rumore su stdout")
        return x * s.gain * (-1 if s.invert else 1)
def load_plugin(f):
    print("ciao dal plugin")
    if "Blocca" in f: time.sleep(60)
    if "Cade" in f: os._exit(3)
    p = Plugin()
    if "Synth" in f: Plugin.is_effect = False
    return p
'''


@pytest.fixture
def plugin(tmp_path, monkeypatch):
    lib, d = tmp_path / "finto", tmp_path / "VST3"
    (lib).mkdir()
    (d / "Marca").mkdir(parents=True)
    (lib / "pedalboard.py").write_text(FINTO, encoding="utf-8")
    for n in ("Volume", "Marca/Blocca", "Cade", "Synth"):
        (d / f"{n}.vst3").write_bytes(b"x")
    monkeypatch.setenv("MEDIT_VST_PATH", str(d))
    monkeypatch.setenv("PYTHONPATH", str(lib))
    monkeypatch.setattr(vst, "disponibile", lambda: True)
    vst.chiudi()
    vst._ROTTI.clear()
    vst._PARAMETRI.clear()
    yield d
    vst.chiudi()
    vst._ROTTI.clear()
    vst._PARAMETRI.clear()


def test_vst_elenco_manopole_e_suono(plugin):
    assert list(vst.installati()) == ["Blocca", "Cade", "Synth", "Volume"]
    p = {x["name"]: x for x in vst.parametri("volume")}
    assert p["gain"]["max"] == 4 and p["invert"]["type"] == "bool" and p["voice"]["choices"] == ["a", "b"]
    assert p["mix_db"]["value"] is None and p["mix_db"]["min"] is None        # -inf non esiste in JSON
    x = tono(300, 0.5)
    y = fx("vst", x, plugin="Volume", settings={"gain": 2.0, "invert": True})
    assert np.allclose(y, -2 * x, atol=1e-6)
    assert np.allclose(fx("vst", x, plugin="Volume"), x, atol=1e-6)           # le impostazioni non restano appiccicate
    assert np.allclose(fx("vst", x, plugin="Volume", settings={"gain": 3.0}, mix=0.5), 2 * x, atol=1e-6)


def test_vst_nella_canzone(plugin, store):
    t = store.add_track("midi", "A", "pluck")["id"]
    store.add_melody("A3:2 C4:2", t)
    prima = store.render()
    store.add_effect(t, "vst", {"plugin": "Volume", "settings": {"gain": 0.5}})
    assert np.allclose(store.render(), prima * 0.5, atol=1e-3)
    store.update_effect(t, 0, {"settings": {"invert": True}})
    assert store.project.track(t).effects[0].params["settings"] == {"gain": 0.5, "invert": True}
    store.update_effect(t, 0, {"settings": {}})
    assert store.project.track(t).effects[0].params["settings"] == {}
    for par, dice in (({"plugin": "Boh"}, "installed: Blocca"), ({"plugin": "Volume", "settings": {"x": 1}}, "no parameter"),
                      ({"plugin": "Volume", "settings": {"gain": 9}}, "out of range"), ({"plugin": "Synth"}, "instrument"),
                      ({"plugin": "Volume", "settings": {"gain": [1]}}, "must be")):
        with pytest.raises(EditError, match=dice):
            store.add_effect(t, "vst", par)
    assert len(store.project.track(t).effects) == 1


def test_un_plugin_che_si_blocca_o_cade_non_ferma_la_canzone(plugin, store, monkeypatch):
    t = store.add_track("midi", "A", "pluck")["id"]
    store.add_melody("A3:4", t)
    prima = store.render()
    monkeypatch.setattr(vst, "ATTESA_S", 6.0)
    monkeypatch.setattr(vst._chiama, "__defaults__", (b"", 6.0))
    from medit.model import Effect
    for nome, dice in (("Cade", "crashed"), ("Blocca", "did not answer")):
        store.project.track(t).effects = [Effect("vst", {"plugin": nome})]
        assert np.allclose(store.render(), prima, atol=1e-4)
        s = time.time()
        store.render()                                    # la seconda volta non si aspetta piu'
        assert time.time() - s < 5
        w = [x["message"] for x in analyze.review(store.project, None) if x["code"] == "missing_plugin"]
        assert len(w) == 1 and dice in w[0]
    assert np.allclose(fx("vst", tono(300, 0.2), plugin="Volume", settings={"gain": 2.0}), 2 * tono(300, 0.2), atol=1e-6)


def test_una_canzone_non_puo_caricare_un_file_qualsiasi(plugin, tmp_path):
    (tmp_path / "Cattivo.vst3").write_bytes(b"x")
    for nome in (str(tmp_path / "Cattivo.vst3"), "../Cattivo", "..\\Cattivo.vst3"):
        with pytest.raises(vst.VstError, match="no VST3 plugin"):
            vst.parametri(nome)


def test_senza_pedalboard_lo_dice(store, monkeypatch):
    monkeypatch.setattr(vst, "disponibile", lambda: False)
    t = store.add_track("midi", "A", "pluck")["id"]
    with pytest.raises(EditError, match="pip install pedalboard"):
        store.add_effect(t, "vst", {"plugin": "Volume"})


def test_vst_dalla_ui(plugin):
    from medit import api
    c = TestClient(api.app)
    assert c.get("/api/vst").json()["plugins"][-1] == "Volume"
    assert c.get("/api/vst", params={"name": "Volume"}).json()["params"][0]["name"] == "gain"
    assert c.get("/api/vst", params={"name": "Boh"}).status_code == 400
