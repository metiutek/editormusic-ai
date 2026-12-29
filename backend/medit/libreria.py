"""La libreria degli strumenti veri: quali ci sono, installarli, importare i propri.

Il catalogo punta a registrazioni libere su GitHub, ognuna fissata a un commit: si scaricano solo i
file che l'articolazione usa davvero, controllati con l'hash di git. Niente viaggia nel pacchetto.
Ogni voce porta autore e licenza (CC0 e pubblico dominio: usabili anche in musica in vendita).

``importa`` prende uno strumento SFZ qualunque, oppure una cartella di WAV (i pacchetti dei
produttori): le note si leggono dai nomi dei file (``Violin_A#3_f_rr2.wav``) e i colpi di batteria
dalle parole (``Kick 01.wav``, ``snare_tight.wav``).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import certifi
import numpy as np

from . import campioni, sfz

_SI, _VSCO = "sfzinstruments/", ("sgossner/VSCO-2-CE", "6dd651d55dde97fd4028699be9d4481f26917891")
_VS = "Versilian Studios (VSCO 2 Community Edition)"
_KARO = "Karoryfer Samples"


def _vsco(nome: str, desc: str, categoria: str, ripiego: str, mb: int, prova: str, **programmi: str) -> dict:
    return {"sound": nome, "desc": desc, "category": categoria, "fallback": ripiego, "mb": mb, "range_test": prova,
            "repo": _VSCO[0], "sha": _VSCO[1], "programs": {k: f"{v}.sfz" for k, v in programmi.items()},
            "credit": _VS, "license": "CC0-1.0"}


CATALOGO: dict[str, dict] = {
    "grand-piano": {
        "sound": "real piano", "desc": "Steinway concert grand, 4 dynamics, pedal and key noise", "category": "keys",
        "fallback": "piano", "mb": 73, "range_test": "C4 E4 G4 C5", "repo": _SI + "SplendidGrandPiano",
        "sha": "1c595d827b7fd7f0be3134aaed0f90b3662a09cf", "programs": {"sustain": "Splendid Grand Piano.sfz"},
        "credit": "AKAI, mapped by kinwie", "license": "public domain"},
    "rhodes": {
        "sound": "real electric piano", "desc": "1977 Rhodes Mark I, 5 dynamics: soul, lo-fi, R&B", "category": "keys",
        "fallback": "electric piano", "mb": 11, "range_test": "C4 E4 G4 B4", "repo": _SI + "jlearman.jRhodes3c",
        "sha": "a61459a0cbf9c8f20d269b68693c656ff352de78", "programs": {"sustain": "jRhodes3c-looped-flac-sfz/_jRhodes-stereo-looped.sfz"},
        "credit": "Jeff Learman (jRhodes3d)", "license": "CC-BY-4.0 for the samples, free in your music"},
    "acoustic-guitar": {
        "sound": "real acoustic guitar", "desc": "hollow-body guitar close to the mic, 4 dynamics x 4 takes, fret noise",
        "category": "guitar", "fallback": "acoustic guitar", "mb": 212, "range_test": "E3 B3 E4 G4",
        "repo": _SI + "karoryfer.shinyguitar", "sha": "57243cca85277dbcc120ce17c6178032f93c80f3", "default_path": "../Samples/",
        "cc": {"100": 126},
        "programs": {"sustain": "Programs/acoustic.sfz"}, "credit": _KARO, "license": "CC0-1.0"},
    "electric-guitar": {
        "sound": "real electric guitar", "desc": "clean electric, straight in: add an amp chain", "category": "guitar",
        "fallback": "muted guitar", "mb": 118, "range_test": "E3 B3 E4 G4", "repo": _SI + "karoryfer.emilyguitar",
        "sha": "b4920dc662fd9cad6dcaccdeecffdd91c8725d8c", "programs": {"sustain": "emily_clean.sfz"},
        "keys": (33, 89), "credit": _KARO, "license": "CC0-1.0"},
    "muted-guitar": {
        "sound": "real muted guitar", "desc": "short, choked electric notes: funk, pop, trap and Afrobeats riffs",
        "category": "guitar", "fallback": "muted guitar", "mb": 15, "range_test": "E3 B3 E4 G4",
        "repo": _SI + "karoryfer.black-and-green-guitars", "sha": "b3b3249d37dc977a1a297bd2dc053e6d9b6b805c",
        "programs": {"muted": "Programs/05-green_staccato.sfz"}, "credit": _KARO, "license": "CC0-1.0"},
    "bass-guitar": {
        "sound": "real bass", "desc": "electric bass played with fingers, 4 dynamics x 4 takes", "category": "bass",
        "fallback": "finger bass", "mb": 175, "range_test": "E2 A2 D2 G2", "repo": _SI + "karoryfer.growlybass",
        "sha": "4f483268fc66b5a6d5781d421c0d11b8d08d3fc6", "programs": {"sustain": "growlybass_clean.sfz"},
        "keys": (33, 79), "credit": _KARO, "license": "CC0-1.0"},
    "double-bass": {
        "sound": "real upright bass", "desc": "double bass plucked: jazz, lo-fi, boom bap", "category": "bass",
        "fallback": "finger bass", "mb": 267, "range_test": "E2 A2 D2 G2", "repo": _SI + "dsmolken.double-bass",
        "sha": "c2985eb647109d2a8f30a70071e3e163339d7396", "programs": {"pizzicato": "d_smolken_rubner_bass_pizz.sfz",
                                        "arco": "d_smolken_rubner_bass_arco.sfz"},
        "credit": "D. Smolken", "license": "CC0-1.0"},
    "rock-kit": {
        "sound": "real rock kit", "desc": "big live drum kit: close mics and overheads, 4 takes per hit",
        "category": "drums", "fallback": "acoustic kit", "mb": 146, "repo": _SI + "karoryfer.big-rusty-drums",
        "sha": "f07ce00df34a46b6b08375be56fe116cf15782bc", "programs": {"sticks": "Programs/02-basic.sfz"}, "credit": _KARO, "license": "CC0-1.0",
        "map": {"35": 36, "39": 40, "41": 43, "46": 58, "48": 47, "50": 47, "55": 49, "57": 49, "59": 51}},
    "studio-kit": {
        "sound": "real studio kit", "desc": "tight studio kit with full Latin and hand percussion", "category": "drums",
        "fallback": "acoustic kit", "mb": 422, "repo": _SI + "virtuosity_drums", "sha": "9f04cf9a734527edfbb0a4eee1f674e45bbf71bc",
        "programs": {"sticks": "Programs/01-basic-kit.sfz"}, "credit": f"{_KARO} and Versilian Studios",
        "license": "CC0-1.0", "map": {"39": 40, "50": 48, "52": 55}},
    "saxophone": {
        "sound": "real sax", "desc": "alto sax, soft and loud blended by velocity", "category": "lead",
        "fallback": "brass", "mb": 97, "range_test": "A4 C5 E5 D5", "repo": _SI + "karoryfer.weresax",
        "sha": "a4d756b21d2a573aca0d840cce7e71ba5effd4c6", "programs": {"sustain": "Programs/Sax.sfz"}, "credit": _KARO, "license": "CC0-1.0"},
    "violins": _vsco("real violins", "violin section", "strings", "strings", 95, "C5 E5 G4 A4", sustain="ViolinEnsSusVib",
                     pizzicato="ViolinEnsPizz", staccato="ViolinEnsSpic", tremolo="ViolinEnsTrem"),
    "violas": _vsco("real violas", "viola section", "strings", "strings", 136, "C4 E4 G3 A3", sustain="ViolaEnsSusVib",
                    pizzicato="ViolaEnsPizz", staccato="ViolaEnsSpic", tremolo="ViolaEnsTrem"),
    "cellos": _vsco("real cellos", "cello section", "strings", "strings", 177, "C3 E3 G2 A2", sustain="CelloEnsSusVib",
                    pizzicato="CelloEnsPizz", staccato="CelloEnsSpic", tremolo="CelloEnsTrem"),
    "solo-violin": _vsco("real solo violin", "one violin, expressive", "strings", "strings", 129, "C5 E5 G4 A4",
                         sustain="SViolinVib", pizzicato="SViolinPizz", staccato="SViolinSpic", tremolo="SViolinTrem"),
    "trumpet": _vsco("real trumpet", "trumpet: brass stabs and lines", "lead", "brass", 73, "C5 E5 G4 A4",
                     sustain="TrumpetSusVib", straight="TrumpetSus", staccato="TrumpetStac"),
    "trombone": _vsco("real trombone", "tenor trombone", "lead", "brass", 70, "C3 E3 G3 A3", sustain="TromboneSus",
                      staccato="TromboneStac"),
    "french-horn": _vsco("real french horn", "french horn: warm, cinematic", "lead", "brass", 61, "C4 E4 G3 A3",
                         sustain="FHornSus", staccato="FHornStac"),
    "flute": _vsco("real flute", "concert flute", "lead", "soft lead", 80, "C5 E5 G5 A5", sustain="FluteSusVib",
                   straight="FluteSusNV", staccato="FluteStac"),
    "clarinet": _vsco("real clarinet", "clarinet", "lead", "soft lead", 63, "C4 E4 G4 A4", sustain="ClarinetSus",
                      staccato="ClarinetStac"),
    "harp": _vsco("real harp", "concert harp", "pluck", "harp", 34, "C4 E4 G4 C5", sustain="Harp"),
    "marimba": _vsco("real marimba", "marimba", "keys", "marimba", 11, "C4 E4 G4 C5", sustain="Marimba"),
    "glockenspiel": _vsco("real glockenspiel", "bright bells: trap and pop melodies", "keys", "bell", 6, "C6 E6 G6 C7",
                          sustain="Glockenspiel"),
    "church-organ": _vsco("real church organ", "pipe organ, full", "keys", "organ", 43, "C4 E4 G4 C5", sustain="OrganLoud"),
}
_PER_SUONO = {v["sound"]: k for k, v in CATALOGO.items()}
_RIPIEGHI = {"drums": "acoustic kit", "bass": "finger bass", "strings": "strings", "pad": "warm pad", "lead": "soft lead",
             "guitar": "acoustic guitar", "pluck": "pluck", "keys": "piano"}
# loudness di una parte tipica, come in presets._CALIBRAZIONE
_LUFS = {"drums": -19.0, "bass": -21.0, "lead": -22.0, "keys": -23.0, "guitar": -23.0, "pluck": -23.0, "strings": -24.0,
         "pad": -25.0}
CATEGORIE = tuple(_LUFS)


class LibreriaError(RuntimeError):
    pass


def trova(nome: str) -> str:
    """Un id dal suo id o dal nome del suono ("violins", "real violins")."""
    n = (nome or "").strip().lower()
    if n in CATALOGO:
        return n
    if n in _PER_SUONO:
        return _PER_SUONO[n]
    for k, m in installati().items():
        if n in (k, m.get("sound", "").lower()):
            return k
    raise LibreriaError(f"unknown instrument {nome!r}; available: {', '.join([*CATALOGO, *(set(installati()) - set(CATALOGO))])}")


def ripiego(id_: str) -> str:
    c = CATALOGO.get(id_) or {}
    return c.get("fallback") or _RIPIEGHI.get(c.get("category", ""), "piano")


def installati() -> dict[str, dict]:
    out = {}
    try:
        cartelle = sorted(campioni.cartella().iterdir())
    except OSError:
        return out
    for d in cartelle:
        if not d.name.startswith(".") and (m := campioni.manifesto(d.name)):
            out[d.name] = m
    return out


def elenco() -> list[dict]:
    fatti = installati()
    out = []
    for k, c in CATALOGO.items():
        out.append({"id": k, "sound": c["sound"], "category": c["category"], "desc": c["desc"], "installed": k in fatti,
                    "mb": c["mb"], "articulations": list(c["programs"]), "credit": c["credit"], "license": c["license"]})
    for k, m in fatti.items():
        if k not in CATALOGO:
            out.append({"id": k, "sound": m["sound"], "category": m["category"], "desc": m.get("desc", ""), "installed": True,
                        "mb": m.get("mb", 0), "articulations": list(m["programs"]), "credit": m.get("credit", ""),
                        "license": m.get("license", "yours: check the terms of the pack")})
    return out


def suoni() -> dict[str, dict]:
    """Gli strumenti veri come suoni di ``presets``: quelli del catalogo piu' quelli importati."""
    out = {c["sound"]: {"type": "sampled", "category": c["category"], "desc": c["desc"], "params": {"instrument": k}}
           for k, c in CATALOGO.items()}
    for k, m in installati().items():
        if k not in CATALOGO:
            out[m["sound"]] = {"type": "sampled", "category": m["category"], "desc": m.get("desc", ""),
                               "params": {"instrument": k}}
    return out


