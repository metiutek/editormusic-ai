"""Render: documento -> campioni. Funzione pura del documento e dei file audio.

Catena di una traccia:
    clip (note -> strumento, oppure pezzi di file audio) -> effetti in serie
    (con automazione) -> volume -> pan -> master, piu' le mandate (post-fader)
    verso le tracce bus, che hanno i loro effetti e tornano nel master.
    Master: effetti in serie -> volume.

Mute e solo decidono solo *cosa entra* nel master: il render di ogni traccia
resta in cache per impronta (il suo JSON + tempo + file usati), quindi un mute,
un solo o una modifica a un'altra traccia non ricalcolano niente. Anteprima
della UI, analisi dell'agente ed export escono da questo stesso codice.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import sys
import threading
import weakref
from pathlib import Path

import numpy as np

from . import audio_io, campioni, canto, synth, vst
from . import effects as fx
from .model import Clip, Project, Track, to_dict

TAIL_S = 2.5          # coda dopo l'ultima nota: riverberi e rilasci
MAX_S = 20 * 60       # oltre venti minuti e' quasi certamente un errore di battute
SWING_GRID = 0.25     # lo swing globale sposta i sedicesimi in levare


def resolve(path: str, base_dir: str | None) -> Path:
    p = Path(path)
    if not p.is_absolute() and base_dir:
        p = Path(base_dir) / p
    return p


def _db(x: float) -> float:
    return 10.0 ** (x / 20.0)


# --------------------------------------------------------------------------
# tempo
# --------------------------------------------------------------------------


def song_beats(project: Project) -> float:
    return max(project.end_beat(), project.beats_per_bar)


def length_samples(project: Project, sr: int | None = None, tail: float = TAIL_S) -> int:
    sr = sr or project.sample_rate
    s = min(MAX_S, project.beat_to_s(song_beats(project)) + tail)
    return int(math.ceil(s * sr))


def beat_sample(project: Project, beat: float, sr: int) -> int:
    return int(round(beat * project.seconds_per_beat * sr))


def _swing(beat: float, swing: float) -> float:
    if swing <= 0:
        return beat
    pos = beat / SWING_GRID
    k = int(round(pos))
    if k % 2 == 1 and abs(pos - k) < 1e-3:
        return beat + SWING_GRID * swing / 3.0
    return beat


def clip_note_events(project: Project, clip: Clip, sr: int, tecniche: bool = False) -> list[tuple]:
    """Note della clip in campioni assoluti, con loop, trasposizione e swing. Con ``tecniche``
    (strumenti ``sampled``) ogni nota porta anche la sua articolazione e la dinamica interna."""
    if clip.muted or not clip.notes or clip.length <= 0:
        return []
    L = clip.loop_length if clip.loop_length > 0 else clip.length
    ripetizioni = int(math.ceil(clip.length / L - 1e-9)) if clip.loop_length > 0 else 1
    out = []
    for k in range(ripetizioni):
        for n in clip.notes:
            if clip.loop_length > 0 and n.start >= L - 1e-9:
                continue
            t = k * L + n.start
            if t >= clip.length - 1e-9 or t < 0:
                continue
            durata = min(n.length, clip.length - t)
            if durata <= 0:
                continue
            inizio = _swing(t, project.swing) + clip.start
            s0 = beat_sample(project, inizio, sr)
            s1 = beat_sample(project, inizio + durata, sr)
            p = n.pitch + clip.transpose
            if 0 <= p <= 127:
                e = (s0, max(1, s1 - s0), float(p), int(n.velocity))
                out.append((*e, n.expr, tuple(n.dyn)) if tecniche else e)
    return out


def automation_curve(project: Project, points: list[list[float]], n: int, sr: int, t0: int = 0) -> np.ndarray:
    """Curva di automazione per ``n`` campioni a partire dal campione ``t0`` della canzone."""
    pts = sorted((float(b), float(v)) for b, v in points)
    beats = (np.arange(n) + t0) / sr / project.seconds_per_beat
    return np.interp(beats, [p[0] for p in pts], [p[1] for p in pts])


# --------------------------------------------------------------------------
# cache
# --------------------------------------------------------------------------

_CACHE: dict[str, np.ndarray] = {}
_CACHE_BYTES = 900_000_000
# riproduzione, pre-render, analisi ed export rendono in thread diversi: le cache si toccano
# solo col lucchetto (tenuto per le operazioni sul dizionario, mai mentre si calcola)
_CACHE_LOCK = threading.Lock()


def _cache_get(k: str):
    with _CACHE_LOCK:
        v = _CACHE.pop(k, None)
        if v is not None:
            _CACHE[k] = v   # in fondo: usato di recente
        return v


def _cache_put(k: str, v: np.ndarray) -> None:
    with _CACHE_LOCK:
        _CACHE.pop(k, None)
        peso = sum(x.nbytes for x in _CACHE.values())
        while _CACHE and peso + v.nbytes > _CACHE_BYTES:
            peso -= _CACHE.pop(next(iter(_CACHE))).nbytes
        _CACHE[k] = v


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()
        _PIENE.clear()
        _PARZIALI.clear()
    synth.clear_cache()
    campioni.svuota()


# uno strumento registrato entra nelle chiavi della cache come un file: installarlo rifa' la traccia
_STRUMENTO = "strumento:"


def _asset_firma(project: Project, ids: set[str], base_dir: str | None) -> list:
    out = [campioni.firma(i[len(_STRUMENTO):]) for i in sorted(ids) if i.startswith(_STRUMENTO)]
    for a in project.assets:
        if a.id in ids:
            p = resolve(a.path, base_dir)
            try:
                out.append([a.id, str(p), p.stat().st_mtime_ns])
            except OSError:
                out.append([a.id, str(p), 0])
    return out


def _asset_usati(track: Track) -> set[str]:
    ids = {c.asset for c in track.clips if c.asset}
    if track.instrument and track.instrument.type == "sampler":
        par = track.instrument.params
        if par.get("asset"):
            ids.add(par["asset"])
        ids.update((par.get("map") or {}).values())
    if track.instrument and track.instrument.type == "sampled":
        ids.add(_STRUMENTO + str(track.instrument.params.get("instrument", "")))
    return ids


def track_key(project: Project, track: Track, sr: int, n: int, base_dir: str | None) -> str:
    d = to_dict(track)
    for k in ("mute", "solo", "sends", "name", "color", "role"):
        d.pop(k, None)
    # l'autotune "sulla tonalita' della canzone" cambia se cambia la tonalita'
    tono = [project.key, project.mode] if any(e.type == "autotune" for e in track.effects) else None
    blob = json.dumps([d, project.bpm, project.swing, sr, n, _asset_firma(project, _asset_usati(track), base_dir), tono,
                       *vst.firma(track.effects)],
                      sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()


# --------------------------------------------------------------------------
# tracce
# --------------------------------------------------------------------------


def _loader(project: Project, base_dir: str | None, sr: int):
    def carica(asset_id: str):
        try:
            a = project.asset(asset_id)
        except KeyError:
            return None
        try:
            return audio_io.load(resolve(a.path, base_dir), sr)
        except audio_io.AudioError:
            return None
    return carica


def _fade(n: int, fi: int, fo: int, j0: int = 0, j1: int | None = None) -> np.ndarray | None:
    """Guadagno di fade-in/fade-out di una clip lunga ``n``, solo il tratto [j0, j1): la
    riproduzione a pezzi non alloca la curva di tutta la clip a ogni pezzo."""
    if fi <= 0 and fo <= 0:
        return None
    j1 = n if j1 is None else min(j1, n)
    j0 = max(0, min(j0, j1))
    i = np.arange(j0, j1, dtype=np.float64)
    g = np.ones(j1 - j0)
    if fi > 0:
        m = min(fi, n)
        q = i < m
        g[q] = np.sin(i[q] * (np.pi / 2 / max(1, m - 1))) ** 2
    if fo > 0:
        m = min(fo, n)
        q = i >= n - m
        g[q] *= np.cos((i[q] - (n - m)) * (np.pi / 2 / max(1, m - 1))) ** 2
    return g


# file audio trasposti: il ricampionamento del file intero si fa una volta, non a ogni pezzo
_TRASPOSTI: dict[tuple, tuple] = {}


def _trasposto(src: np.ndarray, semitoni: float) -> np.ndarray:
    k = (id(src), float(semitoni))
    with _CACHE_LOCK:
        v = _TRASPOSTI.get(k)
    if v is not None and v[0]() is src:
        return v[1]
    y = synth._resample(src, 2 ** (semitoni / 12.0))
    with _CACHE_LOCK:
        while len(_TRASPOSTI) >= 8:
            _TRASPOSTI.pop(next(iter(_TRASPOSTI)))
        _TRASPOSTI[k] = (weakref.ref(src), y)
    return y


def _audio_clip(project: Project, clip: Clip, sr: int, n: int, carica, a: int = 0,
                fine: int | None = None) -> tuple[int, np.ndarray] | None:
    """(inizio, campioni) della clip audio, tagliata a ``n``. Con ``a``/``fine`` solo il tratto
    [a, fine) della canzone: stessi campioni del render intero, senza copiare tutto il file."""
    if clip.muted or not clip.asset:
        return None
    src = carica(clip.asset)
    if src is None:
        return None
    if clip.transpose:
        src = _trasposto(src, clip.transpose)
    s0 = beat_sample(project, clip.start, sr)
    lung = beat_sample(project, clip.start + clip.length, sr) - s0
    if lung <= 0 or s0 >= n:
        return None
    i0 = int(clip.offset * sr)
    fine = n if fine is None else min(n, fine)
    if clip.loop_length > 0:
        L = max(1, beat_sample(project, clip.loop_length, sr))
        pezzo = src[:, i0:i0 + L]
        if pezzo.shape[-1] == 0:
            return None
        tot = lung                                   # il giro si ripete fino alla fine della clip
    else:
        pezzo = None
        tot = max(0, min(lung, src.shape[-1] - i0))  # il file puo' finire prima della clip
    j0, j1 = max(0, a - s0), min(tot, fine - s0)    # tratto della clip che serve
    if tot == 0 or j1 <= j0:
        return None
    if pezzo is not None:
        seg = pezzo[:, np.arange(j0, j1) % pezzo.shape[-1]]
    else:
        seg = src[:, i0 + j0:i0 + j1]
    seg = seg.astype(np.float64) * _db(clip.gain_db)
    g = _fade(tot, beat_sample(project, clip.fade_in, sr), beat_sample(project, clip.fade_out, sr), j0, j1)
    if g is not None:
        seg = seg * g
    return s0 + j0, seg


def render_track_dry(project: Project, track: Track, sr: int, n: int, base_dir: str | None) -> np.ndarray:
    """Il suono della traccia prima di effetti, volume e pan."""
    out = np.zeros((2, n), dtype=np.float64)
    if track.kind != "bus" and track.clips:
        # gia' pronto dal pre-render (stessi campioni): export e analisi non risintetizzano
        piena = _piena(_chiave_piena(project, track, sr, base_dir))
        if piena is not None:
            m = min(n, piena.shape[-1])
            out[:, :m] = piena[:, :m]
            return out
    carica = _loader(project, base_dir, sr)
    if track.kind == "midi" and track.instrument is not None:
        inst = track.instrument
        for clip in track.clips:
            if inst.type == "voice":
                y = canto.render_clip(project, clip, inst.params, n, sr, hash_seed(track.id, clip.id))
            else:
                ev = clip_note_events(project, clip, sr, inst.type == "sampled")
                if not ev:
                    continue
                y = synth.render_notes(inst.type, inst.params, ev, n, sr, carica, seed=hash_seed(track.id, clip.id))
            g = _db(clip.gain_db)
            if clip.fade_in or clip.fade_out:
                s0 = beat_sample(project, clip.start, sr)
                s1 = min(n, beat_sample(project, clip.end, sr))
                f = _fade(max(0, s1 - s0), beat_sample(project, clip.fade_in, sr), beat_sample(project, clip.fade_out, sr))
                if f is not None and s1 > s0:
                    y = y.astype(np.float64)
                    y[:, s0:s1] *= f
                    y[:, s1:] = 0.0
            out += y * g
    elif track.kind == "audio":
        for clip in track.clips:
            r = _audio_clip(project, clip, sr, n, carica)
            if r is None:
                continue
            s0, seg = r
            m = min(seg.shape[-1], n - s0)
            out[:, s0:s0 + m] += seg[:, :m]
    return out


def hash_seed(*parti) -> int:
    return int.from_bytes(hashlib.blake2b("|".join(map(str, parti)).encode(), digest_size=4).digest(), "little")


def apply_one(project: Project, x: np.ndarray, effect, i: int, automation: list, sr: int, seed: int,
              t0: int = 0) -> np.ndarray:
    """L'effetto ``i`` di una catena, con le sue automazioni (``fx.<i>.<param>``).
    ``t0``: primo campione di ``x`` nella canzone (render a pezzi)."""
    ctx = {"bpm": project.bpm, "sr": sr, "seed": seed, "key": project.key, "mode": project.mode, "t0": t0}
    n = x.shape[-1]
    curve = {}
    for a in automation:
        parti = a.target.split(".")
        if len(parti) == 3 and parti[0] == "fx" and parti[1] == str(i) and a.points:
            curve[parti[2]] = automation_curve(project, a.points, n, sr, t0)
    return fx.apply(effect.type, x, sr, effect.params, ctx, curve)


def apply_chain(project: Project, x: np.ndarray, effects: list, automation: list, sr: int, seed: int,
                t0: int = 0) -> np.ndarray:
    for i, e in enumerate(effects):
        if not e.enabled or e.type not in fx.REGISTRY:
            continue
        x = apply_one(project, x, e, i, automation, sr, seed, t0)
    return x


def fader(project: Project, x: np.ndarray, volume_db: float, pan: float, automation: list, sr: int,
          t0: int = 0) -> np.ndarray:
    n = x.shape[-1]
    vol = next((a for a in automation if a.target == "volume" and a.points), None)
    pn = next((a for a in automation if a.target == "pan" and a.points), None)
    g = np.power(10.0, automation_curve(project, vol.points, n, sr, t0) / 20.0) if vol else _db(volume_db)
    if pn:
        p = np.clip(automation_curve(project, pn.points, n, sr, t0), -1, 1)
        th = (p + 1) * np.pi / 4
        gl, gr = np.cos(th) * np.sqrt(2), np.sin(th) * np.sqrt(2)
    else:
        gl, gr = synth._pan_gains(pan)
    return np.stack([x[0] * g * gl, x[1] * g * gr])


def render_track(project: Project, track: Track, sr: int, n: int, base_dir: str | None,
                 bus_input: np.ndarray | None = None, key: str | None = None) -> np.ndarray:
    """Traccia completa, post-fader (in cache per impronta)."""
    k = key or track_key(project, track, sr, n, base_dir)
    hit = _cache_get(k)
    if hit is not None:
        return hit
    x = bus_input.astype(np.float64) if bus_input is not None else render_track_dry(project, track, sr, n, base_dir)
    if np.any(x):
        x = apply_chain(project, x, track.effects, track.automation, sr, hash_seed(track.id))
    x = fader(project, x, track.volume_db, track.pan, track.automation, sr).astype(np.float32)
    _cache_put(k, x)
    return x


# --------------------------------------------------------------------------
# mix
# --------------------------------------------------------------------------


def audible(project: Project) -> set[str]:
    """Tracce che arrivano al master, dato mute e solo."""
    solo = {t.id for t in project.tracks if t.solo and not t.mute}
    out = {t.id for t in project.tracks if t.kind != "bus" and not t.mute and (not solo or t.id in solo)}
    for t in project.tracks:
        if t.kind == "bus" and not t.mute:
            # un bus suona se gli arriva qualcosa da una traccia udibile
            if any(s.bus == t.id for x in project.tracks if x.id in out for s in x.sends):
                out.add(t.id)
    return out


def _chiave_bus(project: Project, bus: Track, sr: int, n: int, base_dir: str | None, sorgenti: list) -> str:
    """Impronta di un bus: la sua traccia piu' le impronte e i livelli delle mandate che riceve."""
    return hashlib.sha1((track_key(project, bus, sr, n, base_dir) +
                         json.dumps(sorgenti, sort_keys=True)).encode()).hexdigest()


