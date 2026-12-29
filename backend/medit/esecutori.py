"""Esecutori: le note scritte sulla griglia diventano quelle che suonerebbe un musicista.

Una parte "umana" non e' una parte con errori a caso. Il tempo di chi suona deriva piano (l'errore
di una nota somiglia a quello della nota prima), gli accenti seguono la battuta, e ogni strumento ha
limiti fisici: un batterista ha due mani, una chitarra sei corde e quattro dita, un basso suona una
nota per volta, un fiato respira. ``esegui`` applica quelle regole a una lista di note.

Funzioni pure: stesse note, stesso seme, stesso risultato. Tempi in beat, scarti in millisecondi.
"""

from __future__ import annotations

import math
import random
from functools import lru_cache
from itertools import product

RUOLI = {
    "drums": ("groove", "straight"), "hats": ("rolls",), "guitar": ("strum", "fingerpicking", "muted", "power", "as written"),
    "bass": ("fingered", "slides"), "keys": ("natural", "pedal", "rolled"), "strings": ("ensemble",), "winds": ("phrased",),
}
# anticipo o ritardo di chi suona "avanti" o "seduto", in ms
FEEL = {"tight": 0.0, "laid back": 14.0, "pushed": -9.0}
_CORDE = (40, 45, 50, 55, 59, 64)


class EsecutoreError(ValueError):
    pass


class _Mano:
    """Il tempo e il tocco di una persona: una deriva lenta piu' un po' di tremolio."""

    def __init__(self, seed: int, bpm: float, quanto: float):
        self.r, self.bpm, self.q = random.Random(seed), bpm, quanto
        self.deriva = self.forza = 0.0

    def beat(self, ms: float) -> float:
        return ms / 60000.0 * self.bpm

    def tempo(self, ms: float = 5.0) -> float:
        self.deriva = 0.75 * self.deriva + self.r.gauss(0, ms * 0.6)
        return self.beat((self.deriva + self.r.gauss(0, ms * 0.4)) * self.q)

    def tocco(self, v: float = 6.0) -> float:
        self.forza = 0.6 * self.forza + self.r.gauss(0, v * 0.7)
        return self.forza * self.q


def _vel(v: float) -> int:
    return int(max(1, min(127, round(v))))


def _gruppi(note: list[dict]) -> list[list[dict]]:
    """Le note che partono insieme (accordi, colpi sovrapposti)."""
    out: list[list[dict]] = []
    for n in sorted(note, key=lambda n: (n["start"], n["pitch"])):
        if out and n["start"] - out[-1][0]["start"] < 0.02:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def _accento(pos: float, bpb: float) -> float:
    """Il peso del punto della battuta: uno forte, tre medio, levare e sedicesimi piu' leggeri."""
    p = pos % bpb
    if p < 0.02 or bpb - p < 0.02:
        return 6.0
    if abs(p - bpb / 2) < 0.02:
        return 2.0
    f = p % 1.0
    return 0.0 if min(f, 1 - f) < 0.02 else (-7.0 if abs(f - 0.5) < 0.02 else -13.0)


# --------------------------------------------------------------------------
# batteria
# --------------------------------------------------------------------------

_CASSA, _RULLANTE, _PIEDI = {35, 36}, {38, 40}, {35, 36, 44}
_HAT, _PIATTI, _TOM = {42, 46}, {49, 57, 55, 52}, {41, 43, 45, 47, 48, 50}


def _precedenza(p: int) -> int:
    return next((i for i, s in enumerate((_RULLANTE | {37}, _PIATTI, _TOM, {51, 53, 59}, _HAT)) if p in s), 5)