# --------------------------------------------------------------------------
# installare dal catalogo
# --------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _tls() -> ssl.SSLContext:
    """Le radici del sistema piu' quelle di certifi: l'archivio di Windows puo' tenere una copia scaduta di
    ISRG Root X2, e da sola fa rifiutare a Python il certificato (valido) di GitHub. La verifica resta attiva."""
    c = ssl.create_default_context()
    c.load_verify_locations(certifi.where())
    return c


def _http(url: str, timeout: float = 60.0) -> bytes:
    """L'unico punto che va in rete (nei test si sostituisce)."""
    req = urllib.request.Request(url, headers={"User-Agent": "medit"})
    with urllib.request.urlopen(req, timeout=timeout, context=_tls()) as r:
        return r.read()


def _albero(repo: str, sha: str) -> dict[str, tuple[str, int, str]]:
    """{percorso minuscolo: (percorso vero, peso, hash git)}: i nomi negli SFZ sbagliano le maiuscole."""
    d = json.loads(_http(f"https://api.github.com/repos/{repo}/git/trees/{sha}?recursive=1"))
    return {x["path"].lower(): (x["path"], int(x.get("size", 0)), x["sha"]) for x in d["tree"] if x["type"] == "blob"}


def _scarica(repo: str, sha: str, albero: dict, rel: str, dove: Path) -> None:
    vero, _, impronta = albero.get(rel.lower(), (rel, 0, ""))
    f = dove / rel
    if f.is_file() and f.stat().st_size:            # ripresa di un'installazione interrotta
        return
    url = f"https://raw.githubusercontent.com/{repo}/{sha}/{urllib.parse.quote(vero)}"
    for prova in range(3):
        try:
            b = _http(url)
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 404 or prova == 2:
                raise LibreriaError(f"{vero}: HTTP {exc.code}") from exc
        except OSError as exc:
            if prova == 2:
                raise LibreriaError(f"download failed: {exc}") from exc
    if impronta and hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() != impronta:
        raise LibreriaError(f"{vero}: the downloaded file is corrupted, try again")
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".part")
    tmp.write_bytes(b)
    os.replace(tmp, f)


