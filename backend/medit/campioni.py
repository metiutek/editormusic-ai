"""Strumenti veri: registrazioni di strumenti suonate come fa un campionatore professionale.

Quello che distingue uno strumento campionato da un file intonato (Kontakt, BFD, sfizz):

- **strati di intensita'**: piano e forte sono registrazioni diverse, non solo volume;
- **round robin**: la stessa nota ripetuta usa registrazioni diverse (niente "mitragliatrice");
- **rilascio**: alzare il dito fa un suono suo (smorzatori, corde);
- **articolazioni**: arco, pizzicato, staccato, palm mute... una per traccia o nota per nota
  (``Note.expr`` = nome dell'articolazione);
- **dinamica dentro la nota** (``Note.dyn``): crescendo e diminuendo che passano dalla registrazione piano a
  quella forte, non solo dal volume;
- **seconda ripresa** (``take``): la stessa parte suonata due volte non usa mai due volte lo stesso suono;
- **legato e glide**: una nota che si sovrappone alla prima ci arriva scivolando, senza ribattere;
- **gruppi che si strozzano**: l'hi-hat chiuso ferma quello aperto.

Gli strumenti stanno in ``~/.medit/instruments/<id>/`` (un ``medit.json`` piu' i file originali, vedi
``libreria.py``). Il render e' una funzione pura: random e round robin dipendono solo dalle note.
Se lo strumento non c'e' (canzone aperta su un altro computer) suona il suono di ripiego.
"""

from __future__ import annotations

import json
import os
import re
import struct
import threading
from collections import defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import lfilter

from . import sfz, synth

DEFAULTS = synth.SAMPLED_DEFAULTS
MANIFESTO = "medit.json"
CAMPIONI_MAX_S = 24.0      # un piatto suona a lungo, ma non per sempre
CODA_S = synth._CODA_MAX_S - 0.5
_CAMPIONI_MAX = 400_000_000


def cartella() -> Path:
    return Path(os.environ.get("MEDIT_HOME") or (Path.home() / ".medit")) / "instruments"