def _batteria(note, m: _Mano, bpb, stile, feel):
    out = []
    gruppi = _gruppi(note)
    occupati = {round(g[0]["start"] * 4) for g in gruppi if any(n["pitch"] in _CASSA | _RULLANTE for n in g)}
    for g in gruppi:
        mani = sorted((n for n in g if n["pitch"] not in _PIEDI and n["pitch"] != 39), key=lambda n: _precedenza(n["pitch"]))
        tengo = {id(n) for n in mani[:2]}            # due bacchette: il resto non si puo' suonare
        insieme = m.tempo(3.5)
        for n in g:
            p, s, v = n["pitch"], n["start"], n["velocity"]
            if p not in _PIEDI and p != 39 and id(n) not in tengo:
                continue
            ms = FEEL[feel] * (1.0 if p in _RULLANTE | {39} else 0.35 if p in _HAT else 0.0)
            if p in _HAT | {51, 59, 70, 54}:         # la mano che tiene il tempo accentua i quarti
                v += 0.9 * _accento(s, bpb) + m.tocco(5)
            elif p in _CASSA | _RULLANTE | {39}:
                v += m.tocco(3)
            else:
                v += m.tocco(5)
            out.append(dict(n, start=s + insieme + m.beat(ms + m.r.gauss(0, 1.5) * m.q), velocity=_vel(v)))
    colpi = [n for n in note if n["pitch"] in _RULLANTE]
    if stile == "groove" and colpi and any(n["pitch"] in _HAT for n in note):
        # note fantasma: rullante appena sfiorato nei sedicesimi liberi vicino al colpo vero
        fine = max(n["start"] for n in note)
        forte = max(n["velocity"] for n in colpi)
        for k in range(int(fine * 4) + 1):
            if k % 4 in (1, 3) and k not in occupati and m.r.random() < 0.3 * m.q and \
                    any(abs(n["start"] * 4 - k) <= 3.01 for n in colpi):
                out.append({"pitch": 38, "start": k / 4 + m.tempo(5), "length": 0.1,
                            "velocity": _vel(min(forte * 0.4, 44) + m.r.uniform(-7, 5))})
    return out