def _mappa(c: dict, albero: dict, prog: str, dove: Path) -> campioni.Programma:
    """La mappa letta fino in fondo: un #include puo' puntare a file di qualunque nome (anche .txt) e cartella,
    e il nome puo' nascere da un #define. Quelli che mancano si scaricano quando la lettura li chiede."""
    chiesti: set[str] = set()
    while True:
        try:
            return campioni.Programma(dove, prog, c.get("cc"), c.get("default_path", ""), c.get("keys"))
        except FileNotFoundError as exc:
            rel = Path(exc.filename).relative_to(dove).as_posix()
            if rel in chiesti:
                raise
            chiesti.add(rel)
            _scarica(c["repo"], c["sha"], albero, rel, dove)


def installa(nome: str, stampa=print, articolazioni: list[str] | None = None) -> dict:
    """Scarica uno strumento del catalogo. Prima le mappe, poi solo le registrazioni che servono."""
    id_ = trova(nome)
    c = CATALOGO.get(id_)
    if c is None or campioni.manifesto(id_):
        return {"id": id_, "installed": True, "note": "already installed"}
    prog = {k: v for k, v in c["programs"].items() if not articolazioni or k in articolazioni} or c["programs"]
    dove = campioni.cartella() / f".{id_}"
    dove.mkdir(parents=True, exist_ok=True)
    try:
        stampa(f"{c['sound']}: reading the map")
        albero = _albero(c["repo"], c["sha"])
        cartelle = {p.rsplit("/", 1)[0].lower() if "/" in p else "" for p in prog.values()}
        testi = [v for k, (v, _, _) in albero.items() if k.endswith(".sfz") and any(k.startswith(x) for x in cartelle)]
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(lambda p: _scarica(c["repo"], c["sha"], albero, p, dove), testi))
        servono = {f for p in prog.values() for f in _mappa(c, albero, p, dove).files}
        if not servono:
            raise LibreriaError(f"{id_}: no samples in the map")
        tot = sum(albero.get(f.lower(), ("", 0, ""))[1] for f in servono)
        libero = shutil.disk_usage(dove).free
        if tot * 1.1 > libero:
            raise LibreriaError(f"not enough disk space: {tot / 2**20:.0f} MB needed, {libero / 2**20:.0f} MB free")
        fatti = 0
        with ThreadPoolExecutor(8) as ex:
            for i, f in enumerate(ex.map(lambda p: (_scarica(c["repo"], c["sha"], albero, p, dove), p)[1], sorted(servono))):
                fatti += albero.get(f.lower(), ("", 0, ""))[1]
                if i % 25 == 0 or i == len(servono) - 1:
                    stampa(f"{c['sound']}: {fatti / 2**20:.0f} of {tot / 2**20:.0f} MB")
    except (OSError, ValueError, KeyError) as exc:
        raise LibreriaError(f"cannot install {id_}: {exc}") from exc
    m = {"sound": c["sound"], "category": c["category"], "desc": c["desc"], "programs": prog, "default": next(iter(prog)),
         "mb": round(tot / 2**20), "credit": c["credit"], "license": c["license"],
         "source": f"https://github.com/{c['repo']}", **{k: c[k] for k in ("cc", "default_path", "keys", "map") if k in c}}
    return _pronto(id_, dove, m, c.get("range_test"))