def manifesto(id_: str) -> dict | None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", id_ or ""):
        return None
    try:
        d = json.loads((cartella() / id_ / MANIFESTO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("programs") else None


def firma(id_: str) -> list:
    """Per le chiavi delle cache: installare o cambiare lo strumento rifa' la traccia."""
    try:
        return [id_, (cartella() / id_ / MANIFESTO).stat().st_mtime_ns]
    except (OSError, ValueError):
        return [id_, 0]


# --------------------------------------------------------------------------
# regioni
# --------------------------------------------------------------------------

_CC = re.compile(r"^(.+?)_?(?:on)?cc(\d+)$")
_CURVACC = re.compile(r"^(.+)_curvecc(\d+)$")
# opcode che un controller puo' muovere e il valore da cui partono
_NUMERI = {
    "amplitude": 100.0, "volume": 0.0, "group_volume": 0.0, "master_volume": 0.0, "global_volume": 0.0,
    "pan": 0.0, "width": 100.0, "tune": 0.0, "offset": 0.0, "delay": 0.0,
    "ampeg_delay": 0.0, "ampeg_attack": 0.0, "ampeg_hold": 0.0, "ampeg_decay": 0.0, "ampeg_sustain": 100.0,
    "ampeg_release": 0.001, "cutoff": 0.0, "resonance": 0.0, "amp_veltrack": 100.0, "fil_veltrack": 0.0,
    "eq1_gain": 0.0, "eq2_gain": 0.0, "eq3_gain": 0.0,
}
_ALIAS = {"pitch": "tune", "gain": "volume"}


def _f(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _curva(i: int, x: float, curve: dict[int, dict[int, float]]) -> float:
    if i in curve:
        p = {0: 0.0, 127: 1.0, **curve[i]}
        k = sorted(p)
        return float(np.interp(x * 127, k, [p[j] for j in k]))
    return {0: x, 1: 2 * x - 1, 2: 1 - x, 3: 1 - 2 * x, 4: x * x, 5: x ** 0.5, 6: max(0.0, 1 - x) ** 0.5}.get(i, x)


class Regione:
    __slots__ = ("path", "lokey", "hikey", "lovel", "hivel", "lorand", "hirand", "seq_len", "seq_pos", "center",
                 "keytrack", "pitch_veltrack", "transpose", "trigger", "sw_last", "sw_label", "group", "off_by",
                 "off_mode", "off_time", "loop_mode", "loop_start", "loop_end", "end", "rt_decay", "velcurve", "fil_type",
                 "fil_keytrack", "fil_keycenter", "note_poly", "num", "mod", "cc_range", "xf", "eq", "i")

    def __init__(self, r: dict, i: int):
        g = r.get
        self.i, self.path = i, r["_path"]
        self.lokey, self.hikey = sfz.nota(g("lokey", 0), 0), sfz.nota(g("hikey", 127), 127)
        self.lovel, self.hivel = _f(g("lovel"), 0), _f(g("hivel"), 127)
        self.lorand, self.hirand = _f(g("lorand"), 0), _f(g("hirand"), 1)
        self.seq_len, self.seq_pos = max(1, int(_f(g("seq_length"), 1))), int(_f(g("seq_position"), 1))
        self.center = sfz.nota(g("pitch_keycenter", 60), 60)
        self.keytrack = _f(g("pitch_keytrack"), 100)
        self.pitch_veltrack = _f(g("pitch_veltrack"), 0)
        self.transpose = _f(g("transpose"), 0)
        self.trigger = g("trigger", "attack")
        self.sw_last = sfz.nota(g("sw_last"), -1) if g("sw_last") is not None else None
        self.sw_label = (g("sw_label") or "").strip()
        self.group, self.off_by = g("group", g("polyphony_group")), g("off_by", g("offby"))
        self.off_mode, self.off_time = g("off_mode", "fast"), _f(g("off_time"), 0.006)
        self.loop_mode = g("loop_mode", g("loopmode"))
        self.loop_start = int(_f(g("loop_start", g("loopstart")), -1))
        self.loop_end = int(_f(g("loop_end", g("loopend")), -1))
        self.end = int(_f(g("end"), 0))
        self.rt_decay = _f(g("rt_decay"), 0)
        self.velcurve = sorted((int(k[13:]), _f(v)) for k, v in r.items() if re.match(r"^amp_velcurve_\d+$", k))
        self.fil_type = g("fil_type", "lpf_2p")
        self.fil_keytrack, self.fil_keycenter = _f(g("fil_keytrack")), sfz.nota(g("fil_keycenter", 60), 60)
        self.note_poly = int(_f(g("note_polyphony"), 0))
        self.num = {k: _f(g(k), d) for k, d in _NUMERI.items()}
        # un filtro spento con un controller sopra (cutoff_onccN) resta spento
        self.mod: dict[str, list[tuple[int, float, int]]] = defaultdict(list)
        curve = {}
        for k, v in r.items():
            if (m := _CURVACC.match(k)):
                curve[_ALIAS.get(m[1], m[1]), int(m[2])] = int(_f(v))
        self.cc_range: list[tuple[int, float, float]] = []
        gamme: dict[int, list[float]] = {}
        for k, v in r.items():
            if (m := re.match(r"^(lo|hi)cc(\d+)$", k)):
                gamme.setdefault(int(m[2]), [0.0, 127.0])[m[1] == "hi"] = _f(v)
            elif (m := _CC.match(k)) and "_curve" not in k:
                nome = _ALIAS.get(m[1], m[1])
                if nome in _NUMERI and _f(v):
                    self.mod[nome].append((int(m[2]), _f(v), curve.get((nome, int(m[2])), 0)))
        self.cc_range = [(c, a, b) for c, (a, b) in gamme.items()]
        # dissolvenze fra strati: (sorgente, da, a, entra?)
        self.xf = []
        for tipo, lo, hi, entra in (("vel", "xfin_lovel", "xfin_hivel", True), ("vel", "xfout_lovel", "xfout_hivel", False),
                                    ("key", "xfin_lokey", "xfin_hikey", True), ("key", "xfout_lokey", "xfout_hikey", False)):
            if g(lo) is not None or g(hi) is not None:
                leggi = _f if tipo == "vel" else sfz.nota
                self.xf.append((tipo, leggi(g(lo, 0 if entra else 127)), leggi(g(hi, 0 if entra else 127)), entra))
        for k in r:
            if (m := re.match(r"^xf(in|out)_locc(\d+)$", k)) or (m := re.match(r"^xf(in|out)_hicc(\d+)$", k)):
                c, entra = int(m[2]), m[1] == "in"
                x = (c, _f(g(f"xf{m[1]}_locc{c}"), 0 if entra else 127), _f(g(f"xf{m[1]}_hicc{c}"), 0 if entra else 127), entra)
                if x not in self.xf:
                    self.xf.append(x)
        self.eq = [(j, _f(g(f"eq{j}_freq"), (0, 50, 500, 5000)[j]), max(0.05, _f(g(f"eq{j}_bw"), 1.0)))
                   for j in (1, 2, 3) if g(f"eq{j}_gain") is not None or f"eq{j}_gain" in self.mod]

    def valore(self, k: str, cc: dict[int, float], curve: dict) -> float:
        v = self.num[k]
        for c, quanto, cu in self.mod.get(k, ()):
            x = _curva(cu, cc.get(c, 0.0) / 127.0, curve)
            v = v * quanto / 100.0 * x if k == "amplitude" else v + quanto * x
        return v


# controller all'accensione, come in ARIA/sfizz
_CC_BASE = {7: 100.0, 10: 64.0, 11: 127.0}


def cc_iniziali(controllo: dict, extra: dict | None = None) -> dict[int, float]:
    cc = dict(_CC_BASE)
    for k, v in controllo.items():
        if (m := re.match(r"^set_(hd)?cc(\d+)$", k)):
            cc[int(m[2])] = _f(v) * (127.0 if m[1] else 1.0)
    cc.update({int(k): float(v) for k, v in (extra or {}).items()})
    return cc


def sceglibile(r: Regione, cc: dict[int, float]) -> bool:
    """Falso per le regioni che con questi controller non suoneranno mai: si possono non scaricare."""
    if r.path.startswith("*") or r.trigger not in ("attack", "release", "release_key", "first", "legato"):
        return False
    if any(not (a <= cc.get(c, 0.0) < b + 1) for c, a, b in r.cc_range if c < 128):
        return False
    for tipo, lo, hi, entra in r.xf:
        if isinstance(tipo, int) and tipo < 128 and _dissolvi(cc.get(tipo, 0.0), lo, hi, entra) <= 0:
            return False
    return all(cc.get(c, 0.0) > 0 or cu in (1, 2, 3, 6) for c, _, cu in r.mod.get("amplitude", ()) if c < 128)


def _dissolvi(x: float, lo: float, hi: float, entra: bool) -> float:
    if hi <= lo:
        u = float(x >= hi) if entra else float(x > hi)
    else:
        u = min(1.0, max(0.0, (x - lo) / (hi - lo)))
    return (u if entra else 1.0 - u) ** 0.5       # a potenza costante


class Programma:
    """Un file .sfz pronto da suonare."""

    def __init__(self, radice: Path, file: str, cc: dict | None = None, default_path: str = "",
                 tasti: tuple[int, int] | None = None, ottava: int = 0):
        d = sfz.leggi_file(file, radice, default_path)
        self.radice, self.file, self.curve = radice, file, d["curves"]
        self.cc = cc_iniziali(d["control"], cc)
        tutte = [Regione(r, i) for i, r in enumerate(d["regions"])]
        self.regioni = [r for r in tutte if sceglibile(r, self.cc) and (not tasti or
                                                                         (r.hikey >= tasti[0] and r.lokey <= tasti[1]))]
        # strumenti mappati come si scrivono (il basso un'ottava sopra il suono): i tasti tornano al suono vero
        for r in self.regioni if ottava else ():
            r.lokey, r.hikey, r.center = r.lokey + ottava, r.hikey + ottava, r.center + ottava
            r.fil_keycenter += ottava
        self.texts = d["texts"]
        self.files = sorted({r.path for r in self.regioni})
        self.tecniche = {r.sw_label.lower(): r.sw_last for r in self.regioni if r.sw_label and r.sw_last is not None}
        sw = [sfz.nota(r.get("sw_default"), -1) for r in d["regions"] if r.get("sw_default")]
        ult = [r.sw_last for r in self.regioni if r.sw_last is not None]
        self.sw = sw[0] if sw else (min(ult) if ult else None)
        self.per_tasto: dict[int, list[Regione]] = defaultdict(list)
        for r in self.regioni:
            for k in range(max(0, r.lokey), min(127, r.hikey) + 1):
                self.per_tasto[k].append(r)

    @property
    def estensione(self) -> tuple[int, int]:
        k = [k for k, v in self.per_tasto.items() if any(r.trigger == "attack" for r in v)]
        return (min(k), max(k)) if k else (0, 127)


_PROGRAMMI: dict[tuple, Programma] = {}
_LOCK = threading.Lock()


def programma(id_: str, articolazione: str = "") -> tuple[Programma, dict] | None:
    """Il programma dell'articolazione chiesta (o quella di base se non esiste) e il manifesto."""
    m = manifesto(id_)
    if m is None:
        return None
    nome = trova_articolazione(m, articolazione) or m.get("default") or next(iter(m["programs"]))
    chiave = (str(cartella()), *firma(id_), nome)
    with _LOCK:
        p = _PROGRAMMI.get(chiave)
    if p is None:
        try:
            p = Programma(cartella() / id_, m["programs"][nome], m.get("cc"), m.get("default_path", ""), m.get("keys"),
                          m.get("octave_shift", 0))
        except (OSError, sfz.SfzError):
            return None
        with _LOCK:
            while len(_PROGRAMMI) > 24:
                _PROGRAMMI.pop(next(iter(_PROGRAMMI)))
            _PROGRAMMI[chiave] = p
    return p, m


_SINONIMI = {
    "sustain": ("sus", "long", "arco", "normal", "legato", "open"), "staccato": ("stac", "short", "spiccato", "spic"),
    "pizzicato": ("pizz", "pluck"), "tremolo": ("trem",), "muted": ("mute", "palm", "palm mute", "pm", "staccato"),
}


def trova_articolazione(m: dict, nome: str) -> str | None:
    n = (nome or "").strip().lower()
    if not n:
        return None
    ci = {k.lower(): k for k in m["programs"]}
    if n in ci:
        return ci[n]
    for k, alt in _SINONIMI.items():
        if n == k or n in alt:
            for x in (k, *alt):
                if x in ci:
                    return ci[x]
    return None


# --------------------------------------------------------------------------
# campioni
# --------------------------------------------------------------------------

_AUDIO: dict[str, tuple[np.ndarray, int, tuple[int, int] | None]] = {}
_AUDIO_BYTES = 0


def _punti_loop(path: Path) -> tuple[int, int] | None:
    """I punti di loop scritti nel file: blocco ``smpl`` del WAV, o lo stesso dentro un FLAC."""
    def smpl(b: bytes) -> tuple[int, int] | None:
        if len(b) >= 60 and struct.unpack_from("<I", b, 28)[0] > 0:
            a, z = struct.unpack_from("<II", b, 44)
            return (a, z) if z > a else None
        return None
    try:
        with open(path, "rb") as f:
            t = f.read(12)
            if t[:4] == b"RIFF":
                while len(h := f.read(8)) == 8:
                    n = struct.unpack("<I", h[4:])[0]
                    if h[:4] == b"smpl":
                        return smpl(f.read(n))
                    f.seek(n + (n & 1), 1)
            elif t[:4] == b"fLaC":
                f.seek(4)
                while len(h := f.read(4)) == 4:
                    n = int.from_bytes(h[1:], "big")
                    if h[0] & 0x7F == 2:            # APPLICATION "riff": un pezzo del WAV di partenza
                        b = f.read(n)
                        if b[:4] == b"riff" and b[4:8] == b"smpl":
                            return smpl(b[12:])
                    else:
                        f.seek(n, 1)
                    if h[0] & 0x80:
                        break
    except (OSError, struct.error):
        pass
    return None


def _campione(path: Path) -> tuple[np.ndarray, int, tuple[int, int] | None] | None:
    global _AUDIO_BYTES
    k = str(path)
    with _LOCK:
        v = _AUDIO.pop(k, None)
        if v is not None:
            _AUDIO[k] = v
            return v
    try:
        with sf.SoundFile(k) as f:
            sr = f.samplerate
            x = f.read(int(CAMPIONI_MAX_S * sr), dtype="float32", always_2d=True).T
    except (OSError, RuntimeError):
        return None
    if x.shape[0] > 2:
        x = x[:2]
    v = (np.ascontiguousarray(x), sr, _punti_loop(path))
    with _LOCK:
        if k not in _AUDIO:
            _AUDIO_BYTES += x.nbytes
            while _AUDIO and _AUDIO_BYTES > _CAMPIONI_MAX:
                _AUDIO_BYTES -= _AUDIO.pop(next(iter(_AUDIO)))[0].nbytes
        _AUDIO[k] = v
    return v


def svuota() -> None:
    global _AUDIO_BYTES
    with _LOCK:
        _AUDIO.clear()
        _PROGRAMMI.clear()
        _AUDIO_BYTES = 0


_FASI = 1024
_TABELLE: dict[tuple[int, int], np.ndarray] = {}


def _tabella(taglio: float) -> np.ndarray:
    """Sinc con finestra di Kaiser, ``_FASI`` posizioni fra un campione e l'altro. ``taglio`` < 1 quando
    si sale di altezza: senza, gli acuti si ripiegherebbero (aliasing)."""
    q = max(1, min(20, int(np.ceil(taglio * 20))))
    mezzi = int(np.ceil(8 * 20 / q))
    t = _TABELLE.get((q, mezzi))
    if t is None:
        c = q / 20 * (0.96 if q == 20 else 0.92)
        x = np.arange(-mezzi + 1, mezzi + 1)[None, :] - np.arange(_FASI + 1)[:, None] / _FASI
        t = c * np.sinc(c * x) * np.i0(7.0 * np.sqrt(np.clip(1 - (x / mezzi) ** 2, 0, 1))) / np.i0(7.0)
        t = (t / t.sum(1, keepdims=True)).astype(np.float32)
        _TABELLE[q, mezzi] = t
    return t


def ricampiona(x: np.ndarray, pos: np.ndarray, rapporto: float, loop: tuple[int, int] | None = None) -> np.ndarray:
    """``x`` (C, N) letto alle posizioni frazionarie ``pos``. Con ``loop`` le posizioni oltre la fine
    del giro rientrano, anche per i campioni vicini: nessuno scalino."""
    N = x.shape[-1]
    if loop is None and rapporto == 1.0 and len(pos) and pos[0] == int(pos[0]) and pos[-1] - pos[0] == len(pos) - 1:
        a = int(pos[0])
        y = x[:, a:a + len(pos)]
        return np.pad(y, ((0, 0), (0, len(pos) - y.shape[-1]))) if y.shape[-1] < len(pos) else y.copy()
    tab = _tabella(min(1.0, 1.0 / max(rapporto, 1e-6)))
    larg = tab.shape[1]
    # i vicini di ogni posizione sono una finestra contigua di ``est``: silenzio prima e dopo il file, oppure
    # il file fino alla fine del giro seguito dal giro stesso (piu' una finestra)
    if loop is None:
        est = np.pad(x, ((0, 0), (larg, larg)))
    else:
        ls, le = loop
        giro = le - ls + 1
        est = np.concatenate([np.zeros((x.shape[0], larg), x.dtype), x[:, :le + 1],
                              x[:, ls + np.arange(giro + larg) % giro]], axis=1)
    finestre = [np.lib.stride_tricks.sliding_window_view(c, larg) for c in est]
    out = np.empty((x.shape[0], len(pos)), dtype=np.float32)
    B = 4096                                         # il blocco sta nella cache del processore
    for a in range(0, len(pos), B):
        p = pos[a:a + B]
        i = np.floor(p).astype(np.int64)
        w = tab[np.rint((p - i) * _FASI).astype(np.int64)]
        s = i - larg // 2 + 1
        s = np.clip(s, -larg, N) if loop is None else np.where(s > le, le + 1 + (s - le - 1) % giro, s)
        for c, f in enumerate(finestre):
            out[c, a:a + B] = np.einsum("ij,ij->i", f[s + larg], w)
    return out


# --------------------------------------------------------------------------
# una voce: una regione che suona
# --------------------------------------------------------------------------


def _guadagno_vel(r: Regione, vel: float, track: float) -> float:
    if r.velcurve:
        k = [0, *[a for a, _ in r.velcurve if a > 0]]
        v = [next((b for a, b in r.velcurve if a == 0), 0.0), *[b for a, b in r.velcurve if a > 0]]
        if k[-1] < 127:
            k.append(127)
            v.append(1.0 if v[-1] < 1.0 else v[-1])
        c = float(np.interp(vel, k, v))
    else:
        c = (vel / 127.0) ** 2
    t = track / 100.0
    return max(0.0, 1 - t + t * c) if t >= 0 else max(0.0, 1 + t * c)


def _voce(pr: Programma, r: Regione, p: dict, pitch: float, vel: float, n_on: int, sr: int, cc: dict,
          da: float | None, legato: bool, taglia: int | None, sfuma: float) -> np.ndarray | None:
    c = _campione(pr.radice / r.path)
    if c is None:
        return None
    x, sr0, punti = c
    val = lambda k: r.valore(k, cc, pr.curve)       # noqa: E731
    cent = val("tune") + r.pitch_veltrack * vel / 127.0
    semi = (pitch - r.center) * r.keytrack / 100.0 + r.transpose + cent / 100.0 + p["tune"]
    if abs(semi) < 0.004:
        semi = 0.0
    base = sr0 / sr
    rapporto = base * 2 ** (semi / 12.0)
    inizio = max(0.0, val("offset"))
    attacco = max(val("ampeg_attack"), p["attack"], 0.0)
    if r.trigger == "attack" and p.get("_testa"):    # cio' che precede l'attacco, misurato all'installazione
        inizio += p["_testa"] * sr0
        attacco = max(attacco, 0.0015)
    if legato:                                       # si entra dopo l'attacco, come una legatura
        inizio += min(0.07 * sr0, x.shape[-1] * 0.1)
        attacco = max(attacco, 0.03)
    fine = min(x.shape[-1], r.end + 1) if r.end > 0 else x.shape[-1]
    if r.end < 0 or inizio >= fine:
        return None
    # giro: quello dell'SFZ, o quello scritto nel file
    modo = r.loop_mode or ("loop_continuous" if punti else "no_loop")
    loop = None
    if modo in ("loop_continuous", "loop_sustain"):
        a, z = (r.loop_start, r.loop_end) if r.loop_end > 0 else (punti or (0, fine - 1))
        z = min(z, fine - 1)
        if z - a > 16:
            loop = (max(0, a), z)
    uno = modo == "one_shot" or r.trigger.startswith("release")
    rel = max(0.004, val("ampeg_release") * p["release"])
    n_file = int((fine - inizio) / rapporto)
    n = n_on + int(rel * 3 * sr) if not uno else n_file     # tre rilasci = -120 dB: oltre non si sente
    if loop is None:
        n = min(n, n_file)
    n = min(n, int((CAMPIONI_MAX_S if loop is None else 120.0) * sr))
    # il render cerca le note solo fino a _CODA_MAX_S dopo la fine: oltre, un pezzo e l'intero differirebbero
    limite = (0 if r.trigger.startswith("release") else n_on) + int(CODA_S * sr)
    mozzata, n = n > limite, min(n, limite)
    if taglia is not None:                           # strozzata da un'altra nota o lasciata per la successiva
        sfuma = sfuma or (rel if r.off_mode == "normal" else max(0.004, r.off_time))
        n = min(n, taglia + int(sfuma * 1.5 * sr) + 1)
    if n < 1:
        return None
    if da is not None and p["glide"] > 0:
        u = np.arange(n) / (p["glide"] * sr)
        scarto = (da - pitch) * np.where(u < 1, 0.5 + 0.5 * np.cos(np.pi * np.minimum(u, 1)), 0.0)
        passo = rapporto * 2 ** (scarto / 12.0)
        pos = inizio + np.concatenate([[0.0], np.cumsum(passo[:-1])])
    else:
        pos = inizio + np.arange(n) * rapporto
    y = ricampiona(x, pos, rapporto, loop).astype(np.float64)
    # inviluppo: attacco lineare, tenuta, decadimento e rilascio esponenziali (come sfizz)
    env = np.ones(n)
    na = int(attacco * sr)
    if na > 1:
        env[:min(na, n)] = np.linspace(0, 1, na)[:min(na, n)]
    sus, dec = min(1.0, max(0.0, val("ampeg_sustain") / 100.0)), val("ampeg_decay")
    if sus < 1.0:
        k = na + int(max(0.0, val("ampeg_hold")) * sr)
        if k < n:
            t = np.arange(n - k) / sr
            env[k:] *= sus + (1 - sus) * np.exp(-t * 4.6 / max(dec, 0.004))
    if p["damp"] > 0:
        env *= np.exp(-np.arange(n) / sr / (0.9 * (1 - min(p["damp"], 0.98)) ** 2 + 0.03))
    if not uno and n > n_on:
        env[n_on:] *= np.exp(-np.arange(n - n_on) / sr * 4.6 / rel)
    if taglia is not None and taglia < n:
        env[taglia:] *= np.exp(-np.arange(n - taglia) / sr * 4.6 / sfuma)
    coda = min(n, int(0.003 * sr))
    if coda > 1 and (loop is not None or n < n_file or p["damp"] > 0):
        env[-coda:] *= np.linspace(1, 0, coda)
    if mozzata and n == limite:
        k = min(n, int(1.5 * sr))
        env[-k:] *= np.linspace(1, 0, k)
    y *= env
    # filtri
    f = r.num["cutoff"]
    if f > 0:
        f = val("cutoff") * 2 ** ((r.fil_keytrack * (pitch - r.fil_keycenter) + val("fil_veltrack") * vel / 127.0) / 1200.0)
        if f < sr * 0.45 and r.fil_type.startswith(("lpf", "hpf", "bpf")):
            tipo = {"l": "lowpass", "h": "highpass", "b": "bandpass"}[r.fil_type[0]]
            b, a = synth.biquad(tipo, f, 0.707 * 10 ** (val("resonance") / 20.0), sr)
            y = lfilter(b, a, y, axis=-1)
    for j, fr, bw in r.eq:
        if abs(g := val(f"eq{j}_gain")) > 0.05 and fr < sr * 0.45:
            b, a = synth.biquad("peak", fr, 1.41 / bw, sr, g)
            y = lfilter(b, a, y, axis=-1)
    if p["tone"]:
        b, a = synth.biquad("highshelf", 2500.0, 0.6, sr, 9.0 * max(-1.0, min(1.0, p["tone"])))
        y = lfilter(b, a, y, axis=-1)
    g = max(0.0, val("amplitude")) / 100.0 * _guadagno_vel(r, vel, val("amp_veltrack"))
    g *= 10 ** ((val("volume") + r.num["group_volume"] + r.num["master_volume"] + r.num["global_volume"]) / 20.0)
    for tipo, lo, hi, entra in r.xf:
        g *= _dissolvi({"vel": vel, "key": pitch}.get(tipo, cc.get(tipo, 0.0)), lo, hi, entra)
    if g <= 0:
        return None
    g *= 10 ** (p.get("_livelli", {}).get(r.path, 0.0) / 20.0)      # registrazioni irregolari, livellate all'installazione
    pan = max(-1.0, min(1.0, val("pan") / 100.0))
    if y.shape[0] == 1:
        y = np.repeat(y, 2, axis=0)
    larg = max(-1.0, min(1.0, val("width") / 100.0)) * p["width"]
    if larg != 1.0:
        m, s = (y[0] + y[1]) / 2, (y[0] - y[1]) / 2 * larg
        y = np.stack([m + s, m - s])
    if pan:
        y *= np.array([[np.cos((pan + 1) * np.pi / 4)], [np.sin((pan + 1) * np.pi / 4)]]) * 2 ** 0.5
    return (y * g).astype(np.float32)


# --------------------------------------------------------------------------
# le note di una clip
# --------------------------------------------------------------------------


def _dinamica(y: np.ndarray, piano: np.ndarray | None, dyn: tuple, n_on: int, sr: int) -> np.ndarray:
    """La curva ``dyn`` (dB) lungo la nota. Piano non e' forte abbassato: scendendo entra la registrazione
    suonata piano (``piano``) o, se lo strumento non l'ha, lo stesso suono con meno acuti."""
    n = y.shape[-1]
    if not n:
        return y
    db = np.interp(np.arange(n), np.linspace(0, max(1, n_on), len(dyn)), dyn) if len(dyn) > 1 else np.full(n, float(dyn[0]))
    w = np.clip(-db / 14.0, 0.0, 1.0)
    if w.max() > 0:
        forte = float(np.sqrt(np.mean(np.square(y[:, :n_on])))) if n_on else 0.0
        sotto = float(np.sqrt(np.mean(np.square(piano[:, :n_on])))) if piano is not None and piano.shape[-1] else 0.0
        if forte > 1e-7 and sotto > 1e-7:            # due registrazioni diverse: somma a potenza costante
            z = np.zeros_like(y)
            m = min(n, piano.shape[-1])
            z[:, :m] = piano[:, :m] * (forte / sotto)
            y = y * np.cos(w * np.pi / 2) + z * np.sin(w * np.pi / 2)
        else:
            b, a = synth.biquad("highshelf", 1800.0, 0.6, sr, -9.0)
            y = y * (1 - w) + lfilter(b, a, y, axis=-1) * w
    return (y * 10 ** (db / 20.0)).astype(np.float32)


def _pareggia(y: np.ndarray, sue: list, n_on: int) -> float:
    """Quanto alzare ``y`` perche' suoni forte come la registrazione che sostituisce."""
    livelli = [float(np.sqrt(np.mean(np.square(q[:, :n_on])))) for q in sue if q is not None and q.shape[-1]]
    ora = float(np.sqrt(np.mean(np.square(y[:, :n_on]))))
    return float(np.clip(max(livelli) / ora, 0.25, 4.0)) if livelli and max(livelli) > 1e-7 and ora > 1e-7 else 1.0


def _strato(pr: Programma, r: Regione, tasto: int, vel: float) -> Regione | None:
    """La registrazione dello stesso tasto suonata piu' piano di ``r``."""
    return next((q for q in sorted(pr.per_tasto.get(tasto, ()), key=lambda q: -q.hivel)
                 if q.trigger == r.trigger and q.path != r.path and q.hivel < r.lovel and q.sw_last == r.sw_last
                 and (q.seq_pos, q.lorand) == (r.seq_pos, r.lorand) and q.cc_range == r.cc_range), None)


def _una_sola(rr: list[Regione]) -> bool:
    return all(r.seq_len <= 1 and r.hirand - r.lorand >= 1 and r.keytrack == 100 for r in rr)


def _vicino(pr: Programma, tasto: int, vel: float, sw, lontano: float) -> int:
    """Il tasto accanto da cui prendere un'altra registrazione della stessa nota (poi riportata
    all'altezza giusta): cosi' anche chi ha una presa sola non si ripete identico."""
    def suonano(k: int) -> list[Regione]:
        return [r for r in pr.per_tasto.get(k, ()) if r.trigger == "attack" and r.lovel <= vel < r.hivel + 1
                and (r.sw_last is None or r.sw_last == sw)]
    qui = {r.path for r in suonano(tasto)}
    for d in (1, -1, 2, -2, 3, -3, 4, -4):
        altri = suonano(tasto + d)
        if altri and _una_sola(altri) and not qui & {r.path for r in altri} and \
                all(abs(r.center - tasto) <= lontano for r in altri):
            return tasto + d
    return tasto


def _voci(eventi: list, p: dict, seed: int) -> list[tuple]:
    """Quali registrazioni suonano, quando e fino a quando: dipende solo dalle note, mai dal tratto."""
    voci: list[list] = []
    conta: dict[tuple, int] = defaultdict(int)
    spenti: dict[str, list[list]] = defaultdict(list)    # gruppo che strozza -> voci che suonano
    stesse: dict[tuple, list[list]] = defaultdict(list)
    prec: tuple[int, float] | None = None
    ev = sorted(eventi, key=lambda e: (e[0], e[2]))
    accordo = defaultdict(int)
    presa = int(p["take"])
    fila: dict[tuple, tuple[int, int]] = {}             # ultima volta di un tasto e quante di seguito
    for e in ev:
        accordo[e[0]] += 1
    for e in ev:
        s0, dur, pitch, vel = int(e[0]), max(1, int(e[1])), float(e[2]), int(e[3])
        tr = programma(p["instrument"], (e[4] if len(e) > 4 else "") or p["articulation"])
        if tr is None:
            continue
        pr, m = tr
        tasto = int(m.get("map", {}).get(str(int(pitch)), pitch)) + 12 * int(p["octave"])
        vel = min(127.0, max(1.0, 100 + (vel - 100) * p["dynamics"]))
        k = conta[pr.file, tasto] + (presa == 2)
        conta[pr.file, tasto] += 1
        ultima, quante = fila.get((pr.file, tasto), (-10 ** 12, 0))
        quante = quante + 1 if s0 - ultima < 1.5 * p["_sr"] else 0
        fila[pr.file, tasto] = (s0, quante)
        # passo aureo: due colpi di fila non pescano mai la stessa registrazione
        caso = (synth._seme(seed, tasto) % 9973 / 9973 + k * 0.6180339887) % 1.0
        if presa:                                    # le due riprese sono sempre a mezzo giro una dall'altra
            caso = (synth._seme(0, tasto) % 9973 / 9973 + (k - (presa == 2)) * 0.6180339887 + 0.5 * (presa == 2)) % 1.0
        cc = {**pr.cc, 131: vel, 133: float(tasto), 135: caso * 127, 136: caso * 127, 137: 127.0 * (k % 2)}
        sw = pr.tecniche.get((e[4] if len(e) > 4 else p["articulation"] or "").lower(), pr.sw)
        mono = p["legato"] or p["glide"] > 0
        lega = mono and accordo[e[0]] == 1 and prec is not None and prec[0] > s0
        da = prec[1] if lega and p["glide"] > 0 else None
        if lega:                                     # la nota di prima lascia il posto
            for v in voci[-12:]:
                if v[8] is None and v[0] < s0 < v[0] + v[1] and not v[2].trigger.startswith("release"):
                    v[8], v[9] = s0 - v[0] + int(p["_sr"] * 0.01), 0.06
        nuove = []
        da_tasto = tasto
        if (quante + (presa == 2)) % 2 and m.get("category") != "drums" and not m.get("map") and \
                _una_sola([r for r in pr.per_tasto.get(tasto, ()) if r.trigger == "attack"]):
            da_tasto = _vicino(pr, tasto, vel, sw, 6.0 if presa else 3.0)
        dyn = e[5] if len(e) > 5 else ()
        for r in pr.per_tasto.get(da_tasto, ()):
            if not (r.lovel <= vel < r.hivel + 1) or (k % r.seq_len) + 1 != min(r.seq_pos, r.seq_len):
                continue
            if not (r.lorand <= caso < r.hirand or (r.hirand >= 1 and caso >= r.lorand)):
                continue
            if r.sw_last is not None and r.sw_last != sw:
                continue
            if any(not (a <= cc.get(c, 0.0) < b + 1) for c, a, b in r.cc_range if c >= 128):
                continue
            if (r.trigger == "legato") != lega and r.trigger in ("legato", "first"):
                continue
            quando, g = s0, 1.0
            if r.trigger.startswith("release"):
                if p["release_noise"] <= 0:
                    continue
                quando = s0 + dur
                g = p["release_noise"] * 10 ** (-r.rt_decay * dur / p["_sr"] / 20.0)
            quando += int(max(0.0, r.valore("delay", cc, pr.curve) + r.valore("ampeg_delay", cc, pr.curve)) * p["_sr"])
            #         0       1    2  3   4      5    6   7                    8     9      10
            if dyn and r.trigger.startswith("release"):
                g *= 10 ** (dyn[-1] / 20.0)
            nuove.append([quando, dur, r, pr, tasto, vel, cc, (da, lega and p["legato"]), None, 0.0, g,
                          () if r.trigger.startswith("release") else dyn, da_tasto])
        for v in nuove:                              # prima si strozza, poi si suona (due regioni dello stesso colpo no)
            r = v[2]
            if r.group is not None:
                for w in spenti.pop(r.group, []):
                    if w[8] is None and w[0] < s0:
                        w[8] = s0 - w[0]
        for v in nuove:
            r = v[2]
            if r.off_by is not None:
                spenti[r.off_by].append(v)
            if r.note_poly > 0:
                chiave = (r.group, tasto, r.trigger)
                attive = [w for w in stesse[chiave] if w[0] < s0 and w[8] is None]
                for w in attive[:max(0, len({w[0] for w in attive}) - r.note_poly + 1)]:
                    w[8] = s0 - w[0]
                stesse[chiave] = [w for w in stesse[chiave] if w[8] is None] + [v]
        voci += nuove
        prec = (s0 + dur, pitch)
    return voci


def suona(params: dict, eventi: list, length: int, sr: int, seed: int = 0, start: int = 0) -> np.ndarray:
    """``eventi`` = [(inizio, durata, altezza, velocity[, articolazione])] in campioni assoluti.
    -> (2, length) dal campione ``start``: un tratto e' identico allo stesso tratto del render intero."""
    p = {**DEFAULTS, **{k: v for k, v in (params or {}).items() if k in DEFAULTS}}
    m = manifesto(p["instrument"])
    if m is None:
        return _ripiego(p, eventi, length, sr, seed, start)
    out = np.zeros((2, length), dtype=np.float64)
    p["_sr"], p["_testa"] = sr, _f(m.get("lead_in"))
    pk = json.dumps([p, firma(p["instrument"])], sort_keys=True, default=str)
    p["_livelli"] = m.get("levels") or {}            # dopo la chiave: cambiano solo col manifesto, che e' nella firma
    for v in _voci(eventi, p, seed):
        s0, dur, r, pr, tasto, vel, cc, (da, lega), taglia, sfuma, g, dyn, da_tasto = v
        s = s0 - start
        if s >= length or s + int(125 * sr) < 0 or (r.trigger.startswith("release") and s + CAMPIONI_MAX_S * sr < 0):
            continue
        # una registrazione senza giro finisce comunque: note lontane non si calcolano
        if s + dur + int((CAMPIONI_MAX_S) * sr) < 0:
            continue
        chiave = ("campione", pk, pr.file, r.i, tasto, round(vel, 2), dur, sr, round(cc[135], 3), da, lega, taglia, sfuma, dyn)

        def fai() -> np.ndarray:
            y = _o_vuoto(_voce(pr, r, p, tasto, vel, dur, sr, cc, da, lega, taglia, sfuma))
            if da_tasto != tasto and y.shape[-1]:    # la registrazione presa in prestito al livello della sua
                sue = [_voce(pr, q, p, tasto, vel, dur, sr, cc, da, lega, taglia, sfuma) for q in pr.per_tasto.get(tasto, ())
                       if q.trigger == r.trigger and q.lovel <= vel < q.hivel + 1 and q.sw_last in (None, r.sw_last)]
                y = y * _pareggia(y, sue, dur)
            if not dyn:
                return y
            q = _strato(pr, r, da_tasto, vel) if min(dyn) < 0 else None
            return _dinamica(y, None if q is None else _voce(pr, q, p, tasto, vel, dur, sr, cc, da, lega, taglia, sfuma), dyn, dur, sr)
        y = synth._nota(chiave, fai)
        if y.shape[-1]:
            synth._somma(out, y if g == 1.0 else y * g, s)
    out *= 10 ** ((p["gain_db"] + _f(m.get("gain_db"))) / 20.0)
    return out.astype(np.float32)


def _o_vuoto(y: np.ndarray | None) -> np.ndarray:
    return np.zeros((2, 0), dtype=np.float32) if y is None else y


def _ripiego(p: dict, eventi: list, length: int, sr: int, seed: int, start: int) -> np.ndarray:
    from . import libreria, presets       # qui: presets elenca anche gli strumenti di libreria
    s = presets.sound(libreria.ripiego(p["instrument"]))
    par = {**s["params"], "gain_db": s["params"].get("gain_db", 0.0) + p["gain_db"]}
    return synth.render_notes(s["type"], par, [tuple(e[:4]) for e in eventi], length, sr, None, seed, start)
