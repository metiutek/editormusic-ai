"""Una voce fuori tempo rimessa sul beat.

- ``attacchi``: dove partono le sillabe (flusso spettrale con piu' peso alle alte, dove stanno le
  consonanti, e un cancello sull'energia: i respiri e il rumore di fondo non contano).
- ``mappa_griglia``: ogni attacco va sul punto piu' vicino della griglia (in beat), con una forza
  0-1 e uno spostamento massimo; due attacchi sullo stesso punto: si sposta il piu' vicino.
- ``deforma``: l'audio seguito da una mappa dei tempi (sorgente -> destinazione) con WSOLA. Le
  finestre si incollano dove la forma d'onda combacia: niente cambio d'altezza e niente "fasi" da
  phase vocoder sulla voce. Con la mappa identica esce lo stesso audio.
"""

from __future__ import annotations

import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter
from scipy.signal import correlate


def _mono(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    return x.mean(axis=0) if x.ndim == 2 else x


def attacchi(x: np.ndarray, sr: int, distanza_s: float = 0.07, soglia: float = 1.0) -> np.ndarray:
    """Istanti (s) in cui parte una sillaba. ``distanza_s``: due attacchi non stanno piu' vicini di
    cosi' (una sillaba rap a 100 BPM in sedicesimi dura 150 ms). ``soglia``: piu' alta = meno attacchi."""
    m = _mono(x)
    hop = max(1, int(sr * 0.005))
    nfft = 1024 if sr <= 48000 else 2048
    if len(m) < nfft + hop:
        return np.zeros(0)
    k = 1 + (len(m) - nfft) // hop
    idx = np.arange(nfft)[None, :] + hop * np.arange(k)[:, None]
    spec = np.abs(np.fft.rfft(m[idx] * np.hanning(nfft), axis=1))
    freq = np.fft.rfftfreq(nfft, 1 / sr)
    peso = np.clip(freq / 1500.0, 0.3, 3.0)                       # le consonanti contano di piu'
    logspec = np.log1p(200.0 * spec / (spec.max() + 1e-12))
    flux = np.concatenate([[0.0], (np.maximum(np.diff(logspec, axis=0), 0.0) * peso).sum(axis=1)])
    flux /= flux.max() + 1e-12
    # energia: niente attacchi nei silenzi (respiri leggeri, rumore della stanza)
    en = 10 * np.log10((m[idx] ** 2).mean(axis=1) + 1e-12)
    viva = en > en.max() - 38.0
    w = max(3, int(0.3 / (hop / sr)))
    soglia_adattiva = median_filter(flux, size=w, mode="nearest") + 0.06 * soglia
    g = max(1, int(distanza_s / (hop / sr)))
    picco = (flux == maximum_filter1d(flux, size=2 * g + 1, mode="nearest")) & (flux > soglia_adattiva) & viva
    # il flusso k confronta le finestre k-1 e k: il cambio sta a meta' fra i loro centri
    t = (np.nonzero(picco)[0] * hop + nfft / 2 - hop / 2) / sr
    out: list[float] = []
    for v in t:                                                   # piatti: un attacco per gruppo
        if not out or v - out[-1] >= distanza_s:
            out.append(float(v))
    return np.array(out)


def mappa_griglia(att_beat: np.ndarray, griglia: float, forza: float = 1.0,
                  massimo: float | None = None) -> list[tuple[float, float]]:
    """(beat originale, beat corretto) per gli attacchi da spostare. ``massimo`` (beat): un attacco
    piu' lontano di cosi' dalla griglia resta dov'e' (una pausa voluta, una terzina)."""
    if griglia <= 0:
        raise ValueError("grid must be > 0")
    massimo = griglia / 2 if massimo is None else massimo
    presi: dict[float, tuple[float, float]] = {}
    for b in att_beat:
        g = round(b / griglia) * griglia
        d = abs(g - b)
        if d > massimo + 1e-9:
            continue
        if g not in presi or d < abs(presi[g][0] - g):
            presi[g] = (float(b), float(b + (g - b) * forza))
    return sorted(presi.values())


def deforma(x: np.ndarray, sr: int, sorgente: list[float], destinazione: list[float], n_out: int) -> np.ndarray:
    """``x`` (canali, N) seguito dalla mappa dei tempi (secondi, crescenti): l'istante
    ``destinazione[i]`` dell'uscita suona ``sorgente[i]`` dell'ingresso. WSOLA a finestre di 40 ms."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[None, :]
    L = int(0.04 * sr) // 2 * 2
    hs = L // 2
    tol = int(0.012 * sr)
    N = x.shape[-1]
    pad = L + 2 * tol
    xp = np.pad(x, ((0, 0), (pad, pad)))
    m = xp.mean(axis=0)
    win = np.hanning(L)
    out = np.zeros((x.shape[0], n_out + L))
    norm = np.zeros(n_out + L)
    src_s, dst_s = np.asarray(sorgente, dtype=float), np.asarray(destinazione, dtype=float)
    prec = None
    for o in range(0, n_out, hs):
        # dove deve cadere l'inizio di questa finestra nell'ingresso
        p = int(round(np.interp((o + L / 2) / sr, dst_s, src_s) * sr - L / 2)) + pad
        p = int(np.clip(p, tol, N + pad + tol))
        if prec is None:
            scelta = p
        else:
            seguito = prec + hs                          # come continuerebbe la finestra di prima
            if seguito == p:
                scelta = p                               # tempo naturale: si copia e basta
            else:
                modello = m[seguito:seguito + L]
                zona = m[p - tol:p + tol + L]
                c = correlate(zona, modello, mode="valid", method="fft")
                scelta = p - tol + int(np.argmax(c))
        out[:, o:o + L] += xp[:, scelta:scelta + L] * win
        norm[o:o + L] += win
        prec = scelta
    # dove c'e' una sola finestra (l'inizio) il rapporto e' comunque il segnale: niente buchi
    return out[:, :n_out] / np.maximum(norm[:n_out], 1e-3)