def _rullate(note, m: _Mano, bpb, stile, feel):
    """Hi-hat trap: qualche colpo diventa un rullo di trentaduesimi o terzine che cresce o cala."""
    hat = sorted((n for n in note if n["pitch"] == 42), key=lambda n: n["start"])
    altre = [dict(n) for n in note if n["pitch"] != 42]
    per_battuta: dict[int, list[dict]] = {}
    for n in hat:
        per_battuta.setdefault(int(n["start"] // bpb), []).append(n)
    out = []
    for b, ns in per_battuta.items():
        quanti = 1 + (m.r.random() < m.q) + (b % 4 == 3)
        # i rulli stanno in levare e verso la fine della battuta, dove spingono verso il prossimo uno
        pesi = [0.3 + (n["start"] % bpb) / bpb + (0.5 if abs(n["start"] % 1.0 - 0.5) < 0.02 else 0) for n in ns]
        scelte = set()
        while len(scelte) < min(quanti, len(ns)):
            scelte.add(m.r.choices(range(len(ns)), pesi)[0])
        for i, n in enumerate(ns):
            v = n["velocity"] + 0.8 * _accento(n["start"], bpb) + m.tocco(4)
            if i not in scelte:
                out.append(dict(n, velocity=_vel(v)))
                continue
            dopo = ns[i + 1]["start"] if i + 1 < len(ns) else n["start"] + 0.5
            spazio = min(0.5, max(0.125, dopo - n["start"]))
            passo = m.r.choice((0.125, 0.125, 1 / 6, 1 / 12, 0.0625 if m.bpm < 110 else 0.125))
            k = max(2, int(round(spazio / passo)))
            sale = m.r.random() < 0.7
            for j in range(k):
                u = j / (k - 1)
                out.append(dict(n, start=n["start"] + j * spazio / k, length=spazio / k * 0.9,
                                velocity=_vel(v * (0.55 + 0.45 * (u if sale else 1 - u)))))
    return altre + out


# --------------------------------------------------------------------------
# chitarra
# --------------------------------------------------------------------------


@lru_cache(maxsize=512)
def diteggia(classi: frozenset[int], basso: int, vicino: int = 0) -> tuple[int | None, ...]:
    """I tasti delle sei corde (None = muta) per un accordo che una mano puo' prendere davvero."""
    meglio, voto = (None,) * 6, -1e9
    for f0 in range(0, 10):
        scelte = []
        for a in _CORDE:
            s = [f for f in range(max(1, f0), f0 + 4) if (a + f) % 12 in classi]
            if f0 <= 4 and a % 12 in classi:
                s.append(0)
            scelte.append(s)
        for prima in range(3):                       # la corda del basso; quelle sotto restano mute
            bassi = [f for f in scelte[prima] if (_CORDE[prima] + f) % 12 == basso]
            if not bassi or not all(scelte[prima + 1:]):
                continue
            for t in product(bassi, *scelte[prima + 1:]):
                premuti = [f for f in t if f > 0]
                dita = len(premuti)
                if premuti and 0 not in t:           # barre': l'indice prende tutte le corde al tasto piu' basso
                    dita -= premuti.count(min(premuti)) - 1
                if dita > 4:
                    continue
                suoni = [_CORDE[prima + i] + f for i, f in enumerate(t)]
                v = 12 * len({x % 12 for x in suoni}) + 2 * len(t) - 0.6 * abs(f0 - vicino) - 0.5 * dita \
                    - 2 * sum(a == b for a, b in zip(suoni, suoni[1:])) - 0.3 * f0
                if v > voto:
                    meglio, voto = (None,) * prima + t, v
    return meglio


# (posizione in beat dentro quattro quarti, giu'?, forza)
_PENNATE = ((0, True, 0), (1, True, -8), (1.5, False, -16), (2.5, False, -10), (3, True, -5), (3.5, False, -16))


def _chitarra(note, m: _Mano, bpb, stile, feel):
    gruppi = _gruppi(note)
    fine = max(n["start"] + n["length"] for n in note)
    ritardo = m.beat(FEEL[feel])
    out = []

    def pennata(corde: list[int], s: float, dura: float, v: float, giu: bool, expr: str = "") -> None:
        # la corda dopo suona 6-16 ms piu' tardi: piano = plettro lento
        passo = (17 - 9 * min(1.0, v / 127)) * (0.75 if not giu else 1.0)
        base = s + m.tempo(5) + ritardo
        for i, p in enumerate(corde if giu else corde[::-1]):
            q = m.beat(i * passo + m.r.uniform(-1.5, 1.5) * m.q)
            n = {"pitch": p, "start": base + q, "length": max(0.05, dura - q), "velocity": _vel(v - i * 1.5 + m.tocco(4))}
            out.append({**n, "expr": expr} if expr else n)

    vicino = 0
    for i, g in enumerate(gruppi):
        s = g[0]["start"]
        dopo = gruppi[i + 1][0]["start"] if i + 1 < len(gruppi) else fine
        dura = max(0.1, min(max(n["length"] for n in g), dopo - s) if stile == "as written" else dopo - s)
        v = sum(n["velocity"] for n in g) / len(g)
        if len(g) < 3 or stile == "as written":
            pennata([n["pitch"] for n in g], s, dura, v, _accento(s, bpb) > -10)
            continue
        basso = g[0]["pitch"] % 12
        tasti = diteggia(frozenset(n["pitch"] % 12 for n in g), basso, vicino)
        corde = [a + f for a, f in zip(_CORDE, tasti) if f is not None]
        if not corde:                                # accordo impossibile da diteggiare: com'era scritto
            corde = [n["pitch"] for n in g]
        else:
            vicino = min((f for f in tasti if f), default=0)
        if stile == "power":
            r = 40 + (basso - 40) % 12
            for k in range(max(1, int(round(dura * 2)))):
                pennata([r, r + 7, r + 12], s + k / 2, min(0.46, dura), v + (4 if k % 2 == 0 else -6), True)
        elif stile == "muted":
            for k in range(max(1, int(round(dura * 4)))):
                t = s + k / 4
                if k == 0 or k % 8 in (3, 6):
                    pennata(corde[-4:], t, 0.16, v, k % 2 == 0, "muted")
                elif m.r.random() < 0.25 + 0.35 * m.q:
                    pennata(corde[-3:], t, 0.07, v * 0.42, k % 2 == 0, "muted")
        elif stile == "fingerpicking":
            # pollice sui quarti (fondamentale e corda accanto), dita in mezzo sulle corde acute
            alte, dita = corde[-3:], (0, 2, 1, 2)
            for k in range(max(1, int(round(dura * 2)))):
                p = corde[0 if (k // 2) % 2 == 0 else min(1, len(corde) - 1)] if k % 2 == 0 else alte[dita[(k // 2) % 4] % len(alte)]
                pennata([p], s + k / 2, dura - k / 2, v + (2 if k % 2 == 0 else -8), True)
                if k == 0 and len(alte) > 1:
                    pennata([alte[-1]], s, dura, v - 4, True)
        else:
            colpi = [(s, True, 0)]
            b0 = math.floor(s / 4) * 4
            while b0 < s + dura:
                colpi += [(b0 + q, giu, f) for q, giu, f in _PENNATE if s + 0.2 < b0 + q < s + dura - 0.05]
                b0 += 4
            for j, (t, giu, f) in enumerate(colpi):
                prox = colpi[j + 1][0] if j + 1 < len(colpi) else s + dura
                pennata(corde if giu else corde[-4:], t, prox - t, v + f * (0.5 + 0.5 * m.q), giu)
    return out


# --------------------------------------------------------------------------
# basso, tasti, archi, fiati
# --------------------------------------------------------------------------


def _basso(note, m: _Mano, bpb, stile, feel):
    ns = [dict(g[0]) for g in _gruppi(note)]         # una nota per volta: la piu' bassa
    out = []
    for i, n in enumerate(ns):
        s, dopo = n["start"], ns[i + 1]["start"] if i + 1 < len(ns) else None
        spazio = (dopo - s) if dopo is not None else n["length"]
        dura = min(n["length"], spazio)
        salto = abs(ns[i + 1]["pitch"] - n["pitch"]) if dopo is not None else 99
        if stile == "slides" and dopo is not None and spazio - n["length"] < 0.3 and 0 < salto <= 7 and m.r.random() < 0.4 + 0.4 * m.q:
            dura = spazio + m.beat(45)               # si sovrappone: con glide lo strumento ci scivola
        elif spazio - dura < 0.05:
            dura -= min(m.beat(18 + 14 * m.r.random()), dura * 0.3)   # il dito si stacca prima della prossima
        v = n["velocity"] + 0.5 * _accento(s, bpb) + (0 if i % 2 == 0 else -4) + m.tocco(4)     # indice e medio
        out.append(dict(n, start=s + m.tempo(4) + m.beat(FEEL[feel] * 0.7), length=max(0.05, dura), velocity=_vel(v)))
        if stile == "fingered" and dopo is not None and spazio - n["length"] >= 0.2 and dopo % 1 < 0.02 and m.r.random() < 0.45 * m.q:
            out.append({"pitch": n["pitch"], "start": dopo - 0.25 + m.tempo(4), "length": 0.07,
                        "velocity": _vel(34 + m.r.uniform(-6, 8))})        # nota morta prima del battere
    return out


def _tasti(note, m: _Mano, bpb, stile, feel):
    gruppi = _gruppi(note)
    # il pedale cambia quando cambia l'armonia: a ogni accordo
    cambi = [g[0]["start"] for g in gruppi if len(g) >= 3]
    out = []
    for g in gruppi:
        base = g[0]["start"] + m.tempo(6) + m.beat(FEEL[feel])
        passo = 32.0 if stile == "rolled" and len(g) >= 3 else 4.0
        for i, n in enumerate(g):
            v = n["velocity"] + 0.4 * _accento(n["start"], bpb) + m.tocco(4)
            if len(g) >= 3:                          # la melodia canta, le voci interne stanno sotto
                v += 6 if i == len(g) - 1 else (-1 if i == 0 else -8)
            dura = n["length"]
            if stile == "pedal":
                prox = next((c for c in cambi if c > n["start"] + 0.05), None)
                dura = max(dura, prox - n["start"] + m.beat(35)) if prox is not None else dura
            q = m.beat(max(0.0, i * passo + m.r.gauss(0, 2.5) * m.q))
            out.append(dict(n, start=base + q, length=max(0.05, dura - q + m.beat(m.r.uniform(-20, 5)) * m.q), velocity=_vel(v)))
    return out


def _linee(note, m: _Mano, bpb, stile, feel, tecniche, fiato: bool):
    """Archi e fiati: note legate dentro la frase, staccate se brevi, dinamica ad arco."""
    ns = sorted((dict(n) for n in note), key=lambda n: (n["start"], n["pitch"]))
    inizi = sorted({round(n["start"], 3) for n in ns})
    out, da_respiro = [], 0.0
    for n in ns:
        s, dura = n["start"], n["length"]
        prox = next((x for x in inizi if x > s + 0.03), None)
        breve = dura * 60 / m.bpm < 0.2
        legata = prox is not None and abs(s + dura - prox) < 0.06 and not breve
        if fiato and legata and prox - da_respiro > 2 * bpb and prox % bpb < 0.02:
            legata, dura, da_respiro = False, dura - min(0.25, dura * 0.3), prox      # prende fiato
        elif legata:
            dura = prox - s + m.beat(45)
        arco = 7 * math.sin(math.pi * ((s % (2 * bpb)) / (2 * bpb)))
        # l'arco ci mette a partire: chi suona anticipa le note lunghe
        anticipo = 0.0 if breve or fiato else -60.0      # misurato: una sezione arriva a meta' suono in 90-240 ms
        # gli orchestrali non attaccano mai insieme al millisecondo
        scarto = m.beat(anticipo + m.r.uniform(0, 14) * m.q + FEEL[feel] * 0.7) + m.tempo(5)
        n.update(start=s + scarto, length=max(0.05, dura), velocity=_vel(n["velocity"] + arco + 0.3 * _accento(s, bpb) + m.tocco(4)))
        if breve and "staccato" in tecniche and not n.get("expr"):
            n["expr"] = "staccato"
        out.append(n)
    _respira(out, m, bpb)
    return out


def _respira(note: list[dict], m: _Mano, bpb: float) -> None:
    """La dinamica dentro le note: la frase cresce verso il centro e cala, e una nota lunga si gonfia
    invece di restare ferma. La curva e' della frase, cosi' due note legate si passano lo stesso livello."""
    ordinate = sorted(note, key=lambda n: n["start"])
    frasi: list[list[float]] = []
    for n in ordinate:
        a, z = n["start"], n["start"] + n["length"]
        if frasi and a - frasi[-1][1] < 0.3 and a - frasi[-1][0] < 4 * bpb - 0.2:
            frasi[-1][1] = max(frasi[-1][1], z)
        else:
            frasi.append([a, z])
    fondo, onda = 3.0 + 6.0 * m.q, 3.5 * m.q
    for n in ordinate:
        secondi = n["length"] * 60 / m.bpm
        if n.get("dyn") or n.get("expr") in ("staccato", "pizzicato") or secondi < 0.45:
            continue
        fa, fz = next(f for f in reversed(frasi) if n["start"] >= f[0] - 1e-9)
        punti = []
        for i in range(7):
            t = n["start"] + n["length"] * i / 6
            u = min(1.0, max(0.0, (t - fa) / max(1e-6, fz - fa)))
            v = -fondo * (1 - math.sin(math.pi * u ** 0.85))         # il culmine sta un po' prima della meta'
            # l'onda entra un po' per volta: due note legate lunghe quasi uguali finiscono e iniziano pari
            v -= onda * min(1.0, max(0.0, secondi - 0.7)) * (1 - math.sin(math.pi * i / 6))
            punti.append(round(v, 1))
        n["dyn"] = punti


def seconda_presa(note: list[dict], bpm: float, seed: int = 0, quanto: float = 0.6) -> list[dict]:
    """La stessa parte risuonata dalla stessa persona: un'altra deriva, un altro tocco. Le note di una
    pennata o di un accordo si spostano insieme, come la mano che le suona."""
    m = _Mano(seed, bpm, 0.35 + 0.65 * max(0.0, min(1.0, quanto)))
    out, inizio, scarto = [], None, 0.0
    for n in sorted(note, key=lambda n: (n["start"], n["pitch"])):
        if inizio is None or n["start"] - inizio > m.beat(70):
            inizio, scarto = n["start"], m.tempo(11)
        out.append(dict(n, start=round(max(0.0, n["start"] + scarto + m.beat(m.r.gauss(0, 1.2))), 4),
                        length=round(max(0.05, n["length"] + m.beat(m.r.uniform(-18, 10))), 4),
                        velocity=_vel(n["velocity"] + m.tocco(7))))
    return out


def esegui(note: list[dict], ruolo: str, stile: str = "", bpm: float = 120.0, bpb: float = 4.0, feel: str = "tight",
           quanto: float = 0.6, seed: int = 0, tecniche: tuple[str, ...] = ()) -> list[dict]:
    """``quanto`` 0-1: da un turnista impeccabile a una presa dal vivo."""
    if ruolo not in RUOLI:
        raise EsecutoreError(f"unknown player {ruolo!r}; available: {', '.join(RUOLI)}")
    stile = stile or RUOLI[ruolo][0]
    if stile not in RUOLI[ruolo]:
        raise EsecutoreError(f"style for {ruolo} must be one of {', '.join(RUOLI[ruolo])}")
    if feel not in FEEL:
        raise EsecutoreError(f"feel must be one of {', '.join(FEEL)}")
    if not note:
        return []
    m = _Mano(seed, bpm, max(0.0, min(1.0, quanto)))
    if ruolo in ("strings", "winds"):
        out = _linee(note, m, bpb, stile, feel, tecniche, ruolo == "winds")
    else:
        out = {"drums": _batteria, "hats": _rullate, "guitar": _chitarra, "bass": _basso, "keys": _tasti}[ruolo](
            note, m, bpb, stile, feel)
    for n in out:
        n["start"], n["length"] = round(max(0.0, n["start"]), 4), round(n["length"], 4)
        if n.get("expr") == "muted" and "muted" not in tecniche:
            n["expr"] = ""                           # la nota resta corta: basta quello
    return sorted(out, key=lambda n: (n["start"], n["pitch"]))