def _pronto(id_: str, dove: Path, m: dict, prova: str | None) -> dict:
    """Manifesto, livello tarato e cartella al suo posto: lo strumento compare solo quando e' completo."""
    (dove / campioni.MANIFESTO).write_text(json.dumps(m, indent=1), encoding="utf-8")
    finale = campioni.cartella() / id_
    if finale.exists():
        shutil.rmtree(finale)
    os.replace(dove, finale)
    campioni.svuota()
    if spost := _ottava(id_, m):
        m["octave_shift"] = spost
        (finale / campioni.MANIFESTO).write_text(json.dumps(m, indent=1), encoding="utf-8")
        campioni.svuota()
    if (testa := _testa(id_, m)) >= 0.004:
        m["lead_in"] = testa
        (finale / campioni.MANIFESTO).write_text(json.dumps(m, indent=1), encoding="utf-8")
        campioni.svuota()
    if livelli := _livelli(id_, m):
        m["levels"] = livelli
        (finale / campioni.MANIFESTO).write_text(json.dumps(m, indent=1), encoding="utf-8")
        campioni.svuota()
    m["gain_db"] = _tara(id_, m, prova)
    (finale / campioni.MANIFESTO).write_text(json.dumps(m, indent=1), encoding="utf-8")
    campioni.svuota()
    p = campioni.programma(id_)
    lo, hi = p[0].estensione if p else (0, 127)
    return {"id": id_, "sound": m["sound"], "installed": True, "mb": m.get("mb", 0), "range": [lo, hi],
            "articulations": list(m["programs"]), "license": m.get("license", "")}


