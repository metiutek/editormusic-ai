"""Strumenti veri: lettura SFZ, campionatore, libreria, esecutori, amplificatore. Solo campioni sintetici."""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pytest
import soundfile as sf

from medit import analyze, campioni, effects, esecutori, libreria, presets, render, sfz, synth
from medit.model import Note, to_dict
from medit.store import EditError

SR = 22050


def tono(hz, s=1.0, amp=0.3, sr=SR):
    return (amp * np.sin(2 * np.pi * hz * np.arange(int(s * sr)) / sr)).astype(np.float32)


def metti(id_, testo, files, **m):
    """Uno strumento finto gia' installato."""
    d = campioni.cartella() / id_
    d.mkdir(parents=True, exist_ok=True)
    for nome, x in files.items():
        sf.write(str(d / nome), x, SR, subtype="FLOAT")
    (d / "i.sfz").write_text(testo, encoding="utf-8")
    man = {"sound": id_, "category": "keys", "programs": {"sustain": "i.sfz"}, "default": "sustain", **m}
    (d / campioni.MANIFESTO).write_text(json.dumps(man), encoding="utf-8")
    campioni.svuota()
    return {"instrument": id_}


def suona(par, ev, s=1.5, start=0, sr=SR, seed=0):
    return campioni.suona(par, ev, int(s * sr), sr, seed, start)


def hz(x, sr=SR):
    y = x.mean(0) if x.ndim == 2 else x
    f = np.abs(np.fft.rfft(y * np.hanning(len(y)), 1 << 18))
    return np.fft.rfftfreq(1 << 18, 1 / sr)[int(f.argmax())]


def rms(x):
    return float(np.sqrt(np.mean(np.square(x))))


# ---- SFZ -------------------------------------------------------------------

def test_sfz_eredita_e_include():
    testi = {"a.sfz": '#define $V 5\n<control> default_path=S/ set_cc7=90\n<global> ampeg_release=0.$V // nota\n'
                      '<group> lovel=1 hivel=60\n#include "b.sfz"\n<group> lovel=61\n<region> sample=due suoni.wav key=c#4\n'
                      '<curve> curve_index=9 v000=0 v127=0.5',
             "b.sfz": "<region> sample=uno.wav lokey=60 hikey=61 /* via */ pitch_keycenter=60"}
    d = sfz.leggi("a.sfz", testi.__getitem__)
    a, b = d["regions"]
    assert a["_path"] == "S/uno.wav" and a["hivel"] == "60" and a["ampeg_release"] == "0.5" and a["pitch_keycenter"] == "60"
    assert b["_path"] == "S/due suoni.wav" and "hivel" not in b and sfz.nota(b["pitch_keycenter"]) == 61
    assert d["curves"] == {9: {0: 0.0, 127: 0.5}} and d["control"]["set_cc7"] == "90"


@pytest.mark.parametrize("cattivo", ["../../fuori.wav", "C:/Windows/x.wav", "/etc/passwd"])
def test_sfz_non_esce_dalla_cartella(cattivo):
    with pytest.raises(sfz.SfzError):
        sfz.leggi("a.sfz", {"a.sfz": f"<region> sample={cattivo}"}.__getitem__)


# ---- campionatore ----------------------------------------------------------

def test_intonazione_e_strati():
    p = metti("a", "<global> amp_veltrack=0\n<region> sample=p.wav hivel=80 pitch_keycenter=69\n"
                   "<region> sample=f.wav lovel=81 pitch_keycenter=69", {"p.wav": tono(440), "f.wav": tono(880)})
    assert hz(suona(p, [(0, SR, 69.0, 50)])) == pytest.approx(440, abs=1)
    assert hz(suona(p, [(0, SR, 69.0, 110)])) == pytest.approx(880, abs=1)     # forte = un'altra registrazione
    assert hz(suona(p, [(0, SR, 76.0, 50)])) == pytest.approx(659.3, abs=1.5)


