"""Guida integrata, misure del render e generatori musicali."""

import asyncio
import json

import numpy as np
import pytest

from medit import analyze, chat, estensioni, llm, mcp_server, synth, theory
from medit.store import EditError


def test_guida_predefinita():
    guida = estensioni.usa_skill("medit-music")["istruzioni"]
    assert "by_bar" in guida
    for prompt in (chat.SYSTEM, llm.SISTEMA_CLAUDE_CODE, mcp_server.ISTRUZIONI):
        assert guida in prompt


def test_basso_in_controfase():
    # Meno di 8192 campioni, con cancellazione completa in mono.
    onda = np.sin(np.arange(6000) * 2 * np.pi * 100 / 48000)
    for segno in (-1, 1):
        x = np.stack([onda, segno * onda])
        dati = analyze.profilo_battuta(x, 48000)
        assert dati["low_share_pct"] > 99
        assert dati["correlation"] == segno
        assert dati["mono_loss_db"] == (120 if segno < 0 else 0)
        json.dumps(dati, allow_nan=False)


def test_battute_mcp(store, monkeypatch):
    monkeypatch.setattr(mcp_server, "_store", lambda project: store)
    parte = store.add_arpeggio("Am F", bar=3, pattern="pedal")
    for traccia in (None, parte["track"]):
        dati = asyncio.run(mcp_server.analyze_mix(track=traccia, start_bar=2, end_bar=3, by_bar=True))
        vuota, piena = dati["bars"]
        assert vuota == {"bar": 2, "silent": True}
        assert piena["bar"] == 3 and piena["rms_db"] > -70
        json.dumps(dati, allow_nan=False)
    assert "bars" not in store.analyze()
    with pytest.raises(EditError):
        store.analyze(start_bar=1.5, by_bar=True)


def test_pedale_e_pennate():
    note = theory.arp_notes([("Am", 2)], pattern="pedal")
    assert len({n["pitch"] for n in note[::2]}) == 1
    assert note[1]["pitch"] < note[3]["pitch"]
    note = theory.chords_notes([("Am", 2), ("F", 2)], style="strum")
    assert all(n["start"] + n["length"] <= (2 if n["start"] < 2 else 4) + 1e-6 for n in note)


def test_pagine_battute(store, monkeypatch):
    store.structure([{"name": "A", "bars": 65}])
    # Isola la paginazione dal costo di un render di due minuti.
    monkeypatch.setattr(store, "render", lambda a, b: np.zeros((2, 44100 * (66 - (a or 1)))))
    monkeypatch.setattr(analyze, "stats", lambda x, sr: {})
    pagina = store.analyze(by_bar=True)
    assert len(pagina["bars"]) == 64 and pagina["next_bar"] == 65
    assert store.analyze(start_bar=65, by_bar=True) == {"bars": [{"bar": 65, "silent": True}]}


@pytest.mark.parametrize("opzioni", [{"rate": 0}, {"rate": -1}, {"rate": 1e-12}, {"gate": 0},
                                     {"progression": "| |"}, {"progression": "C:nan"}, {"progression": "F:-1"}])
def test_arp_non_valido_annulla_tutto(store, opzioni):
    with pytest.raises(EditError):
        store.add_arpeggio(**{"progression": "Am", "bars": 2, **opzioni})
    assert not store.project.tracks


def test_basso_su_quinte_alterate_e_rivolti():
    for sigla, quinta in [("Cdim", 6), ("Caug", 8), ("Cm7b5", 6), ("C/E", 0)]:
        note = theory.bass_notes([(sigla, 1.25)], "arp")
        assert note[1]["pitch"] % 12 == quinta
        assert note[-1]["start"] + note[-1]["length"] == 1.25
    assert not theory.bass_notes([("C", 0.5), ("G", 0.5)], "offbeat")


def test_dinamica_batteria():
    def colpo(vel):
        return synth.render_notes("drums", {}, [(0, 100, 36, vel)], 4000, 22050)
    assert np.linalg.norm(colpo(100)) > np.linalg.norm(colpo(99))


def test_pizzicato_estremo():
    def pizzica(nota):
        return synth.render_notes("pluck", {"release": 0.02}, [(0, 20, nota, 100)], 2000, 22050)
    assert np.isfinite(pizzica(0)).all() and pizzica(0).any()
    assert not pizzica(127).any()
