"""Canzoni come file (recenti, rinomina, duplica, sposta, cestino) e raccolte."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from medit import audio_io, progetti, raccolte, render
from medit.store import Store

SR = 22050


def _wav(p: Path, f: float = 220.0) -> str:
    t = np.arange(SR) / SR
    audio_io.write(p, np.tile(0.2 * np.sin(2 * np.pi * f * t), (2, 1)), SR, 16)
    return str(p)


def _canzone(cartella: Path, nome: str = "Demo") -> Store:
    """Una canzone con un asset suo (in <nome>_assets) e uno accanto (beat.wav), chat e una versione."""
    cartella.mkdir(parents=True, exist_ok=True)
    s = Store.create(name=nome, bpm=100, sample_rate=SR, path=str(cartella / f"{nome}.json"))
    s.add_drums("pop", bars=1)
    s.add_audio(path=_wav(s.assets_dir() / "rec.wav"), name="Rec", detect=False)
    s.add_audio(path=_wav(cartella / "beat.wav", 330.0), name="Beat", detect=False)
    s.snapshot("prima")
    (cartella / f"{Path(s.path).stem}.chat.json").write_text("{}", encoding="utf-8")
    s.save()
    return s


def _suona(path: str) -> np.ndarray:
    s = Store.open(path)
    render.clear_cache()
    return render.render(s.project, s.base_dir)


def test_raccolta_crea_elenca_e_contesto(tmp_path):
    c = raccolte.crea("My album", str(tmp_path / "Album"), "dark synthwave, 100 BPM, female vocals")
    assert Path(c["path"], "raccolta.json").is_file() and c["songs"] == []
    assert [x["name"] for x in raccolte.elenco()] == ["My album"]
    s = Store.create(name="Uno", path=raccolte.percorso_canzone(c["path"], "Uno"))
    assert Path(s.path).parent.name == "Uno"
    assert raccolte.di_progetto(s.path) == Path(c["path"])
    assert [x["name"] for x in raccolte.info(c["path"])["songs"]] == ["Uno"]
    raccolte.ricorda(None, "the kick is always the 808 kit", "sounds", progetto=s.path)
    ctx = raccolte.contesto(s.path)
    assert "My album" in ctx and "synthwave" in ctx and "808 kit" in ctx
    # la memoria della raccolta non e' quella di tutti
    from medit import memoria
    assert "808" not in memoria.leggi()
    assert raccolte.contesto(str(tmp_path / "fuori.json")) == ""
    raccolte.dimentica_raccolta(c["path"])
    assert raccolte.elenco() == [] and Path(c["path"]).is_dir()


def test_i_file_compagni_non_sono_canzoni(tmp_path):
    s = _canzone(tmp_path / "d")
    assert raccolte.e_canzone(Path(s.path))["name"] == "Demo"
    assert raccolte.e_canzone(Path(s.path).with_name("Demo.chat.json")) is None
    assert [x["path"] for x in raccolte.canzoni(tmp_path)] == [s.path]   # niente versioni, niente asset


def test_recenti(tmp_path):
    a = _canzone(tmp_path / "a", "A")
    b = _canzone(tmp_path / "b", "B")
    progetti.ricorda_recente(a.path)
    progetti.ricorda_recente(b.path)
    progetti.ricorda_recente(a.path)
    assert [r["name"] for r in progetti.recenti()] == ["A", "B"]
    Path(b.path).unlink()
    assert [r["name"] for r in progetti.recenti()] == ["A"]


def test_recenti_senza_copie_temporanee(tmp_path, monkeypatch):
    # una copia nella cartella temporanea del sistema (un benchmark, una prova) non e' una canzone
    # dell'utente: prima la stessa canzone compariva quattro volte nei recenti
    casa, tmp = tmp_path / "casa", tmp_path / "tmp"
    monkeypatch.setenv("MEDIT_HOME", str(casa))
    monkeypatch.setattr(progetti.tempfile, "gettempdir", lambda: str(tmp))
    vera = _canzone(tmp_path / "musica", "Vera")
    copia = _canzone(tmp / "tmpab12", "Vera")
    progetti.ricorda_recente(vera.path)
    progetti.ricorda_recente(copia.path)
    assert [r["path"] for r in progetti.recenti()] == [vera.path]
    # e quelle gia' finite nei recenti non si mostrano
    (casa / "recenti.json").write_text(json.dumps([{"path": copia.path}, {"path": vera.path}]), encoding="utf-8")
    assert [r["path"] for r in progetti.recenti()] == [vera.path]


def test_rinomina_porta_i_file_e_il_suono(tmp_path):
    s = _canzone(tmp_path / "d")
    prima = _suona(s.path)
    r = progetti.rinomina(s.path, "New name", store=s)
    f = Path(r["path"])
    assert f.name == "New name.json" and not (tmp_path / "d" / "Demo.json").exists()
    for suff in (".chat.json", ".versions", "_assets"):
        assert f.with_name("New name" + suff).exists(), suff
    assert s.path == str(f) and s.project.name == "New name"     # la canzone aperta segue
    assert np.allclose(_suona(str(f)), prima, atol=1e-6)
    # la versione salvata prima punta ancora ai suoi file
    s2 = Store.open(str(f))
    s2.restore_snapshot("prima")
    render.clear_cache()
    assert render.render(s2.project, s2.base_dir).shape[-1] > 0
    # e anche l'undo
    s.undo()
    assert all(render.resolve(a.path, s.base_dir).is_file() for a in s.project.assets)


def test_sposta_in_raccolta_e_fuori(tmp_path):
    s = _canzone(tmp_path / "sciolta")
    prima = _suona(s.path)
    c = raccolte.crea("EP", str(tmp_path / "EP"))
    r = progetti.sposta(s.path, raccolta=c["path"], store=s)
    f = Path(r["path"])
    assert f == Path(c["path"]) / "Demo" / "Demo.json" and r["collection"]["name"] == "EP"
    assert f.with_name("Demo_assets").is_dir() and (tmp_path / "sciolta" / "beat.wav").is_file()
    assert np.allclose(_suona(str(f)), prima, atol=1e-6)
    # una cartella sua: rinominare rinomina la cartella
    r = progetti.rinomina(str(f), "Track one", store=s)
    assert Path(r["path"]) == Path(c["path"]) / "Track one" / "Track one.json"
    assert not (Path(c["path"]) / "Demo").exists()
    # e spostarla altrove sposta la cartella intera
    r = progetti.sposta(r["path"], cartella=str(tmp_path / "altrove"), store=s)
    assert Path(r["path"]) == tmp_path / "altrove" / "Track one" / "Track one.json" and r["collection"] is None
    assert np.allclose(_suona(r["path"]), prima, atol=1e-6)
    with pytest.raises(progetti.ProgettoError):
        progetti.sposta(r["path"], cartella=str(tmp_path / "altrove"))


def test_duplica_copia_gli_asset(tmp_path):
    s = _canzone(tmp_path / "d")
    r = progetti.duplica(s.path)
    f = Path(r["path"])
    assert f.name == "Demo copy.json" and r["name"] == "Demo copy"
    assert f.with_name("Demo copy_assets").is_dir()
    assert not f.with_name("Demo copy.chat.json").exists()       # la copia riparte pulita
    assert np.allclose(_suona(str(f)), _suona(s.path), atol=1e-6)
    # la copia e' indipendente: eliminare l'originale non la rompe
    progetti.elimina(s.path)
    assert np.abs(_suona(str(f))).max() > 0.01


def test_cestino_elimina_e_ripristina(tmp_path):
    s = _canzone(tmp_path / "d")
    prima = _suona(s.path)
    v = progetti.elimina(s.path)
    assert not Path(s.path).exists() and not (tmp_path / "d" / "Demo_assets").exists()
    assert [x["name"] for x in progetti.cestino()] == ["Demo"]
    # un'altra canzone con lo stesso nome nel frattempo: si torna accanto col numero
    Store.create(name="Demo", path=s.path)
    r = progetti.ripristina(v["id"])
    assert Path(r["path"]).name == "Demo 2.json" and Path(r["path"]).with_name("Demo 2_assets").is_dir()
    assert np.allclose(_suona(r["path"]), prima, atol=1e-6)
    assert progetti.cestino() == []


def test_cestino_cartella_intera_e_svuota(tmp_path):
    c = raccolte.crea("Beats", str(tmp_path / "Beats"))
    s = _canzone(tmp_path / "Beats" / "Loop", "Loop")
    assert progetti.cartella_propria(Path(s.path))
    v = progetti.elimina(s.path)
    assert not (tmp_path / "Beats" / "Loop").exists() and v["collection"] == "Beats"
    r = progetti.ripristina(v["id"])
    assert Path(r["path"]) == tmp_path / "Beats" / "Loop" / "Loop.json"
    assert (tmp_path / "Beats" / "Loop" / "beat.wav").is_file()
    progetti.elimina(r["path"])
    assert progetti.svuota()["deleted"] == 1 and progetti.cestino() == []
    assert raccolte.info(c["path"])["songs"] == []


def test_non_canzone_rifiutata(tmp_path):
    f = tmp_path / "x.json"
    f.write_text(json.dumps({"a": 1}), encoding="utf-8")
    with pytest.raises(progetti.ProgettoError):
        progetti.elimina(str(f))
