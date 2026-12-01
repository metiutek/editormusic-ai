"""Voce rimessa a tempo: attacchi, griglia, deformazione del tempo senza cambiare altezza."""

import numpy as np

from medit import allinea

SR = 22050


def _freq(y, sr=SR):
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    return np.fft.rfftfreq(len(y), 1 / sr)[np.argmax(spec)]


def test_mappa_identica_non_cambia_niente():
    x = np.random.default_rng(0).normal(0, 0.1, (2, SR * 2))
    y = allinea.deforma(x, SR, [0.0, 2.0], [0.0, 2.0], x.shape[-1])
    assert np.abs(y - x)[:, 500:-500].max() < 1e-9


def test_griglia_forza_e_spostamento_massimo():
    # 1.05 va su 1.0; 1.6 e' a 0.1 da 1.5 ma il massimo e' 0.08: resta; 2.04 e 1.97 vogliono 2.0: vince il piu' vicino
    c = allinea.mappa_griglia(np.array([1.05, 1.6, 2.04, 1.97]), 0.5, forza=1.0, massimo=0.08)
    assert c == [(1.05, 1.0), (1.97, 2.0)]
    assert allinea.mappa_griglia(np.array([1.1]), 0.5, forza=0.5) == [(1.1, 1.05)]


def test_stirare_non_cambia_altezza():
    t = np.arange(SR * 2) / SR
    x = np.sin(2 * np.pi * 220 * t)[None, :]
    # la prima meta' rallenta (1 s -> 1.3 s), la seconda accelera: stessa durata totale
    y = allinea.deforma(x, SR, [0.0, 1.0, 2.0], [0.0, 1.3, 2.0], x.shape[-1])[0]
    assert abs(_freq(y[2000:int(1.2 * SR)]) - 220) < 3 and abs(_freq(y[int(1.4 * SR):-2000]) - 220) < 3


def test_attacchi_delle_sillabe():
    rng = np.random.default_rng(1)
    att = 0.3 + np.arange(10) * 0.2
    x = np.zeros(int(SR * 2.6))
    for a in att:
        i, n, v = int(a * SR), int(0.02 * SR), int(0.09 * SR)
        x[i:i + n] += rng.normal(0, 0.3, n) * np.hanning(n)
        x[i + n:i + n + v] += 0.4 * np.sin(2 * np.pi * 150 * np.arange(v) / SR) * np.hanning(v)
    x += rng.normal(0, 0.002, len(x))                      # rumore di stanza: niente attacchi finti
    trovati = allinea.attacchi(x, SR)
    assert len(trovati) == len(att)
    assert max(min(abs(trovati - a)) for a in att) < 0.015