def _chiavi(project: Project, base_dir: str | None, sr: int, n: int) -> dict:
    """Le impronte del mix: tracce udibili, bus che ricevono qualcosa, mix col master.
    Le stesse in render, render a pezzi e pre-render: chi trova un'impronta in cache la ritaglia."""
    ok = audible(project)
    tracce = {t.id: track_key(project, t, sr, n, base_dir) for t in project.tracks
              if t.kind != "bus" and t.id in ok}
    sorgenti: dict[str, list] = {}
    for t in project.tracks:
        if t.id in tracce:
            for s in t.sends:
                sorgenti.setdefault(s.bus, []).append([tracce[t.id], round(s.level_db, 3)])
    bus = {t.id: _chiave_bus(project, t, sr, n, base_dir, sorgenti[t.id]) for t in project.tracks
           if t.kind == "bus" and t.id in ok and t.id in sorgenti}
    mix = hashlib.sha1(json.dumps(["mix", list(tracce.values()), list(bus.values()), to_dict(project.master),
                                   sr, n, *vst.firma(project.master.effects)], sort_keys=True, default=str).encode()).hexdigest()
    return {"ok": ok, "tracce": tracce, "bus": bus, "mix": mix}


def _catena_in_processo(dati: dict, x: np.ndarray, sr: int, master: bool) -> np.ndarray:
    """Nel processo del pre-render: effetti e fader dell'unica traccia di ``dati`` (come
    ``render_track``), oppure gli effetti e il volume del master (come ``render``)."""
    p = Project.from_obj(dati)
    x = x.astype(np.float64)
    if master:
        return _master(p, x, sr).astype(np.float32)
    t = p.tracks[0]
    if np.any(x):
        x = apply_chain(p, x, t.effects, t.automation, sr, hash_seed(t.id))
    return fader(p, x, t.volume_db, t.pan, t.automation, sr).astype(np.float32)