def test_salire_di_altezza_non_fa_aliasing():
    p = metti("a", "<region> sample=a.wav pitch_keycenter=60", {"a.wav": tono(7000)})
    alto = suona(p, [(0, SR // 3, 72.0, 127)], 0.4)       # 14 kHz non ci sta: deve sparire, non tornare giu' a 8 kHz
    assert rms(alto) < 0.02 * rms(suona(p, [(0, SR // 3, 60.0, 127)], 0.4))


def test_round_robin_a_turno_e_uguale_a_pezzi():
    files = {f"{i}.wav": tono(300 * i, 0.2) for i in (1, 2, 3)}
    p = metti("a", "".join(f"<region> sample={i}.wav key=60 seq_length=3 seq_position={i} loop_mode=one_shot\n" for i in (1, 2, 3)), files)
    ev = [(int(i * 0.3 * SR), 2000, 60.0, 100) for i in range(5)]
    intero = suona(p, ev)
    freq = [hz(intero[:, int(i * 0.3 * SR):int((i * 0.3 + 0.2) * SR)]) for i in range(5)]
    assert freq == pytest.approx([300, 600, 900, 300, 600], abs=8)
    a = int(0.75 * SR)
    np.testing.assert_allclose(suona(p, ev, 0.75, a)[:, :SR // 2], intero[:, a:a + SR // 2], atol=1e-6)


def test_random_mai_due_volte_di_fila():
    p = metti("a", "<region> sample=1.wav hirand=0.5 loop_mode=one_shot\n<region> sample=2.wav lorand=0.5 loop_mode=one_shot",
              {"1.wav": tono(300, 0.1), "2.wav": tono(600, 0.1)})
    pp = {**synth.SAMPLED_DEFAULTS, **p, "_sr": SR}
    scelte = [v[2].path for v in campioni._voci([(i * 5000, 100, 60.0, 90) for i in range(12)], pp, 3)]
    assert len(scelte) == 12 and len(set(scelte)) == 2
    assert not any(a == b == c for a, b, c in zip(scelte, scelte[1:], scelte[2:]))


def test_hat_chiuso_strozza_quello_aperto():
    p = metti("a", "<region> sample=o.wav key=46 group=1 off_by=1 loop_mode=one_shot\n"
                   "<region> sample=c.wav key=42 group=1 off_by=1 loop_mode=one_shot",
              {"o.wav": tono(3000, 1.0), "c.wav": tono(900, 0.05)}, category="drums")
    libero, chiuso = suona(p, [(0, 100, 46.0, 100)]), suona(p, [(0, 100, 46.0, 100), (SR // 4, 100, 42.0, 100)])
    coda = slice(int(0.4 * SR), int(0.8 * SR))
    assert rms(chiuso[:, coda]) < 0.01 * rms(libero[:, coda])


def test_rilascio_giro_e_smorzatore():
    p = metti("a", "<group> ampeg_release=0.05 loop_mode=loop_continuous loop_start=2205 loop_end=6614\n<region> sample=a.wav\n"
                   "<group> trigger=release loop_mode=one_shot\n<region> sample=r.wav", {"a.wav": tono(500, 0.4), "r.wav": tono(2000, 0.1)})
    x = suona(p, [(0, SR, 60.0, 110)], 2)
    tenuta, dopo = x[:, int(0.6 * SR):int(0.95 * SR)], x[:, SR:int(1.1 * SR)]
    assert rms(tenuta) > 0.05 and hz(tenuta) == pytest.approx(500, abs=3)       # oltre la fine del file
    assert rms(suona({**p, "release_noise": 0}, [(0, SR, 60.0, 110)], 2)[:, int(1.06 * SR):]) < 0.1 * rms(dopo)


def test_legato_e_glide():
    p = metti("a", "<region> sample=a.wav pitch_keycenter=60 ampeg_release=0.05", {"a.wav": tono(400, 3)})
    ev = [(0, int(0.55 * SR), 60.0, 100), (SR // 2, SR // 2, 72.0, 100)]
    m = suona({**p, "glide": 0.2}, ev)
    meta = hz(m[:, int(0.57 * SR):int(0.63 * SR)])
    assert 430 < meta < 770 and hz(m[:, int(0.75 * SR):SR]) == pytest.approx(800, abs=6)
    staccato = suona(p, [(0, SR // 4, 60.0, 100), (SR // 2, SR // 2, 72.0, 100)])
    np.testing.assert_allclose(suona({**p, "glide": 0.2}, [(0, SR // 4, 60.0, 100), (SR // 2, SR // 2, 72.0, 100)]), staccato, atol=1e-6)


def test_articolazione_per_nota(store):
    metti("viole", "<region> sample=a.wav", {"a.wav": tono(300)}, category="strings", programs={"sustain": "i.sfz", "pizzicato": "p.sfz"})
    d = campioni.cartella() / "viole"
    (d / "p.sfz").write_text("<region> sample=b.wav", encoding="utf-8")
    sf.write(str(d / "b.wav"), tono(1200), SR)
    campioni.svuota()
    store.add_track(sound="viole", name="V")
    store.add_clip("V", bars=1, notes=[{"pitch": 60, "start": 0, "length": 1}, {"pitch": 60, "start": 2, "length": 1, "expr": "pizz"}])
    x = render.render(store.project, None)
    assert hz(x[:, 2000:9000]) == pytest.approx(300, abs=4) and hz(x[:, SR + 2000:SR + 9000]) == pytest.approx(1200, abs=4)
    with pytest.raises(EditError, match="sustain, pizzicato"):
        store.set_instrument("V", params={"articulation": "tremolo"})


def test_render_a_pezzi_uguale_all_intero(store):
    metti("lungo", "<region> sample=a.wav loop_mode=one_shot", {"a.wav": tono(300, 15)})
    store.add_track(sound="lungo", name="L")
    store.add_clip("L", bars=1, notes=[["C4", 0, 1, 100]])
    t, sr = store.project.tracks[0], store.project.sample_rate
    intero = render.render_track_dry(store.project, t, sr, sr * 14, None)
    render.clear_cache()
    for a in (0, sr * 7, sr * 9, sr * 12):               # la coda piu' lunga finisce dentro il limite del render
        np.testing.assert_allclose(render._dry_tratto(store.project, t, sr, a, sr, None), intero[:, a:a + sr], atol=1e-6)


def test_senza_strumento_suona_il_ripiego_e_avvisa(store):
    r = store.add_track(sound="real piano", name="P")
    assert "73 MB" in r["not_installed"]
    store.add_clip("P", bars=1, notes=[["C4", 0, 2, 100]])
    assert rms(render.render(store.project, None)) > 0.001
    assert "missing_instrument" in [w["code"] for w in analyze.review(store.project, None)]
    prima = render._dry_key(store.project, store.project.tracks[0], SR, 0, 10, None)
    metti("grand-piano", "<region> sample=a.wav hikey=50", {"a.wav": tono(300)})
    assert render._dry_key(store.project, store.project.tracks[0], SR, 0, 10, None) != prima      # niente cache vecchia
    assert "out_of_range" in [w["code"] for w in analyze.review(store.project, None)]


# ---- libreria --------------------------------------------------------------

def test_installa_solo_cio_che_serve(monkeypatch, tmp_path):
    def wav(x):
        f = tmp_path / "t.wav"
        sf.write(str(f), x, SR)
        return f.read_bytes()
    # l'include sta fuori dalla cartella, non si chiama .sfz e il suo nome nasce da un #define (come nel pianoforte vero)
    repo = {"P/x.sfz": b'#define $D ../Dati\n#include "$D/note.txt"\n<region> sample=../S/mai.wav key=38 locc20=1',
            "Dati/note.txt": b"<region> sample=../S/A.wav key=36", "S/a.wav": wav(tono(100)),
            "S/mai.wav": wav(tono(200)), "README.md": b"ciao"}
    chiesti = []

    def http(url, timeout=60.0):
        if "git/trees" in url:
            return json.dumps({"tree": [{"path": k, "type": "blob", "size": len(v), "sha": hashlib.sha1(b"blob %d\0" % len(v) + v).hexdigest()}
                                        for k, v in repo.items()]}).encode()
        chiesti.append(url.split("/sha/")[1])
        return repo[chiesti[-1]] if not rotto else b"rotto"
    rotto = True
    monkeypatch.setattr(libreria, "_http", http)
    monkeypatch.setitem(libreria.CATALOGO, "finto", {"sound": "real finto", "desc": "", "category": "drums", "fallback": "808 kit", "mb": 1,
                                                     "repo": "x/y", "sha": "sha", "programs": {"sticks": "P/x.sfz"}, "credit": "io", "license": "CC0"})
    with pytest.raises(libreria.LibreriaError, match="corrupted"):
        libreria.installa("finto", lambda x: None)
    assert "finto" not in libreria.installati()          # a meta' non compare
    rotto = False
    chiesti.clear()
    r = libreria.installa("finto", lambda x: None)
    assert sorted(chiesti) == ["Dati/note.txt", "P/x.sfz", "S/a.wav"] and r["installed"]        # maiuscole sbagliate comprese
    x = campioni.suona({"instrument": "finto"}, [(0, 4000, 36.0, 105)], SR, SR)
    assert rms(x) > 0.01


def test_importa_cartelle(tmp_path):
    d = tmp_path / "kit"
    d.mkdir()
    for n, h in (("Kick 01", 60), ("Kick 02", 80), ("Snare_rr1", 200), ("Snare_rr2", 210), ("Closed Hat", 5000), ("boh", 1)):
        sf.write(str(d / f"{n}.wav"), tono(h, 0.2), SR)
    r = libreria.importa(str(d), "Mio kit")
    assert r["not_used"] == ["boh.wav"] and libreria.installati()["mio-kit"]["category"] == "drums"
    pr = campioni.programma("mio-kit")[0]
    assert sorted(k for k, v in pr.per_tasto.items() if v) == [36, 38, 42] and len(pr.per_tasto[38]) == 2 and len(pr.per_tasto[36]) == 1
    s = tmp_path / "vln"
    s.mkdir()
    for n in ("Vln_A3_p", "Vln_A3_f", "Vln_C#5_p", "Vln_C#5_f"):
        sf.write(str(s / f"{n}.wav"), tono(220), SR)
    libreria.importa(str(s), "Vln", "strings")
    pr = campioni.programma("vln")[0]
    assert {r.center for r in pr.per_tasto[60]} == {57} and {r.center for r in pr.per_tasto[70]} == {73}
    assert [(r.lovel, r.hivel) for r in sorted(pr.per_tasto[57], key=lambda r: r.lovel)] == [(0, 64), (65, 127)]
    with pytest.raises(libreria.LibreriaError):
        libreria.importa(str(tmp_path / "manca"))


def test_catalogo_coerente():
    from medit import presets
    for k, c in libreria.CATALOGO.items():
        assert c["mb"] > 0 and len(c["sha"]) == 40 and c["license"] and c["credit"], k
        assert c["category"] in libreria.CATEGORIE and presets.sound(c["fallback"]) and presets.sound(c["sound"])["type"] == "sampled"
    assert not any(s["name"].startswith("real ") for s in presets.describe_sounds())       # non installati: non in elenco


# ---- esecutori -------------------------------------------------------------

def beat(bars=4):
    return [{"pitch": p, "start": b * 4 + s, "length": 0.2, "velocity": 100} for b in range(bars)
            for p, ss in ((36, (0, 2)), (38, (1, 3)), (42, [i / 2 for i in range(8)]), (49, (1,))) for s in ss]


def test_batterista_due_mani_accenti_fantasmi():
    a = esecutori.esegui(beat(), "drums", seed=1)
    assert a == esecutori.esegui(beat(), "drums", seed=1) != esecutori.esegui(beat(), "drums", seed=2)
    for t in range(16):
        assert len([n for n in a if abs(n["start"] - t) < 0.06 and n["pitch"] != 36 and n["velocity"] > 50]) <= 2
    hat = [n for n in a if n["pitch"] == 42]
    forti = np.mean([n["velocity"] for n in hat if abs(n["start"] - round(n["start"])) < 0.1])
    assert forti > np.mean([n["velocity"] for n in hat if abs(n["start"] - round(n["start"])) > 0.3]) + 4
    fantasmi = [n for n in a if n["pitch"] == 38 and n["velocity"] < 55]
    assert fantasmi and not [n for n in esecutori.esegui(beat(), "drums", "straight") if n["pitch"] == 38 and n["velocity"] < 55]


def test_feel_sposta_il_rullante():
    def ritardo(feel):
        return np.mean([n["start"] - round(n["start"]) for n in esecutori.esegui(beat(8), "drums", "straight", feel=feel) if n["pitch"] == 38])
    assert ritardo("pushed") < ritardo("tight") < ritardo("laid back")


def test_rullate_trap():
    h = [{"pitch": 42, "start": i / 2, "length": 0.2, "velocity": 90} for i in range(32)]
    a = esecutori.esegui(h, "hats", bpm=140)
    passi = np.diff([n["start"] for n in a])
    assert len(a) > 40 and passi.min() < 0.17 and passi.max() <= 0.51


@pytest.mark.parametrize("accordo", [(40, 47, 52, 55), (48, 52, 55), (45, 48, 52, 55), (53, 57, 60, 64), (46, 50, 53), (50, 54, 57, 61)])
def test_chitarra_diteggiature_possibili(accordo):
    t = esecutori.diteggia(frozenset(p % 12 for p in accordo), accordo[0] % 12)
    premuti = [f for f in t if f]
    suoni = [a + f for a, f in zip(esecutori._CORDE, t) if f is not None]
    assert max(premuti) - min(premuti) <= 3 and {p % 12 for p in suoni} == {p % 12 for p in accordo}
    assert suoni[0] % 12 == accordo[0] % 12 and len(suoni) >= 4


def test_pennate_su_e_giu():
    a = esecutori.esegui([{"pitch": p, "start": 0, "length": 4, "velocity": 95} for p in (48, 52, 55)], "guitar", bpm=100)
    gruppi = [[n for n in a if t - 0.05 < n["start"] < t + 0.2] for t in (0, 1.5)]
    giu, su = ([n["pitch"] for n in sorted(g, key=lambda n: n["start"])] for g in gruppi)
    assert giu == sorted(giu) and su == sorted(su, reverse=True) and len(giu) > len(su) >= 3
    assert 0.02 < max(n["start"] for n in gruppi[0]) - min(n["start"] for n in gruppi[0]) < 0.2


def test_basso_una_nota_per_volta_e_scivolate():
    n = [{"pitch": 36 + (i % 3), "start": i, "length": 1.0, "velocity": 95} for i in range(8)] + [{"pitch": 48, "start": 0, "length": 1, "velocity": 90}]
    a = esecutori.esegui(n, "bass")
    assert len(a) == 8 and all(x["start"] + x["length"] <= y["start"] + 0.02 for x, y in zip(a, a[1:]))
    b = esecutori.esegui(n, "bass", "slides", quanto=1)
    assert any(x["start"] + x["length"] > y["start"] + 0.02 for x, y in zip(b, b[1:]))


def test_perform_nello_store(store):
    store.add_drums(bars=2, humanize=0, track="D")
    prima = [to_dict(n) for n in store.project.tracks[0].clips[0].notes]
    r = store.perform("D", feel="laid back")
    assert r["player"] == "drums" and [to_dict(n) for n in store.project.tracks[0].clips[0].notes] != prima
    store.undo()
    assert [to_dict(n) for n in store.project.tracks[0].clips[0].notes] == prima
    with pytest.raises(EditError, match="rolls"):
        store.perform("D", player="hats", style="boh")
    store.project.tracks[0].clips[0].notes = [Note(pitch=42, start=0.0, length=0.1)]
    assert store.perform("D")["notes"][0] == 1


def test_add_drums_tiene_il_kit_vero(store):
    metti("kit", "<region> sample=a.wav key=36", {"a.wav": tono(60)}, category="drums")
    store.add_track(sound="kit", name="K")
    store.add_drums("trap", track="K")
    assert store.project.tracks[0].instrument.params["instrument"] == "kit"


# ---- amplificatore ---------------------------------------------------------

def test_amplificatore_satura_taglia_e_tiene_il_livello():
    x = np.stack([tono(220, 1, 0.14)] * 2).astype(float)

    def spettro(modello, drive):
        p = {k: v["default"] for k, v in effects.REGISTRY["amp"]["params"].items()}
        y = effects.fx_amp(x, SR, {**p, "model": modello, "drive": drive}, None)
        f = np.abs(np.fft.rfft(y[0, 2000:] * np.hanning(y.shape[-1] - 2000)))
        q = np.fft.rfftfreq(y.shape[-1] - 2000, 1 / SR)
        return y, float(np.sqrt((f[(q > 300) & (q < 4000)] ** 2).sum() / (f[(q > 200) & (q < 240)] ** 2).sum()))
    (pulito, a), (metal, b) = spettro("clean", 0.1), spettro("metal", 0.8)
    assert b > 5 * a                                     # armoniche
    assert 0.3 < rms(metal) / rms(pulito) < 3            # piu' guadagno non vuol dire piu' volume
    acuto = np.stack([tono(9000, 1, 0.01)] * 2).astype(float)
    p = {k: v["default"] for k, v in effects.REGISTRY["amp"]["params"].items()}
    assert rms(effects.fx_amp(acuto, SR, {**p, "model": "clean", "drive": 0}, None)) < 0.2 * rms(acuto)


def test_strumenti_mcp(tmp_path, monkeypatch):
    import asyncio

    from medit import mcp_server as ms
    from medit.store import Store
    s = Store.create(name="t", bpm=100, key="C", mode="major", sample_rate=SR, path=str(tmp_path / "s.json"))
    monkeypatch.setattr(ms, "_current", [s])
    assert {"id", "installed", "mb", "articulations"} <= set(ms.list_instruments("strings")[0])
    d = tmp_path / "k"
    d.mkdir()
    sf.write(str(d / "kick.wav"), tono(60), SR)
    r = asyncio.run(ms.instrument_import(str(d), "Botto"))
    assert r["installed"] and "Botto" in [x["name"] for x in ms.list_sounds("drums")]
    ms.add_track(sound="Botto", name="B")
    ms.add_drums(track="B", bars=1)
    assert ms.perform("B")["player"] == "drums"
    with pytest.raises(EditError, match="unknown instrument"):
        asyncio.run(ms.instrument_install("theremin"))


def _aspetta(c):
    import time
    for _ in range(200):
        j = c.get("/api/instruments").json()
        if not j["job"]["running"]:
            return j
        time.sleep(0.02)
    raise AssertionError("still downloading")


def test_pulsante_scarica_in_coda(monkeypatch):
    from fastapi.testclient import TestClient

    from medit import api
    fatti = []

    def finta(id_, stampa, art=None):
        fatti.append(id_)
        stampa("half")
        if id_ == "harp":
            raise libreria.LibreriaError("no network")
        return {"id": id_}
    monkeypatch.setattr(libreria, "installa", finta)
    c = TestClient(api.app)
    assert c.post("/api/instruments", json={"ids": ["theremin"]}).status_code == 404 and not fatti
    assert c.post("/api/instruments", json={"ids": ["rhodes", "marimba"]}).status_code == 200
    j = _aspetta(c)
    assert fatti == ["rhodes", "marimba"] and j["job"]["error"] == "" and len(j["instruments"]) == len(libreria.CATALOGO)
    c.post("/api/instruments", json={"ids": ["harp", "flute"]})
    assert _aspetta(c)["job"] == {"running": "", "queue": [], "log": "half", "error": "no network"} and "flute" not in fatti


def test_l_agente_scarica_solo_col_permesso(monkeypatch):
    import asyncio

    from medit import api
    from medit import mcp_server as ms
    fatti, domande = [], []
    monkeypatch.setattr(libreria, "installa", lambda id_, stampa, art=None: fatti.append(id_) or {"id": id_, "installed": True})
    r = asyncio.run(ms.instrument_install("real piano"))
    assert not r["installed"] and "73 MB" in r["needs_permission"] and not fatti
    assert asyncio.run(ms.instrument_install("real piano", approved=True))["installed"] and fatti == ["grand-piano"]
    # con l'editor aperto decide la finestra, anche se l'agente dice di avere gia' il permesso
    risposta = ["No"]
    monkeypatch.setattr(api.S, "listeners", {object()})
    monkeypatch.setattr(api.S, "publish", lambda e: None)
    monkeypatch.setattr(api, "MCP_ATTIVO", True)
    monkeypatch.setattr(api, "chiedi", lambda q, t=0: domande.append(q[0]["domanda"]) or {"risposte": {"q": risposta[0]}})
    assert not asyncio.run(ms.instrument_install("rhodes", approved=True))["installed"] and fatti == ["grand-piano"]
    risposta[0] = "Yes, download"
    assert asyncio.run(ms.instrument_install("rhodes"))["installed"] and fatti[-1] == "rhodes"
    assert len(domande) == 2 and "11 MB" in domande[0]


def test_downloads_always_verify_the_certificate():
    import ssl
    c = libreria._tls()
    assert c.verify_mode == ssl.CERT_REQUIRED and c.check_hostname
    nomi = {v for ca in c.get_ca_certs() for r in ca["subject"] for k, v in r if k == "commonName"}
    assert "ISRG Root X1" in nomi        # le radici di certifi ci sono anche dove il sistema non le ha


@pytest.mark.parametrize("ottava", [0, -12])
def test_un_basso_mappato_come_si_scrive_torna_alla_sua_ottava(tmp_path, ottava):
    d = tmp_path / "basso"
    d.mkdir()
    righe = []
    for k in range(40, 65, 4):
        sf.write(str(d / f"{k}.wav"), tono(440 * 2 ** ((k + ottava - 69) / 12), 1.5), SR)
        righe.append(f"<region> sample={k}.wav lokey={k - 2} hikey={k + 1} pitch_keycenter={k}")
    (d / "b.sfz").write_text("\n".join(righe), encoding="utf-8")
    r = libreria.importa(str(d / "b.sfz"), "Basso scritto", "bass")
    assert r["range"] == [38 + ottava, 65 + ottava]
    x = campioni.suona({"instrument": r["id"]}, [(0, SR, 45.0, 100)], SR, SR).mean(0)
    assert abs(libreria._nota_suonata(x[SR // 5:], SR) - 45) < 0.2      # il La scritto e' il La che suona


def test_il_silenzio_in_testa_ai_file_non_ritarda_lo_strumento(tmp_path):
    d = tmp_path / "chitarra"
    d.mkdir()
    for k, muto in ((48, 0.020), (60, 0.030)):       # si salta il minimo comune: nessun attacco tagliato
        sf.write(str(d / f"{k}.wav"), np.concatenate([np.zeros(int(muto * SR), np.float32), tono(440 * 2 ** ((k - 69) / 12))]), SR)
    (d / "g.sfz").write_text("<region> sample=48.wav lokey=40 hikey=53 pitch_keycenter=48\n"
                             "<region> sample=60.wav lokey=54 hikey=72 pitch_keycenter=60", encoding="utf-8")
    id_ = libreria.importa(str(d / "g.sfz"), "Con silenzio", "guitar")["id"]
    assert 0.012 < campioni.manifesto(id_)["lead_in"] <= 0.020
    x = np.abs(campioni.suona({"instrument": id_}, [(0, SR // 2, 48.0, 100)], SR, SR)).max(0)
    assert np.argmax(x > 0.1 * x.max()) < 0.008 * SR


def test_l_errore_di_un_suono_sconosciuto_nomina_gli_strumenti_veri():
    with pytest.raises(ValueError, match="real electric piano"):
        presets.sound("real rhodes")


# ---- dinamica dentro la nota, seconda ripresa, arrangiamento ----------------

def due_strati(id_="v", **m):
    return metti(id_, "<global> amp_veltrack=0 ampeg_release=0.05\n<region> sample=p.wav hivel=63 pitch_keycenter=69\n"
                      "<region> sample=f.wav lovel=64 pitch_keycenter=69",
                 {"p.wav": tono(440, 3, 0.05), "f.wav": tono(880, 3, 0.4)}, category="strings", **m)


def test_crescendo_passa_dalla_registrazione_piano_a_quella_forte():
    p = due_strati()
    fermo = suona(p, [(0, 2 * SR, 69.0, 100, "", ())], 2.2)
    x = suona(p, [(0, 2 * SR, 69.0, 100, "", (-18.0, 0.0))], 2.2)
    inizio, fine = x[:, :SR // 4], x[:, 2 * SR - SR // 4:2 * SR]
    assert hz(inizio) == pytest.approx(440, abs=4) and hz(fine) == pytest.approx(880, abs=4)
    assert 20 * np.log10(rms(inizio) / rms(fine)) == pytest.approx(-16, abs=1.5)
    assert rms(fine) == pytest.approx(rms(fermo[:, 2 * SR - SR // 4:2 * SR]), rel=0.12)   # in cima e' la nota com'era


def test_diminuendo_senza_strati_scurisce():
    p = metti("a", "<region> sample=a.wav pitch_keycenter=69", {"a.wav": tono(300, 3) + tono(6000, 3)})
    x = suona(p, [(0, 2 * SR, 69.0, 127, "", (0.0, -14.0))], 2.0).mean(0)
    acuti = lambda y: np.abs(np.fft.rfft(y))[int(6000 * len(y) / SR)] / np.abs(np.fft.rfft(y))[int(300 * len(y) / SR)]  # noqa: E731
    assert acuti(x[-SR // 4:]) < 0.55 * acuti(x[:SR // 4])


def test_dinamica_nelle_note(store):
    due_strati()
    t = store.add_track("midi", "Archi", instrument="sampled", params={"instrument": "v"})["id"]
    c = store.add_clip(t, 1, 2, notes=[{"pitch": "A4", "start": 0, "length": 4, "dyn": "<>"}, ["A4", 4, 4, 90, "", "", [-6, 0]]])
    clip = store.project.clip(c["id"])[1]
    assert [n.dyn for n in clip.notes] == [[-10.0, 0.0, -10.0], [-6.0, 0.0]]
    righe = store.get_notes(clip.id)["notes"]
    store.set_notes(clip.id, righe)                       # rileggere e riscrivere non perde niente
    assert store.get_notes(clip.id)["notes"] == righe
    for cattivo in ("fortissimo", [], [-90, 0], "abc"):
        if cattivo:
            with pytest.raises(EditError):
                store.add_notes(clip.id, [{"pitch": "A4", "start": 0, "length": 1, "dyn": cattivo}])
    n = 4 * SR
    intero = render.render_window(store.project, None, 0, n)
    pezzo = render.render_window(store.project, None, n // 3, n // 3)
    assert np.abs(intero[:, n // 3:n // 3 + n // 3] - pezzo).max() < 1e-4


def test_archi_e_fiati_respirano_e_le_note_legate_si_passano_il_livello():
    note = [{"pitch": 60 + i, "start": 2.0 * i, "length": 2.0, "velocity": 90} for i in range(4)]
    out = esecutori.esegui(note, "strings", bpm=100, quanto=0.6)
    assert all(len(n["dyn"]) == 7 and max(n["dyn"]) <= 0 for n in out)
    assert np.mean(out[0]["dyn"]) < np.mean(out[1]["dyn"]) > np.mean(out[3]["dyn"])     # la frase ha un culmine
    for a, b in zip(out, out[1:]):
        assert abs(a["dyn"][-1] - b["dyn"][0]) < 1.5
    mia = esecutori.esegui([dict(note[0], dyn=[-3.0])], "strings", bpm=100)
    assert mia[0]["dyn"] == [-3.0]                        # quella scritta a mano resta
    corte = esecutori.esegui([dict(n, length=0.3) for n in note], "winds", bpm=120)
    assert not any(n.get("dyn") for n in corte)


def prese(par, ev, take):
    v = campioni._voci(ev, {**campioni.DEFAULTS, **par, "_sr": SR, "take": take}, 0)
    return [x[2].path for x in v]


@pytest.mark.parametrize("quante", [2, 3, 4])
def test_le_due_riprese_non_usano_mai_lo_stesso_suono(quante):
    files = {f"{i}.wav": tono(300, 0.2) for i in range(quante)}
    ev = [(int(i * 0.3 * SR), 2000, 60.0, 100) for i in range(12)]
    p = metti("seq", "".join(f"<region> sample={i}.wav key=60 seq_length={quante} seq_position={i + 1}\n" for i in range(quante)), files)
    assert not any(a == b for a, b in zip(prese(p, ev, 1), prese(p, ev, 2)))
    p = metti("caso", "".join(f"<region> sample={i}.wav key=60 lorand={i / quante} hirand={(i + 1) / quante}\n" for i in range(quante)), files)
    uno, due = prese(p, ev, 1), prese(p, ev, 2)
    assert len(uno) == len(due) == 12 and not any(a == b for a, b in zip(uno, due))


def test_una_presa_sola_ripetuta_prende_in_prestito_la_vicina_intonata():
    p = metti("a", "<region> sample=a.wav lokey=58 hikey=61 pitch_keycenter=60\n<region> sample=b.wav lokey=62 hikey=65 pitch_keycenter=63",
              {"a.wav": tono(261.63), "b.wav": tono(311.13, amp=0.9)})
    x = suona(p, [(int(i * 0.4 * SR), 4000, 61.0, 100) for i in range(2)])
    uno, due = x[:, :4000], x[:, int(0.4 * SR):int(0.4 * SR) + 4000]
    assert rms(due) == pytest.approx(rms(uno), rel=0.03)          # presa dalla vicina, ma forte uguale
    ev = [(int(i * 0.4 * SR), 4000, 61.0, 100) for i in range(4)]
    assert prese(p, ev, 0) == ["a.wav", "b.wav", "a.wav", "b.wav"] and prese(p, ev, 2) == ["b.wav", "a.wav", "b.wav", "a.wav"]
    assert hz(suona(p, ev)[:, int(0.4 * SR):int(0.55 * SR)]) == pytest.approx(277.18, abs=3)
    lontane = [(int(i * 3 * SR), 4000, 61.0, 100) for i in range(3)]
    assert prese(p, lontane, 0) == ["a.wav"] * 3          # la stessa nota dopo un po' non serve cambiarla


def test_double_track_due_mani_larghe_e_non_piu_forti(store):
    metti("g", "<region> sample=a.wav seq_length=2 seq_position=1 pitch_keycenter=60\n<region> sample=b.wav seq_length=2 seq_position=2 pitch_keycenter=60",
          {"a.wav": tono(261, 1), "b.wav": tono(262, 1)}, category="guitar")
    t = store.add_track("midi", "Gtr", instrument="sampled", params={"instrument": "g"})["id"]
    c = store.add_melody("[E3 B3 E4]:1 r:1 [G3 B3 D4]:1 r:1", "Gtr")
    store.add_effect(t, "eq")
    prima = [to_dict(n) for n in store.project.clip(c["clip"])[1].notes]
    r = store.double_track("Gtr")
    a, b = store.project.track(t), store.project.track(r["track"])
    assert (a.pan, b.pan) == (-0.9, 0.9) and a.volume_db == b.volume_db == -3 and len(b.effects) == 1
    assert [to_dict(n) for n in a.clips[0].notes] == prima
    na, nb = a.clips[0].notes, b.clips[0].notes
    assert [n.pitch for n in na] == [n.pitch for n in nb] and [n.start for n in na] != [n.start for n in nb]
    ms = [abs(x.start - y.start) * 60000 / store.project.bpm for x, y in zip(na, nb)]
    assert 0 < max(ms) < 60
    with pytest.raises(EditError, match="already doubled"):
        store.double_track("Gtr")
    store.undo()
    assert len(store.project.tracks) == 1 and store.project.track(t).pan == 0
    store.add_drums("pop", "Batteria")
    with pytest.raises(EditError, match="drums"):
        store.double_track("Batteria")


def giro(store):
    store.add_drums("rock", "Batteria", bars=4, humanize=0)
    store.add_bassline("Em C G D", "Basso", bars=4)
    store.add_chords("Em C G D", "Accordi", bars=4)
    store.add_track("midi", "Archi", "warm pad", role="pad")
    store.add_melody("E4:8 G4:8", "Archi")
    store.add_melody("E5:1 G5:1 B5:2 r:4 D5:1 B4:1 G4:2 r:4", "Tema")


FORMA = [{"name": "intro", "bars": 4}, {"name": "verse", "bars": 8}, {"name": "chorus", "bars": 8},
         {"name": "verse", "bars": 8}, {"name": "chorus", "bars": 8}]


def test_arrange_racconta_qualcosa(store):
    giro(store)
    r = store.arrange(FORMA)
    chi = [set(s["playing"]) for s in r["sections"]]
    assert chi[0] == {"Accordi"} and chi[0] < chi[1] < chi[2] and len(chi[2]) == 5
    assert r["total_bars"] == 37 and [s.name for s in store.project.sections][-1] == "ending"
    forza = lambda i, n: np.mean([x.velocity for x in store.project.track(n).clips[i].notes])  # noqa: E731
    assert forza(0, "Accordi") < forza(1, "Accordi") < forza(2, "Accordi")
    bat = store.project.track("Batteria").clips             # verse, chorus, verse, chorus, ending
    strofa, rit = ({n.pitch for n in bat[i].notes if n.start < 24} for i in (0, 1))
    assert 37 in strofa and not strofa & {38, 49, 51} and {38, 49, 51} <= rit
    fill = [n for n in bat[0].notes if n.start >= 30 and n.pitch in (38, 45, 47, 50)]
    assert len(fill) >= 5 and fill[-1].velocity > fill[0].velocity
    basso = store.project.track("Basso").clips[0]
    assert max(n.start + n.length for n in basso.notes) <= 31.01       # lo stacco prima del ritornello
    archi = store.project.track("Archi").clips[0]
    assert archi.notes[-1].dyn == [-8.0, 0.0]
    acc = store.project.track("Accordi").clips
    assert max(n.pitch for n in acc[4].notes) >= max(n.pitch for n in acc[2].notes) + 12     # l'ultimo ritornello si apre
    fine = acc[-1]
    assert fine.name == "ending" and all(n.length > 3 for n in fine.notes)


def test_arrange_non_inventa_note_fuori_dall_armonia(store):
    giro(store)
    prima = {t.name: {n.pitch % 12 for c in t.clips for n in c.notes} for t in store.project.tracks if t.name != "Batteria"}
    store.arrange(FORMA, seed=3)
    for nome, classi in prima.items():
        t = store.project.track(nome)
        assert {n.pitch % 12 for c in t.clips for n in c.notes} <= classi
        for c in t.clips:
            assert all(0 <= n.start < c.length and n.start + n.length <= c.length + 1e-6 for n in c.notes)
    a = [to_dict(c)["notes"] for t in store.project.tracks for c in t.clips]
    store.undo()
    store.arrange(FORMA, seed=3)
    assert a == [to_dict(c)["notes"] for t in store.project.tracks for c in t.clips]


def test_arrange_scelte_a_mano_testi_ed_errori(store):
    giro(store)
    store.structure([{"name": "verse", "bars": 4, "lyrics": "ciao"}])
    a = store.add_track("audio", "Voce")["id"]
    r = store.arrange([{"name": "verse", "bars": 4, "tracks": ["Basso"], "energy": 0.9}, {"name": "coda", "bars": 2.5}], ending=False)
    assert r["sections"][0]["playing"] == ["Basso"] and store.project.sections[0].lyrics == "ciao"
    assert store.project.track(a).clips == [] and r["total_bars"] == 6.5
    prima = to_dict(store.project)
    for cattivo in ([], [{"name": "x"}], [{"name": "x", "bars": 4, "energy": 3}], [{"name": "x", "bars": 4, "tracks": ["boh"]}]):
        with pytest.raises((EditError, KeyError)):
            store.arrange(cattivo)
    with pytest.raises(EditError, match="no MIDI notes"):
        store.arrange([{"name": "x", "bars": 4}], source_bar=60)
    assert to_dict(store.project) == prima


def test_all_installazione_si_livellano_le_registrazioni_fuori_posto(tmp_path):
    d = tmp_path / "Archi strani"
    d.mkdir()
    for i, nome in enumerate(("C3", "D3", "E3", "F3", "G3", "A3", "B3", "C4")):
        forte = 0.1 * 10 ** (0.4 * i / 20) * (3.0 if nome == "F3" else 1.0)       # pendenza dolce, una nota +9.5 dB
        sf.write(str(d / f"{nome}.wav"), tono(440 * 2 ** ((sfz.nota(nome, 60) - 69) / 12), 2, forte), SR, subtype="FLOAT")
    r = libreria.importa(str(d), "strani", "strings")
    livelli = campioni.manifesto(r["id"])["levels"]
    assert len(livelli) == 1 and list(livelli.values())[0] == pytest.approx(-8.5, abs=0.8)
    v = [rms(suona({"instrument": r["id"]}, [(0, SR, float(sfz.nota(n, 60)), 100)], 1.0)) for n in ("E3", "F3", "G3")]
    assert 20 * np.log10(v[1] / v[0]) == pytest.approx(1.0, abs=0.9) and v[2] > v[0]


def test_raddoppio_e_arrangiamento_anche_dall_editor():
    from medit import api
    assert {"arrange", "double_track"} <= api.OPS
