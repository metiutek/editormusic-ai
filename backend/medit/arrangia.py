"""Arrangiatore: da un giro con tutti gli strumenti a una canzone che si muove.

Un giro ripetuto uguale non racconta niente. Qui ogni sezione ha un'energia (0-1) che decide chi suona,
quanto forte e come: la strofa si svuota, il ritornello si riempie, l'ultima battuta prepara quella dopo
(fill, stacco, crescendo), la seconda strofa non e' la prima, e la fine chiude su un accordo tenuto.
Le note restano quelle scritte: si tolgono, si pesano e si legano, non se ne inventa l'armonia.

Funzioni pure: stesse note, stesso seme, stesso risultato. Tempi in beat dall'inizio del giro.
"""

from __future__ import annotations

import random

ENERGIA = {"intro": 0.25, "verse": 0.45, "pre-chorus": 0.62, "prechorus": 0.62, "pre": 0.62, "chorus": 0.9, "hook": 0.9,
           "refrain": 0.9, "drop": 1.0, "bridge": 0.4, "breakdown": 0.25, "break": 0.25, "solo": 0.8, "outro": 0.3,
           "ending": 0.3}
# da quale energia entra ogni ruolo; il secondo strumento dello stesso ruolo aspetta un po' di piu'
ENTRA = {"chords": 0.0, "pad": 0.35, "bass": 0.35, "drums": 0.4, "arp": 0.55, "lead": 0.7}
_RULLANTE, _RIM, _HAT, _APERTO, _RIDE, _CRASH = {38, 40}, 37, {42, 44}, 46, 51, {49, 57}
_CASSA, _TOM = {35, 36}, (50, 47, 45)


def energia(nome: str, volta: int = 0) -> float:
    """L'energia di una sezione dal suo nome; ogni ritorno sale un po'."""
    n = nome.strip().lower()
    e = next((v for k, v in ENERGIA.items() if n.startswith(k)), 0.6)
    return min(1.0, e + 0.06 * volta)


def soglie(ruoli: list[str]) -> list[float]:
    visti: dict[str, int] = {}
    out = []
    for r in ruoli:
        k = visti.get(r, 0)
        visti[r] = k + 1
        out.append(min(0.88, ENTRA.get(r, 0.5) + (0.0 if r == "drums" else 0.3 * k)))
    return out


def chi_suona(ruoli: list[str], e: float) -> list[bool]:
    s = soglie(ruoli)
    if not s:
        return []
    si = [e >= x for x in s]
    if not any(si):
        si[s.index(min(s))] = True
    return si


def _giro(note: list[dict], giro: float, durata: float) -> list[dict]:
    """Il giro ripetuto fino a riempire ``durata``; ogni nota ricorda a che ripetizione appartiene."""
    out, k = [], 0
    while k * giro < durata - 1e-6:
        for n in note:
            s = n["start"] + k * giro
            if s < durata - 1e-6:
                out.append(dict(n, start=s, length=min(n["length"], durata - s)))
        k += 1
    return out


def _v(x: float) -> int:
    return int(max(1, min(127, round(x))))


def _batteria(note, durata, bpb, e, dopo, r: random.Random, pezzi: set[int]) -> list[dict]:
    ce = lambda p: p in pezzi                        # noqa: E731
    out = []
    for n in note:
        n = dict(n)
        p, passo = n["pitch"], n["start"] % 0.5
        if p in _CRASH:                              # i piatti li decide la forma, non il giro
            continue
        if e < 0.5:
            if p in _RULLANTE and ce(_RIM):
                if n["velocity"] < 60:               # le note fantasma sul bordo non esistono
                    continue
                n["pitch"] = _RIM
            elif p == _APERTO and ce(42):
                n["pitch"] = 42
        elif e >= 0.8 and p in _HAT and ce(_RIDE):   # nel ritornello la mano passa sul ride
            if min(passo, 0.5 - passo) > 0.08:
                continue
            n["pitch"] = _RIDE
        out.append(n)
    ultima = durata - bpb
    crash = next((c for c in (49, 57) if ce(c)), None)
    if crash and e >= 0.6:
        out.append({"pitch": crash, "start": 0.0, "length": 1.0, "velocity": _v(88 + 20 * e)})
    # ogni quattro battute un segno piccolo: l'hi-hat si apre in levare
    if ce(_APERTO) and e >= 0.4:
        for b in range(3, int(durata / bpb), 4):
            t = b * bpb + bpb - 0.5
            if t < ultima:
                out = [n for n in out if not (n["pitch"] in _HAT and abs(n["start"] - t) < 0.08)]
                out.append({"pitch": _APERTO, "start": t, "length": 0.4, "velocity": _v(70 + 20 * e)})
    if dopo is None or dopo < e - 0.15 or ultima < 0:
        return out                                   # si scende, o e' finita: niente fill
    lungo = min(bpb, 2.0 if dopo > e + 0.15 else 1.0)
    da = durata - lungo
    out = [n for n in out if n["start"] < da - 0.05 or n["pitch"] in _CASSA]
    tamburi = [t for t in _TOM if ce(t)]
    rul = 38 if ce(38) else 40
    passi = int(round(lungo * 4))
    for i in range(passi):
        u = i / max(1, passi - 1)
        if i % 2 and u < 0.5 and r.random() < 0.6:
            continue                                 # respira, poi si riempie
        p = tamburi[min(len(tamburi) - 1, int((u - 0.5) * 2 * len(tamburi)))] if tamburi and u >= 0.5 else rul
        out.append({"pitch": p, "start": da + i * 0.25, "length": 0.2,
                    "velocity": _v((58 if i % 2 else 72) + 38 * u * (0.7 + 0.3 * dopo) + r.uniform(-4, 4))})
    return out