def _master(project: Project, x: np.ndarray, sr: int) -> np.ndarray:
    if project.master.effects and np.any(x):
        x = apply_chain(project, x, project.master.effects, [], sr, hash_seed("master"))
    return x * _db(project.master.volume_db)


def _aspetta(lavori: dict, stop) -> dict | None:
    """Aspetta i lavori sui processi; ``stop()`` vero li cancella. -> {futuro: risultato} o None."""
    from concurrent.futures import FIRST_COMPLETED, wait
    attesi, fatti = set(lavori), {}
    try:
        while attesi:
            if stop and stop():
                for f in attesi:
                    f.cancel()
                return None
            finiti, attesi = wait(attesi, timeout=0.1, return_when=FIRST_COMPLETED)
            for f in finiti:
                fatti[f] = f.result()
    except BaseException:
        for f in attesi:
            f.cancel()
        raise
    return fatti


def _stems_fase(project: Project, base_dir: str | None, sr: int, n: int, lavori: list, stop, pool) -> dict | None:
    """[(traccia, impronta, ingresso del bus o None)] -> {id: traccia post-fader}; None se fermato."""
    out: dict[str, np.ndarray] = {}
    if pool is None:
        for t, k, ingresso in lavori:
            if stop and stop():
                return None
            out[t.id] = render_track(project, t, sr, n, base_dir, bus_input=ingresso, key=k)
        return out
    pd = to_dict(project)
    futuri: dict = {}
    for t, k, ingresso in lavori:
        pronta = _cache_get(k)
        if pronta is not None:
            out[t.id] = pronta
            continue
        x = ingresso if ingresso is not None else render_track_dry(project, t, sr, n, base_dir).astype(np.float32)
        futuri[pool.submit(_catena_in_processo, {**pd, "tracks": [to_dict(t)]}, x, sr, False)] = (t, k)
    fatti = _aspetta(futuri, stop)
    if fatti is None:
        return None
    for f, (t, k) in futuri.items():
        _cache_put(k, fatti[f])
        out[t.id] = fatti[f]
    return out