def _nota_suonata(x: np.ndarray, sr: int) -> float | None:
    """L'altezza MIDI (con decimali) di una nota sola, dall'autocorrelazione; None se non e' chiara."""
    x = x - x.mean()
    n = len(x)
    ac = np.fft.irfft(np.abs(np.fft.rfft(x, 2 * n)) ** 2)[:min(n // 2, sr // 18)]
    if ac[0] <= 1e-9:
        return None
    ac = ac / ac[0] / (1 - np.arange(len(ac)) / n)
    k = int(np.argmax(ac < 0))                       # fuori dal lobo centrale
    if k == 0:
        return None
    m = float(ac[k:].max())
    picchi = np.flatnonzero((ac[1:-1] >= ac[:-2]) & (ac[1:-1] >= ac[2:]) & (ac[1:-1] > 0.88 * m)) + 1
    picchi = picchi[picchi >= k]
    return float(12 * np.log2(sr / picchi[0] / 440) + 69) if m > 0.85 and len(picchi) else None


def _ottava(id_: str, m: dict) -> int:
    """Di quanti semitoni spostare la mappa perche' un tasto suoni la sua nota. Basso e chitarra si scrivono
    un'ottava sopra il suono, e molte mappe li seguono: si misura, e si corregge solo se tutte concordano."""
    pr = campioni.programma(id_)
    if m["category"] not in ("bass", "guitar") or pr is None:
        return 0
    sr, (lo, hi) = 44100, pr[0].estensione
    scarti = []
    for k in range(1, 6):
        p = lo + (hi - lo) * k // 8
        x = campioni.suona({"instrument": id_}, [(0, int(sr * 1.1), float(p), 95)], int(sr * 1.2), sr)
        if (s := _nota_suonata(x.mean(0)[int(sr * 0.15):int(sr * 1.05)], sr)) is not None:
            scarti.append(s - p)
    ott = round(float(np.median(scarti)) / 12) * 12 if len(scarti) >= 3 else 0
    return ott if ott and abs(ott) <= 24 and all(abs(s - ott) < 0.6 for s in scarti) else 0


def _testa(id_: str, m: dict) -> float:
    """Secondi prima dell'attacco in TUTTE le registrazioni (silenzio, o il fruscio della mano sulle corde): senza
    saltarli lo strumento suona sempre in ritardo. Si prende il minimo, cosi' nessun attacco viene tagliato.
    Archi e fiati no: il loro attacco lento e' musica, e l'esecutore lo anticipa."""
    if m["category"] not in ("drums", "guitar", "bass", "keys", "pluck"):
        return 0.0
    sr, tempi = 44100, []
    for art in m["programs"]:
        pr = campioni.programma(id_, art)
        lo, hi = pr[0].estensione if pr else (48, 72)
        for i, p in enumerate([36, 38, 42] if m["category"] == "drums" else [lo + (hi - lo) * k // 8 for k in range(1, 7)]):
            x = np.abs(campioni.suona({"instrument": id_, "articulation": art},
                                      [(0, sr // 2, float(p), (60, 105)[i % 2])], sr // 2, sr)).max(0)
            if (picco := float(x.max())) > 1e-4:
                tempi.append(int(np.argmax(x > 0.3 * picco)) / sr)
    return round(max(0.0, min(tempi) - 0.002), 4) if tempi else 0.0


def _livelli(id_: str, m: dict) -> dict[str, float]:
    """Le registrazioni che suonano piu' forte o piu' piano delle vicine, e di quanti dB riportarle in fila: in
    una libreria libera capita che tre note della tastiera saltino fuori di 8 dB. Lo scarto fino a 1 dB e la
    pendenza naturale dello strumento restano; le riprese della stessa nota si spostano insieme."""
    if m["category"] == "drums":
        return {}
    out: dict[str, float] = {}
    for art in m["programs"]:
        tr = campioni.programma(id_, art)
        if tr is None:
            continue
        pr = tr[0]
        strati: dict[float, dict[float, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
        for r in pr.regioni:
            if r.trigger != "attack" or r.keytrack != 100 or r.path in strati[r.lovel][r.center]:
                continue
            c = campioni._campione(pr.radice / r.path)
            if c is None:
                continue
            x, sr, _ = c
            a = int(max(0.0, r.valore("offset", pr.cc, pr.curve)))
            y = x[:, a:a + int(1.5 * sr)]
            if y.shape[-1] < sr // 20:
                continue
            # il tratto piu' forte: vale per una nota tenuta che entra piano come per una pizzicata
            passo = max(1, sr // 20)
            e = np.square(y).mean(0)[:y.shape[-1] // passo * passo].reshape(-1, passo).mean(1)
            k = min(8, len(e))
            forte = float(np.convolve(e, np.ones(k) / k, "valid").max())
            if forte > 1e-12:
                strati[r.lovel][r.center][r.path] = 10 * float(np.log10(forte)) + sum(
                    r.valore(v, pr.cc, pr.curve) for v in ("volume", "group_volume", "master_volume", "global_volume"))
        for centri in strati.values():
            ks = sorted(k for k, v in centri.items() if v)
            if len(ks) < 5:                          # troppo poche per sapere chi e' fuori posto
                continue
            liv = [float(np.mean(list(centri[k].values()))) for k in ks]
            for i, k in enumerate(ks):
                w = min(3, i, len(ks) - 1 - i)       # tanti sotto quanti sopra: la pendenza si annulla
                if w < 2:                            # ai bordi non si sa se e' un difetto o lo strumento
                    continue
                scarto = liv[i] - float(np.median(liv[i - w:i] + liv[i + 1:i + w + 1]))
                if abs(scarto) > 1.0:
                    db = round(float(np.clip(-np.sign(scarto) * (abs(scarto) - 1.0), -10, 10)), 1)
                    if db:
                        out.update({p: db for p in centri[k] if p not in out})
    return out


def _tara(id_: str, m: dict, prova: str | None) -> float:
    """Il guadagno che porta una parte tipica alla loudness di riferimento della sua categoria."""
    from . import analyze, theory
    sr = 44100
    if m["category"] == "drums":
        ev = [(int(i * sr / 4), 4000, p, v) for i in range(16)
              for p, v in (((36, 105),) if i % 4 == 0 else ()) + (((38, 105),) if i % 4 == 2 else ()) + ((42, 80),)]
    else:
        tr = campioni.programma(id_)
        lo, hi = tr[0].estensione if tr else (48, 72)
        note = [theory.parse_pitch(x) for x in prova.split()] if prova else [lo + (hi - lo) * k // 8 for k in (3, 4, 5, 4)]
        ev = [(int(i * sr / 2), int(sr * 0.48), float(note[i % 4]), 95) for i in range(8)]
    x = campioni.suona({"instrument": id_}, ev, int(sr * 4.5), sr)
    lufs = analyze.loudness(x, sr)["lufs"]
    if lufs is None or not np.isfinite(lufs) or lufs < -70:
        return 0.0
    return round(float(np.clip(_LUFS.get(m["category"], -23.0) - lufs, -30, 40)), 1)


def rimuovi(nome: str) -> dict:
    id_ = trova(nome)
    d = campioni.cartella() / id_
    if campioni.manifesto(id_) is None:
        raise LibreriaError(f"{id_} is not installed")
    shutil.rmtree(d)
    campioni.svuota()
    return {"removed": id_}


# --------------------------------------------------------------------------
# importare i propri
# --------------------------------------------------------------------------

_AUDIO = {".wav", ".flac", ".aif", ".aiff", ".ogg", ".mp3"}
_NOTA = re.compile(r"(?:^|[^A-Za-z0-9#])([A-Ga-g])([#sb♯]?)(-?\d)(?=$|[^0-9])")
_RR = re.compile(r"(?:^|[^a-z])(?:rr|take|t)_?(\d+)(?=$|[^0-9])", re.I)
_VEL = re.compile(r"(?:^|[^a-z])(?:vl|vel|v)_?(\d+)(?=$|[^0-9])", re.I)
_DINAMICHE = {"ppp": 1, "pp": 2, "p": 3, "mp": 4, "mf": 5, "f": 6, "ff": 7, "fff": 8, "soft": 3, "med": 5, "medium": 5,
              "hard": 7, "loud": 7}
# parola -> nota General MIDI; prima le piu' specifiche
_COLPI = (("rim", 37), ("sidestick", 37), ("side stick", 37), ("kick", 36), ("bassdrum", 36), ("bass drum", 36), ("bd", 36),
          ("808", 35), ("snare", 38), ("sd", 38), ("clap", 39), ("snap", 39), ("open", 46), ("ohh", 46), ("oh", 46),
          ("pedal", 44), ("closed", 42), ("chh", 42), ("hihat", 42), ("hi-hat", 42), ("hi hat", 42), ("hat", 42), ("hh", 42),
          ("low tom", 45), ("floor", 41), ("high tom", 50), ("tom", 47), ("crash", 49), ("ride", 51), ("splash", 55),
          ("china", 52), ("tamb", 54), ("cowbell", 56), ("shaker", 70), ("maraca", 70), ("conga", 63), ("bongo", 60),
          ("clave", 75), ("triangle", 81), ("cymbal", 49), ("perc", 76))


def _colpo(nome: str) -> int | None:
    n = nome.lower()
    for k, v in _COLPI:
        if re.search(rf"(?<![a-z]){re.escape(k)}(?![a-z])", n) if len(k) <= 3 else k in n:
            return v
    return None


def _mappa_cartella(files: list[Path], radice: Path, batteria: bool | None) -> tuple[str, bool, list[str]]:
    """Il testo SFZ di una cartella di audio, se e' una batteria, e i file senza posto."""
    rel = {f: f.relative_to(radice).as_posix() for f in files}
    note = {f: m for f in files if (m := list(_NOTA.finditer(f.stem)))}
    colpi = {f: c for f in files if (c := _colpo(f.stem)) is not None or (c := _colpo(f.parent.name)) is not None}
    if batteria is None:
        batteria = len(colpi) > len(note)
    righe = ["// written by medit"]
    if batteria:
        gruppi: dict[int, list[Path]] = defaultdict(list)
        for f in sorted(colpi):
            gruppi[colpi[f]].append(f)
        for k, fs in sorted(gruppi.items()):
            # "Kick 01, Kick 02" sono suoni diversi, non riprese: si suona il primo; rr/take invece si alternano
            serie = [f for f in fs if _RR.search(f.stem) and _RR.sub("", f.stem) == _RR.sub("", fs[0].stem)] or fs[:1]
            for i, f in enumerate(serie):
                strozza = " group=1 off_by=1" if k in (42, 44, 46) else ""
                righe.append(f"<region> key={k} seq_length={len(serie)} seq_position={i + 1} loop_mode=one_shot "
                             f"amp_veltrack=80{strozza} sample={rel[f]}")
        return "\n".join(righe), True, [rel[f] for f in files if f not in colpi]
    if not note:                         # nessun nome di nota: un suono solo su tutta la tastiera
        f = min(files, key=lambda x: x.name.lower())
        return f"<region> lokey=0 hikey=127 pitch_keycenter=60 ampeg_release=0.2 sample={rel[f]}", False, \
            [rel[x] for x in files if x != f]
    per_nota: dict[int, dict[int, list[Path]]] = defaultdict(lambda: defaultdict(list))
    for f, ms in note.items():
        m = ms[-1]                        # "D Smolken_A2": l'ultima e' la nota
        k = sfz.nota(m[1] + {"s": "#", "♯": "#"}.get(m[2], m[2]) + m[3])
        din = next((_DINAMICHE[w] for w in re.split(r"[^a-z]+", f.stem.lower()) if w in _DINAMICHE), None)
        v = int(x[1]) if (x := _VEL.search(f.stem)) else (din or 0)
        per_nota[k][v].append(f)
    tasti = sorted(per_nota)
    for i, k in enumerate(tasti):
        lo = 0 if i == 0 else (tasti[i - 1] + k) // 2 + 1
        hi = 127 if i == len(tasti) - 1 else (k + tasti[i + 1]) // 2
        strati = sorted(per_nota[k])
        for j, v in enumerate(strati):
            a, b = round(j * 127 / len(strati)) + 1, round((j + 1) * 127 / len(strati))
            fs = sorted(per_nota[k][v])
            for q, f in enumerate(fs):
                righe.append(f"<region> lokey={lo} hikey={hi} pitch_keycenter={k} lovel={a if j else 0} hivel={b} "
                             f"seq_length={len(fs)} seq_position={q + 1} ampeg_release=0.3 sample={rel[f]}")
    return "\n".join(righe), False, [rel[f] for f in files if f not in note]


def importa(percorso: str, nome: str | None = None, categoria: str | None = None, desc: str = "") -> dict:
    """Uno strumento dal disco: un file ``.sfz`` o una cartella di registrazioni. I file si copiano."""
    p = Path(percorso).expanduser()
    if not p.exists():
        raise LibreriaError(f"{percorso} does not exist")
    if categoria and categoria not in CATEGORIE:
        raise LibreriaError(f"category must be one of {', '.join(CATEGORIE)}")
    nome = (nome or p.stem).strip()
    id_ = re.sub(r"[^a-z0-9]+", "-", nome.lower()).strip("-")
    if not id_:
        raise LibreriaError("give the instrument a name with letters or digits")
    if id_ in CATALOGO or nome.lower() in _PER_SUONO:
        raise LibreriaError(f"{nome!r} is the name of a library instrument: choose another one")
    dove = campioni.cartella() / f".{id_}"
    shutil.rmtree(dove, ignore_errors=True)
    dove.mkdir(parents=True)
    senza: list[str] = []
    try:
        if p.is_file():
            if p.suffix.lower() != ".sfz":
                raise LibreriaError("import an .sfz file or a folder of audio files")
            # la radice e' la cartella sopra: molti SFZ puntano a ../Samples
            radice = p.parent.parent if ".." in p.read_text(encoding="utf-8", errors="replace") else p.parent
            prog = p.relative_to(radice).as_posix()
            pr = campioni.Programma(radice, prog)
            for f in (*pr.texts, *pr.files):
                if (radice / f).is_file():
                    (dove / f).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(radice / f, dove / f)
                elif f in pr.files:
                    senza.append(f)
            if len(senza) == len(pr.files):
                raise LibreriaError(f"no sample of {p.name} was found next to it")
            categoria = categoria or "keys"
        else:
            files = sorted(f for f in p.rglob("*") if f.suffix.lower() in _AUDIO)
            if not files:
                raise LibreriaError(f"no audio files in {percorso}")
            if len(files) > 5000:
                raise LibreriaError(f"{len(files)} files: import one instrument at a time")
            testo, batteria, senza = _mappa_cartella(files, p, None if categoria is None else categoria == "drums")
            categoria = categoria or ("drums" if batteria else "keys")
            prog = "instrument.sfz"
            (dove / prog).write_text(testo, encoding="utf-8")
            usati = campioni.Programma(dove, prog).files
            if not usati:
                raise LibreriaError("no file name says which drum or note it is: rename them (kick, snare, C3...)")
            for f in usati:
                (dove / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(p / f, dove / f)
        peso = sum(f.stat().st_size for f in dove.rglob("*") if f.is_file())
        m = {"sound": nome, "category": categoria, "desc": desc or f"imported from {p.name}", "programs": {"sustain": prog},
             "default": "sustain", "mb": round(peso / 2**20, 1), "source": str(p)}
        r = _pronto(id_, dove, m, None)
    except (OSError, sfz.SfzError) as exc:
        shutil.rmtree(dove, ignore_errors=True)
        raise LibreriaError(f"cannot import {p.name}: {exc}") from exc
    except LibreriaError:
        shutil.rmtree(dove, ignore_errors=True)
        raise
    if senza:
        r["not_used"] = senza[:12] + ([f"... {len(senza) - 12} more"] if len(senza) > 12 else [])
    return r