def _semplice(note: list[dict], bpb: float) -> list[dict]:
    """Basso nelle parti leggere: solo i tempi forti, tenuti fino al prossimo."""
    forti = [dict(n) for n in note if min((n["start"] + 0.12) % (bpb / 2), 9) < 0.25]
    if not forti:
        return note
    for a, b in zip(forti, forti[1:]):
        if b["start"] - a["start"] > 0.3:
            a["length"] = max(a["length"], b["start"] - a["start"] - 0.1)
    return forti


def parte(note: list[dict], ruolo: str, giro: float, durata: float, bpb: float, e: float, dopo: float | None,
          seed: int = 0, pezzi: set[int] | None = None, culmine: bool = False) -> list[dict]:
    """Le note di uno strumento in una sezione. ``dopo`` = energia della sezione che segue (None = fine);
    ``pezzi`` = i tamburi che il kit ha davvero; ``culmine`` = l'ultimo ritornello."""
    r = random.Random(seed)
    ns = _giro(note, giro, durata)
    if ruolo == "drums":
        ns = _batteria(ns, durata, bpb, e, dopo, r, pezzi if pezzi is not None else set(range(128)))
    else:
        if ruolo == "bass" and e < 0.5:
            ns = _semplice(ns, bpb)
        if culmine and ruolo == "chords":            # l'ultimo ritornello si apre un'ottava sopra
            cime: dict[float, dict] = {}
            for n in ns:
                k = round(n["start"] * 8)
                if k not in cime or n["pitch"] > cime[k]["pitch"]:
                    cime[k] = n
            ns += [dict(n, pitch=n["pitch"] + 12, velocity=_v(n["velocity"] - 16)) for n in cime.values()
                   if n["pitch"] + 12 <= 88]
        if dopo is not None and dopo >= e + 0.25 and durata > 2 * bpb:
            if ruolo == "pad":                       # chi tiene le note cresce verso il ritornello
                for n in ns:
                    if n["start"] + n["length"] > durata - bpb and n["length"] >= 1 and not n.get("dyn"):
                        n["dyn"] = [-8.0, 0.0]
            else:                                    # gli altri si fermano un attimo prima: lo stacco
                stop = durata - 1.0
                ns = [dict(n, length=min(n["length"], stop - n["start"])) for n in ns if n["start"] < stop - 0.05]
    peso = (e - 0.7) * 27
    sale = dopo is not None and dopo > e + 0.15
    for n in ns:
        v = n["velocity"] + (peso if ruolo != "drums" or n["pitch"] not in _CRASH else 0)
        if sale and n["start"] >= durata - 2 * bpb:
            v += 10 * (n["start"] - (durata - 2 * bpb)) / (2 * bpb)
        n["velocity"] = _v(max(v, 24))
    return sorted(ns, key=lambda n: (n["start"], n["pitch"]))


def chiusura(note: list[dict], ruolo: str, bpb: float, e: float, pezzi: set[int] | None = None) -> list[dict]:
    """L'ultima battuta: il primo accordo del giro, tenuto e lasciato suonare."""
    if ruolo == "drums":
        ci = pezzi if pezzi is not None else set(range(128))
        return [{"pitch": p, "start": 0.0, "length": 1.0, "velocity": _v(70 + 30 * e)} for p in (36, 49) if p in ci]
    if ruolo == "arp":
        return []
    primi = [n for n in note if n["start"] < 0.3]
    if not primi and ruolo != "lead":
        t = min((n["start"] for n in note), default=0.0)
        primi = [n for n in note if n["start"] < t + 0.3]
    if ruolo in ("bass", "lead"):
        primi = primi[:1]
    alte: dict[int, dict] = {}
    for n in primi:
        alte.setdefault(n["pitch"], n)
    lungo = {"dyn": [0.0, -4.0, -12.0]} if ruolo == "pad" else {}
    return [{"pitch": p, "start": min(0.1, n["start"]), "length": bpb - 0.1, "velocity": _v(n["velocity"] + (e - 0.7) * 27),
             **lungo} for p, n in sorted(alte.items())]