def render_stems(project: Project, base_dir: str | None, sr: int | None = None,
                 n: int | None = None, stop=None, pool=None) -> tuple[dict[str, np.ndarray], int]:
    """Ogni traccia udibile post-fader (bus compresi), senza il master.
    ``stop()`` vero: si smette (pre-render superato da una modifica) e le tracce tornano a meta'.
    ``pool``: effetti e fader delle tracce sui processi del pre-render."""
    sr = sr or project.sample_rate
    n = n or length_samples(project, sr)
    ch = _chiavi(project, base_dir, sr, n)
    tracce = [(t, ch["tracce"][t.id], None) for t in project.tracks if t.id in ch["tracce"]]
    stems = _stems_fase(project, base_dir, sr, n, tracce, stop, pool)
    if stems is None:
        return {}, n
    ingressi: dict[str, np.ndarray] = {}
    for t in project.tracks:
        if t.id in stems:
            for s in t.sends:
                ingressi.setdefault(s.bus, np.zeros((2, n), dtype=np.float32))
                ingressi[s.bus] += stems[t.id] * np.float32(_db(s.level_db))
    bus = [(t, ch["bus"][t.id], ingressi[t.id]) for t in project.tracks if t.id in ch["bus"]]
    fatti = _stems_fase(project, base_dir, sr, n, bus, stop, pool)
    if fatti is None:
        return stems, n
    stems.update(fatti)
    return stems, n


def _mixa(project: Project, stems: dict[str, np.ndarray], n: int) -> np.ndarray:
    x = np.zeros((2, n), dtype=np.float64)
    for y in stems.values():
        x += y
    return x


# --------------------------------------------------------------------------
# render a pezzi: la riproduzione parte subito e segue le modifiche mentre suona
# --------------------------------------------------------------------------

PREROLL_S = 3.0   # quanto prima del pezzo si renderizza: code di riverberi/delay, inviluppi dei compressori


def _dry_key(project: Project, track: Track, sr: int, a: int, n: int, base_dir: str | None) -> str:
    """Impronta del suono "a secco" di un tratto: non cambia se cambiano effetti, volume o pan."""
    d = to_dict(track)
    for k in ("mute", "solo", "sends", "name", "color", "role", "volume_db", "pan", "effects", "automation"):
        d.pop(k, None)
    blob = json.dumps(["dry", d, project.bpm, project.swing, project.time_sig, sr, a, n,
                       _asset_firma(project, _asset_usati(track), base_dir)], sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()


# --------------------------------------------------------------------------
# tracce intere gia' pronte (pre-render in background)
# --------------------------------------------------------------------------

# il suono a secco di ogni traccia per tutta la canzone, calcolato dopo ogni modifica da un thread
# (``prepara``): la riproduzione a pezzi ne ritaglia un tratto invece di risintetizzare le note
_PIENE: dict[str, np.ndarray] = {}
_PIENE_MAX = 900_000_000


def _chiave_piena(project: Project, track: Track, sr: int, base_dir: str | None) -> str:
    return _dry_key(project, track, sr, -1, -1, base_dir)


def _fine_traccia(project: Project, track: Track, sr: int) -> int:
    fine = max((c.end for c in track.clips), default=0.0)
    return beat_sample(project, fine, sr) + int(sr * synth._CODA_MAX_S)


# il pre-render va a blocchi: una modifica nuova lo ferma entro un blocco, non a fine traccia
# (stessi campioni del render intero). Farlo aspettare mentre si servono i pezzi e' peggio:
# le tracce restano da risintetizzare piu' a lungo (misurato).
PREPARA_BLOCCO_S = 6.0


def _metti_piena(k: str, y: np.ndarray) -> None:
    with _CACHE_LOCK:
        _PIENE.pop(k, None)
        peso = sum(v.nbytes for v in _PIENE.values())
        while _PIENE and peso + y.nbytes > _PIENE_MAX:
            peso -= _PIENE.pop(next(iter(_PIENE))).nbytes
        _PIENE[k] = y


def _piena(k: str) -> np.ndarray | None:
    with _CACHE_LOCK:
        pronta = _PIENE.pop(k, None)
        if pronta is not None:
            _PIENE[k] = pronta          # in fondo: usata di recente
        return pronta


# --------------------------------------------------------------------------
# pre-render su piu' processi: la sintesi in numpy tiene il GIL a lungo, in un thread solo
# una canzone di 2'30" con 4 pad ci metteva ~90 s e intanto i pezzi del play aspettavano la CPU
# (3 s di audio in 7-20 s, misurato). In processi a parte, a blocchi lunghi, ci mette ~10 s.
# --------------------------------------------------------------------------

PROCESSI_BLOCCO_S = 15.0     # blocchi lunghi: una nota a cavallo di due blocchi si sintetizza due volte
_POOL = None
_POOL_LOCK = threading.Lock()


def _processi() -> int:
    v = os.environ.get("MEDIT_PRERENDER_PROCESSI")
    if v is not None:
        return max(0, int(v))
    # pochi: su un portatile tanti processi a pieno abbassano la frequenza di tutti i core e il
    # thread del play, che intanto risintetizza da se', rallenta (misurato con 6 su un i7-1280P)
    return max(0, min(4, (os.cpu_count() or 1) // 4))


def _inizio_processo() -> None:
    """Nei processi del pre-render: priorita' bassa (il play e la UI vengono prima) e una cache
    di note piccola (ogni blocco si fa una volta)."""
    synth._NOTE_MAX = 50_000_000
    campioni._CAMPIONI_MAX = 120_000_000
    with contextlib.suppress(Exception):
        if sys.platform == "win32":
            import ctypes
            k = ctypes.windll.kernel32
            k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000)   # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(5)


def _pool():
    global _POOL
    n = _processi()
    if n <= 0:
        return None
    with _POOL_LOCK:
        if _POOL is None:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor
            _POOL = ProcessPoolExecutor(max_workers=n, mp_context=mp.get_context("spawn"),
                                        initializer=_inizio_processo)
        return _POOL


def _pool_rotto() -> None:
    global _POOL
    with _POOL_LOCK:
        if _POOL is not None:
            with contextlib.suppress(Exception):
                _POOL.shutdown(wait=False, cancel_futures=True)
        _POOL = None


_W_PROGETTO: tuple[str, Project] | None = None


def _tratto_in_processo(firma: str, dati: dict, sr: int, a: int, m: int, base_dir: str | None) -> np.ndarray:
    """Nel processo del pre-render: il tratto [a, a+m) a secco dell'unica traccia di ``dati``."""
    global _W_PROGETTO
    if _W_PROGETTO is None or _W_PROGETTO[0] != firma:
        _W_PROGETTO = (firma, Project.from_obj(dati))
    p = _W_PROGETTO[1]
    return _dry_tratto(p, p.tracks[0], sr, a, m, base_dir)


class _Parziale:
    """Una traccia a secco che i processi stanno calcolando a blocchi: i blocchi gia' pronti
    servono subito alla riproduzione, senza aspettare la traccia intera."""

    def __init__(self, n: int, passo: int):
        self.y = np.zeros((2, n), dtype=np.float32)
        self.passo = passo
        self.pronti: set[int] = set()

    def blocchi(self) -> list[int]:
        return list(range(0, self.y.shape[-1], self.passo))

    def copre(self, a: int, n: int) -> bool:
        fine = min(a + n, self.y.shape[-1])
        if fine <= a:
            return True
        return all(b in self.pronti for b in range((a // self.passo) * self.passo, fine, self.passo))


# tracce a meta' (chiave -> _Parziale): restano tra un pre-render e il successivo, cosi' una
# modifica a una traccia non butta i blocchi gia' fatti delle altre
_PARZIALI: dict[str, _Parziale] = {}


def _ritaglia_parziale(k: str, a: int, n: int) -> np.ndarray | None:
    with _CACHE_LOCK:
        p = _PARZIALI.get(k)
        if p is None or not p.copre(a, n):
            return None
        out = np.zeros((2, n), dtype=np.float32)
        m = min(n, p.y.shape[-1] - a)
        if m > 0:
            out[:, :m] = p.y[:, a:a + m]
        return out


def _prepara_in_processi(project: Project, tracce: list, base_dir: str | None, sr: int, stop, pool,
                         cursore=None) -> tuple[int, bool]:
    """Le tracce [(chiave, traccia, lunghezza)] a blocchi sui processi. -> (fatte, fermato).

    Pochi blocchi alla volta, sempre quelli piu' vicini al cursore della riproduzione (``cursore()``
    in campioni): il pezzo che sta per suonare e' pronto per primo."""
    from concurrent.futures import FIRST_COMPLETED, wait
    pd = to_dict(project)
    passo = max(1, int(PROCESSI_BLOCCO_S * sr))
    vive = {k for k, _, _ in tracce}
    with _CACHE_LOCK:
        for k in [k for k in _PARZIALI if k not in vive]:
            del _PARZIALI[k]            # tracce cambiate o della canzone di prima
        for k, _, n in tracce:
            if k not in _PARZIALI or _PARZIALI[k].passo != passo or _PARZIALI[k].y.shape[-1] != n:
                _PARZIALI[k] = _Parziale(n, passo)
        da_fare = [(k, b) for k, _, _ in tracce for b in _PARZIALI[k].blocchi() if b not in _PARZIALI[k].pronti]
    dati = {k: {**pd, "tracks": [to_dict(t)]} for k, t, _ in tracce}
    lunghe = {k: n for k, _, n in tracce}
    fatte = 0

    def finita(k: str) -> bool:
        nonlocal fatte
        with _CACHE_LOCK:
            p = _PARZIALI.get(k)
            if p is None or len(p.pronti) < len(p.blocchi()):
                return False
            del _PARZIALI[k]
        _metti_piena(k, p.y)
        fatte += 1
        return True

    for k in list(lunghe):
        finita(k)                       # gia' completa da un giro precedente
    in_volo: dict = {}
    quanti = max(1, _processi()) + 1
    try:
        while da_fare or in_volo:
            if stop and stop():
                for f in in_volo:
                    f.cancel()
                return fatte, True
            if da_fare and len(in_volo) < quanti:
                c = int(cursore() or 0) if cursore else 0
                # prima i blocchi dal cursore in avanti (il piu' vicino), poi quelli prima
                da_fare.sort(key=lambda kb: (kb[1] + passo <= c, abs(kb[1] - c) if kb[1] + passo > c else -kb[1]))
                while da_fare and len(in_volo) < quanti:
                    k, b = da_fare.pop(0)
                    m = min(passo, lunghe[k] - b)
                    in_volo[pool.submit(_tratto_in_processo, k, dati[k], sr, b, m, base_dir)] = (k, b)
            finiti, _ = wait(set(in_volo), timeout=0.1, return_when=FIRST_COMPLETED)
            for f in finiti:
                k, b = in_volo.pop(f)
                y = f.result()
                with _CACHE_LOCK:
                    p = _PARZIALI.get(k)
                    if p is not None:
                        p.y[:, b:b + y.shape[-1]] = y
                        p.pronti.add(b)
                finita(k)
    except BaseException:
        for f in in_volo:
            f.cancel()
        raise
    return fatte, False


def prepara(project: Project, base_dir: str | None, sr: int | None = None, stop=None, attesa: bool = True,
            processi: bool = False, cursore=None) -> int:
    """Calcola (una volta per contenuto) il suono a secco intero delle tracce che non l'hanno.
    ``stop()`` vero = arriva una modifica nuova: si smette, anche a meta' traccia.
    ``attesa=False``: le frasi di un motore di canto lento non si aspettano, vanno nella sua coda
    e la traccia resta da fare (si rifa' quando la coda e' vuota). ``processi``: le tracce di note
    (non la voce, che ha il suo motore e la sua coda in questo processo) vanno sui processi del
    pre-render, se ci sono, a blocchi dal ``cursore()`` della riproduzione in avanti. Restituisce
    quante tracce ha fatto."""
    sr = sr or project.sample_rate
    fatte = 0
    passo = max(1, int(PREPARA_BLOCCO_S * sr))
    pool = _pool() if processi else None
    if pool is not None:
        fuori = []
        for t in project.tracks:
            if t.kind == "midi" and t.clips and t.instrument is not None and t.instrument.type != "voice":
                k = _chiave_piena(project, t, sr, base_dir)
                if _piena(k) is None:
                    fuori.append((k, t, _fine_traccia(project, t, sr)))
        if fuori:
            try:
                f, fermato = _prepara_in_processi(project, fuori, base_dir, sr, stop, pool, cursore)
            except Exception:
                _pool_rotto()            # un processo morto: il resto si fa qui, come prima
            else:
                fatte += f
                if fermato:
                    return fatte
    for t in project.tracks:
        if stop and stop():
            break
        if t.kind == "bus" or not t.clips:
            continue
        k = _chiave_piena(project, t, sr, base_dir)
        if _piena(k) is not None:
            continue
        n = _fine_traccia(project, t, sr)
        y = np.zeros((2, n), dtype=np.float32)
        fermato = False
        with contextlib.nullcontext() if attesa else canto.senza_attesa(solo_coda=True) as ant:
            for a in range(0, n, passo):
                if stop and stop():
                    fermato = True
                    break
                m = min(passo, n - a)
                y[:, a:a + m] = _dry_tratto(project, t, sr, a, m, base_dir)
        if fermato:
            break
        if ant is not None and ant.mancanti:
            continue                    # la voce vera non e' ancora pronta: la traccia aspetta
        _metti_piena(k, y)
        fatte += 1
    return fatte


def prepara_stems(project: Project, base_dir: str | None, sr: int | None = None, stop=None,
                  processi: bool = False) -> bool:
    """Dopo ``prepara``: le tracce intere con effetti e fader e il mix col master (gli stessi
    dell'export) in cache, cosi' un pezzo del play e' un ritaglio invece di rifare riverberi,
    compressori e limiter (misurato: ~0.5 s per 3 s di audio). Solo se ogni traccia ha gia' il
    suono a secco pronto (con una voce ancora in coda: dopo). -> True se ha finito."""
    sr = sr or project.sample_rate
    for t in project.tracks:
        if t.kind != "bus" and t.clips and _piena(_chiave_piena(project, t, sr, base_dir)) is None:
            return False
    pool = _pool() if processi else None
    n = length_samples(project, sr)
    km = _chiavi(project, base_dir, sr, n)["mix"]
    if _cache_get(km) is not None:
        return True
    try:
        stems, _ = render_stems(project, base_dir, sr, n, stop=stop, pool=pool)
        if stop and stop():
            return False
        x = _mixa(project, stems, n)
        if pool is None:
            y = _master(project, x, sr).astype(np.float32)
        else:
            f = pool.submit(_catena_in_processo, {**to_dict(project), "tracks": []}, x, sr, True)
            fatti = _aspetta({f: None}, stop)
            if fatti is None:
                return False
            y = fatti[f]
    except Exception:
        if pool is None:
            raise
        _pool_rotto()
        return False
    _cache_put(km, y)
    return True


def render_track_dry_window(project: Project, track: Track, sr: int, a: int, n: int,
                            base_dir: str | None) -> np.ndarray:
    """Il tratto [a, a+n) di ``render_track_dry``: stesse note, stessi semi, stesso suono."""
    k = _dry_key(project, track, sr, a, n, base_dir)
    hit = _cache_get(k)
    if hit is not None:
        return hit
    kp = _chiave_piena(project, track, sr, base_dir) if track.kind != "bus" else None
    with _CACHE_LOCK:
        piena = _PIENE.get(kp) if kp else None
    if piena is not None:
        out = np.zeros((2, n), dtype=np.float32)
        m = min(n, piena.shape[-1] - a)
        if m > 0:
            out[:, :m] = piena[:, a:a + m]
        return out
    if kp:
        pezzo = _ritaglia_parziale(kp, a, n)     # i blocchi che servono sono gia' pronti
        if pezzo is not None:
            return pezzo
    prima = canto.mancanti()
    out = _dry_tratto(project, track, sr, a, n, base_dir)
    if canto.mancanti() == prima:       # con frasi cantate dalla guida al posto del motore vero: niente cache
        _cache_put(k, out)
    return out


def _dry_tratto(project: Project, track: Track, sr: int, a: int, n: int, base_dir: str | None) -> np.ndarray:
    """Il tratto [a, a+n) del suono a secco, risintetizzato (senza cache)."""
    out = np.zeros((2, n), dtype=np.float64)
    carica = _loader(project, base_dir, sr)
    fine = a + n
    if track.kind == "midi" and track.instrument is not None:
        inst = track.instrument
        for clip in track.clips:
            s0c = beat_sample(project, clip.start, sr)
            s1c = beat_sample(project, clip.end, sr)
            # la voce comincia prima della clip: consonanti e respiro anticipano il battito
            anticipo = int(sr * 0.5) if inst.type == "voice" else 0
            if s0c - anticipo >= fine or s1c + int(sr * synth._CODA_MAX_S) < a:
                continue
            if inst.type == "voice":
                y = canto.render_clip(project, clip, inst.params, n, sr, hash_seed(track.id, clip.id), start=a)
            else:
                ev = clip_note_events(project, clip, sr, inst.type == "sampled")
                if not ev:
                    continue
                y = synth.render_notes(inst.type, inst.params, ev, n, sr, carica, seed=hash_seed(track.id, clip.id),
                                       start=a)
            g = _db(clip.gain_db)
            if clip.fade_in or clip.fade_out:
                i0, i1 = max(a, s0c), min(fine, s1c)
                f = _fade(max(0, s1c - s0c), beat_sample(project, clip.fade_in, sr), beat_sample(project, clip.fade_out, sr),
                          i0 - s0c, i1 - s0c)
                if f is not None and s1c > s0c:
                    y = y.astype(np.float64)
                    if i1 > i0:
                        y[:, i0 - a:i1 - a] *= f
                    y[:, max(0, s1c - a):] = 0.0
            out += y * g
    elif track.kind == "audio":
        for clip in track.clips:
            s0c = beat_sample(project, clip.start, sr)
            s1c = beat_sample(project, clip.end, sr)
            if s0c >= fine or s1c <= a or clip.muted:
                continue
            r = _audio_clip(project, clip, sr, s1c + 1, carica, a, fine)
            if r is None:
                continue
            s0, seg = r
            i0, i1 = max(a, s0), min(fine, s0 + seg.shape[-1])
            if i1 > i0:
                out[:, i0 - a:i1 - a] += seg[:, i0 - s0:i1 - s0]
    return out.astype(np.float32)


def render_window(project: Project, base_dir: str | None, start: int, length: int,
                  sr: int | None = None, master: bool = True) -> np.ndarray:
    """Il mix del tratto [start, start+length) in campioni, (2, length) float32.

    Si parte ``PREROLL_S`` prima, cosi' riverberi, delay e compressori arrivano gia' "caldi";
    il risultato e' quello del render completo a meno delle code piu' lunghe del pre-roll.
    Serve alla riproduzione: suona da subito e un cambio si sente in pochi decimi di secondo.
    """
    sr = sr or project.sample_rate
    tot = length_samples(project, sr)
    ch = _chiavi(project, base_dir, sr, tot)
    if master:
        mix = _cache_get(ch["mix"])
        if mix is not None:
            # il mix intero col master e' pronto (pre-render): il pezzo e' il tratto dell'export
            out = np.zeros((2, length), dtype=np.float32)
            m = min(length, mix.shape[-1] - start)
            if m > 0:
                out[:, :m] = mix[:, start:start + m]
            return out
    # inviluppi e filtri mobili lavorano a blocchi: si parte sulla stessa griglia del render completo
    a = max(0, start - int(PREROLL_S * sr)) // 1024 * 1024
    pre = start - a
    n = pre + length
    x = np.zeros((2, n), dtype=np.float64)
    ingressi: dict[str, np.ndarray] = {}

    def ritaglio(stem: np.ndarray) -> np.ndarray:
        y = np.zeros((2, n), dtype=np.float64)
        m = min(n, stem.shape[-1] - a)
        if m > 0:
            y[:, :m] = stem[:, a:a + m]
        return y

    for t in project.tracks:
        if t.id not in ch["tracce"]:
            continue
        stem = _cache_get(ch["tracce"][t.id])
        if stem is not None:
            # la traccia intera con effetti e fader e' pronta (pre-render): e' il tratto dell'export
            y = ritaglio(stem)
        else:
            y = render_track_dry_window(project, t, sr, a, n, base_dir).astype(np.float64)
            if np.any(y):
                y = apply_chain(project, y, t.effects, t.automation, sr, hash_seed(t.id), a)
            y = fader(project, y, t.volume_db, t.pan, t.automation, sr, a)
        x += y
        for s in t.sends:
            ingressi.setdefault(s.bus, np.zeros((2, n), dtype=np.float64))
            ingressi[s.bus] += y * _db(s.level_db)
    for t in project.tracks:
        if t.id not in ch["bus"]:
            continue
        stem = _cache_get(ch["bus"][t.id])
        if stem is not None:
            x += ritaglio(stem)
            continue
        y = ingressi[t.id]
        if np.any(y):
            y = apply_chain(project, y, t.effects, t.automation, sr, hash_seed(t.id), a)
        x += fader(project, y, t.volume_db, t.pan, t.automation, sr, a)
    if master:
        if project.master.effects and np.any(x):
            x = apply_chain(project, x, project.master.effects, [], sr, hash_seed("master"), a)
        x = x * _db(project.master.volume_db)
    return x[:, pre:].astype(np.float32)


def _bus_input(project: Project, bus: Track, base_dir: str | None, sr: int, n: int) -> np.ndarray:
    """Quello che arriva a un bus dalle mandate delle tracce udibili (come in render_stems)."""
    ok = audible(project)
    x = np.zeros((2, n), dtype=np.float64)
    for t in project.tracks:
        if t.kind == "bus" or t.id not in ok:
            continue
        for s in t.sends:
            if s.bus == bus.id:
                x += render_track(project, t, sr, n, base_dir) * _db(s.level_db)
    return x


def _fx_prima(target: str, index: int) -> bool:
    """Automazione ``fx.<i>.<param>`` di un effetto che sta prima di ``index``."""
    parti = str(target).split(".")
    return len(parti) == 3 and parti[0] == "fx" and parti[1].isdigit() and int(parti[1]) < index


def chain_tap(project: Project, target: str, index: int, base_dir: str | None = None,
              sr: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Il segnale che entra nell'effetto ``index`` di una catena e quello che ne esce.

    Lo stesso codice del render: e' cio' che mostrano EQ e compressore nella UI.
    L'effetto viene applicato anche se e' spento, per far vedere cosa farebbe.
    ``target``: id di una traccia o di un bus, oppure ``"master"``.
    """
    sr = sr or project.sample_rate
    n = length_samples(project, sr)
    if str(target).lower() == "master":
        stems, n = render_stems(project, base_dir, sr)
        x = np.zeros((2, n), dtype=np.float64)
        for y in stems.values():
            x += y
        effects, automation, seed, chiave = project.master.effects, [], hash_seed("master"), None
        if not 0 <= index < len(effects):
            raise IndexError(index)
    else:
        t = next((t for t in project.tracks if t.id == target), None)
        if t is None:
            raise KeyError(target)
        effects, automation, seed = t.effects, t.automation, hash_seed(t.id)
        if not 0 <= index < len(effects):
            raise IndexError(index)
        # chiave della traccia fino all'effetto: cambiare l'effetto guardato non ricalcola l'ingresso
        d = to_dict(t)
        for k in ("mute", "solo", "sends", "name", "color", "role", "volume_db", "pan"):
            d.pop(k, None)
        d["effects"] = d.get("effects", [])[:index]
        d["automation"] = [a for a in d.get("automation", []) if _fx_prima(a.get("target", ""), index)]
        tono = [project.key, project.mode]
        sorgenti = None
        if t.kind == "bus":
            sorgenti = [[track_key(project, x, sr, n, base_dir), s.level_db] for x in project.tracks
                        if x.id in audible(project) and x.kind != "bus" for s in x.sends if s.bus == t.id]
        blob = json.dumps(["tap", d, project.bpm, project.swing, sr, n,
                           _asset_firma(project, _asset_usati(t), base_dir), tono, sorgenti], sort_keys=True, default=str)
        chiave = hashlib.sha1(blob.encode()).hexdigest()
        x = _cache_get(chiave)
        if x is None:
            x = _bus_input(project, t, base_dir, sr, n) if t.kind == "bus" else render_track_dry(project, t, sr, n, base_dir)
            if np.any(x):
                x = apply_chain(project, x, effects[:index], automation, sr, seed)
            x = x.astype(np.float32)
            _cache_put(chiave, x)
    if chiave is None:
        x = apply_chain(project, x, effects[:index], automation, sr, seed)
    e = effects[index]
    if e.type not in fx.REGISTRY or not np.any(x):
        return x, x
    return x, apply_one(project, x.astype(np.float64), e, index, automation, sr, seed)


def render(project: Project, base_dir: str | None = None, sr: int | None = None,
           start_beat: float | None = None, end_beat: float | None = None,
           master: bool = True) -> np.ndarray:
    """La canzone (2, N) float32. ``start_beat``/``end_beat`` tagliano dopo il render
    completo, cosi' code di riverbero e compressori restano giusti."""
    sr = sr or project.sample_rate
    n = length_samples(project, sr)
    km = _chiavi(project, base_dir, sr, n)["mix"] if master else None
    pronto = _cache_get(km) if km else None
    if pronto is not None:
        x = pronto                       # dal pre-render: stessi campioni (astype sotto copia)
    else:
        stems, n = render_stems(project, base_dir, sr, n)
        x = _mixa(project, stems, n)
        if master:
            x = _master(project, x, sr)
    if start_beat is not None or end_beat is not None:
        a = beat_sample(project, start_beat or 0.0, sr)
        b = n if end_beat is None else beat_sample(project, end_beat, sr)
        x = x[:, max(0, a):max(a, b)]
    return x.astype(np.float32)


def render_note(project: Project, track: Track, pitch: int, velocity: int = 100, seconds: float = 0.6,
                base_dir: str | None = None) -> np.ndarray:
    """Una nota sola sullo strumento della traccia (per sentire il tasto del piano roll)."""
    sr = project.sample_rate
    if track.instrument is None:
        return np.zeros((2, int(sr * 0.1)), dtype=np.float32)
    n = int(sr * (seconds + 1.5))
    y = synth.render_notes(track.instrument.type, track.instrument.params, [(0, int(sr * seconds), float(pitch), velocity)],
                           n, sr, _loader(project, base_dir, sr))
    y = apply_chain(project, y.astype(np.float64), track.effects, [], sr, hash_seed(track.id))
    return fader(project, y, track.volume_db, track.pan, [], sr).astype(np.float32)
