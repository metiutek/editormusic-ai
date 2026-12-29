"""Canto: lo strumento ``voice``, una voce che canta le note di una clip MIDI.

L'idea: l'agente scrive *cosa* cantare nel modo piu' corto possibile, medit fa il resto.

- **Notazione a righe** (``parse_testo``): una frase per riga, ``battuta | sillabe | note``::

      9  | Sot-to_il cie-lo ne-ro | E4:.5 E4 G4 A4:1 G4:.5 E4:1.5
      11 | cam-mi-no da so-lo*    | C5:.5 B4 A4 G4 A4:1 G4 E4:2
      13 | e la not-te mi par-la          (senza note: la melodia la compone medit)

  ``-`` separa le sillabe (se manca, medit sillaba da solo), ``_`` unisce due parole su una
  nota (sinalefe), ``*`` allunga la vocale sulla nota dopo (melisma), ``^`` forza l'accento.
  Le note sono quelle di ``add_melody`` (``nota:beat``, ``r`` pausa, ``~`` legatura, ``!``
  accento, ``?`` piano) piu' ``v`` vibrato, ``0`` niente vibrato, ``/`` attacco scivolato,
  ``'`` respiro prima.
- **Tutto il resto e' automatico**: sillabe e accenti dell'italiano, consonanti che partono
  prima del battito, transizioni fra le note, vibrato sulle note lunghe, respiri, dinamica.
- **Sulle note** restano solo la sillaba (``Note.lyric``) e i segni (``Note.expr``): la clip
  si modifica nel piano roll come tutte le altre e il render ricalcola solo le frasi cambiate.
- **Il motore e' un pezzo che si cambia** (``MOTORI``): riceve la partitura fonetica gia'
  pronta (fonemi con i tempi, curve di intonazione ed energia) e restituisce l'audio. Il
  motore ``guide`` e' una sintesi a formanti in numpy: sempre disponibile, veloce, serve da
  guida; i motori neurali (DiffSinger…) si aggiungono qui senza toccare il resto.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from itertools import pairwise

import numpy as np
from scipy.signal import butter, sosfilt

from . import diffsinger, synth, theory

FRAME = 0.005   # s: passo delle curve della partitura


class CantoError(ValueError):
    """Testo o note che non si possono cantare: il messaggio dice come scriverli."""


# --------------------------------------------------------------------------
# lingua: sillabe, accenti, fonemi
# --------------------------------------------------------------------------

VOCALI_FON = ("a", "e", "E", "i", "o", "O", "u")
_VOC = set("aeiouàèéìíòóùúy")
_FORTI = set("aeoàèéòó")
_DEBOLI_ACC = set("ìíùú")
_ACC = set("àèéìíòóùú")
# parole che in una frase non portano accento (articoli, preposizioni, congiunzioni…)
_ATONE = {
    "it": {
        "il", "lo", "la", "i", "gli", "le", "l", "un", "uno", "una", "di", "a", "da", "in", "con", "su",
        "per", "tra", "fra", "e", "ed", "o", "od", "ma", "che", "se", "mi", "ti", "si", "ci", "vi", "ne",
        "non", "del", "della", "dello", "dei", "degli", "delle", "al", "alla", "allo", "ai", "agli", "alle",
        "dal", "dalla", "nel", "nella", "sul", "sulla", "col",
    },
    "en": {
        "a", "an", "the", "of", "to", "in", "on", "at", "by", "for", "and", "or", "but", "if", "as", "is",
        "it", "my", "your", "his", "her", "its", "our", "their", "i", "you", "we", "they", "me", "him",
        "us", "them", "be", "am", "are", "was",
    },
}


def _pulisci(w: str) -> str:
    """Solo lettere minuscole (accenti compresi); l'apostrofo unisce (``l'amore`` -> ``lamore``)."""
    w = unicodedata.normalize("NFC", w.lower()).replace("’", "'")
    return "".join(ch for ch in w if ch.isalpha())


def _onset_ok(c: str) -> bool:
    """``c`` puo' aprire una sillaba italiana?"""
    if len(c) <= 1:
        return True
    if c in ("ch", "gh", "gn", "gl", "sc", "ps", "pn", "ts"):
        return True
    if len(c) == 2 and c[0] in "bcdfgptv" and c[1] in "lr":
        return True
    if c[:2] in ("ch", "gh") and c[2:] in ("l", "r"):
        return True
    return c[0] == "s" and c[1] != "s" and _onset_ok(c[1:])


def _nuclei(w: str, a: int, b: int) -> list[tuple[int, int]]:
    """Divide un gruppo di vocali in nuclei: iato fra due vocali forti o con i/u accentate;
    una i/u fra due vocali fa da consonante (a-iu-to, gio-ia)."""
    tagli = []
    for k in range(a + 1, b):
        x, y = w[k - 1], w[k]
        if (x in _FORTI and y in _FORTI) or x in _DEBOLI_ACC or y in _DEBOLI_ACC or y in "iu" and k + 1 < b and x in _VOC and w[k + 1] in _VOC and (k - 1) not in tagli:
            tagli.append(k)
    out, s = [], a
    for k in sorted(set(tagli)):
        out.append((s, k))
        s = k
    out.append((s, b))
    return out


def sillabe_it(w: str) -> list[str]:
    """Sillabe di una parola italiana (gia' pulita): ``cammino`` -> ``cam-mi-no``."""
    if not w:
        return []
    nuc = []
    for m in re.finditer("[aeiouàèéìíòóùúy]+", w):
        a, b = m.start(), m.end()
        # la i di ci/gi/sci e la u di qu/gu davanti a vocale stanno con la consonante
        nuc.extend(_nuclei(w, a, b))
    if not nuc:
        return [w]
    confini = [0]
    for (_, b1), (a2, _) in pairwise(nuc):
        grappolo = w[b1:a2]
        taglio = b1 + len(grappolo)
        for i in range(len(grappolo) + 1):
            if _onset_ok(grappolo[i:]):
                taglio = b1 + i
                break
        confini.append(taglio)
    confini.append(len(w))
    return [w[x:y] for x, y in pairwise(confini) if y > x]


def sillabe_generico(w: str) -> list[str]:
    """Sillabe per le lingue senza regole qui (inglese…): gruppi di vocali, VCV -> V-CV,
    VCCV -> VC-CV, la e finale muta resta con la sillaba prima. Meglio scriverle col trattino."""
    if not w:
        return []
    voc = "aeiouyàèéìíòóùú"
    runs = [(m.start(), m.end()) for m in re.finditer(f"[{voc}]+", w)]
    if len(runs) > 1 and w.endswith("e") and runs[-1] == (len(w) - 1, len(w)) and w[-2] not in voc and w[-2] != "l":
        runs.pop()
    if len(runs) <= 1:
        return [w]
    confini = [0]
    for (_, b1), (a2, _) in pairwise(runs):
        g = a2 - b1
        confini.append(b1 if g == 0 else (b1 if g == 1 else b1 + 1))
    confini.append(len(w))
    return [w[x:y] for x, y in pairwise(confini) if y > x]


def fonemi_it(w: str) -> list[tuple[str, int]]:
    """Fonemi di una parola italiana pulita, ognuno con l'indice della lettera da cui nasce."""
    out: list[tuple[str, int]] = []
    n = len(w)
    i = 0

    def ch(k: int) -> str:
        return w[k] if 0 <= k < n else ""

    def voc(k: int) -> bool:
        return ch(k) in _VOC

    while i < n:
        c, d, e = ch(i), ch(i + 1), ch(i + 2)
        if c in _VOC:
            if c in "ií" and voc(i + 1) and c == "i":
                out.append(("j", i))
            elif c == "u" and voc(i + 1) and (ch(i - 1) in "qg" or not voc(i - 1)):
                out.append(("w", i))
            else:
                out.append(({"à": "a", "è": "E", "é": "e", "ì": "i", "í": "i", "ò": "O", "ó": "o",
                             "ù": "u", "ú": "u", "y": "i"}.get(c, c), i))
            i += 1
            continue
        if c == "c":
            if d == "h":
                out.append(("k", i))
                i += 2
            elif d == "c" and e in "eièéì":
                out.append(("tS", i))
                i += 1
            elif d in "eièéì":
                out.append(("tS", i))
                i += 2 if d == "i" and voc(i + 2) else 1
            else:
                out.append(("k", i))
                i += 1
            continue
        if c == "g":
            if d == "n":
                out.append(("J", i))
                i += 2
            elif d == "l" and e == "i":
                out.append(("L", i))
                i += 3 if voc(i + 3) else 2
            elif d == "h":
                out.append(("g", i))
                i += 2
            elif d == "g" and e in "eièéì":
                out.append(("dZ", i))
                i += 1
            elif d in "eièéì":
                out.append(("dZ", i))
                i += 2 if d == "i" and voc(i + 2) else 1
            else:
                out.append(("g", i))
                i += 1
            continue
        if c == "s" and d == "c" and e in "eièéì":
            out.append(("S", i))
            i += 3 if e == "i" and voc(i + 3) else 2
            continue
        if c == "s":
            out.append(("z" if d in "bdgvlmnr" else "s", i))
        elif c == "z":
            out.append(("ts", i))
        elif c == "q":
            out.append(("k", i))
        elif c == "x":
            out.extend([("k", i), ("s", i)])
        elif c == "h":
            pass
        elif c in "bdfjklmnprtvw":
            out.append((c, i))
        i += 1
    return out


def _accento(syl: list[str], lingua: str) -> int:
    for k, s in enumerate(syl):
        if any(ch in _ACC for ch in s):
            return k
    if len(syl) <= 1:
        return 0
    return len(syl) - 2 if lingua == "it" else 0


@dataclass
class Sillaba:
    testo: str                    # come si mostra sulla nota ("cie", "to_il")
    fonemi: list[str] = field(default_factory=list)
    accento: bool = False         # sillaba tonica di una parola piena
    extra: int = 0                # note in piu' sulla stessa vocale (melisma, ``*``)
    inizio_parola: bool = True
    fine_parola: bool = True


def _parola(w: str, lingua: str) -> list[Sillaba]:
    """Una parola (con eventuali ``-`` ``^`` ``*`` scritti dall'agente) -> sillabe con fonemi."""
    stelle = len(w) - len(w.rstrip("*"))
    w = w.rstrip("*")
    pezzi = w.split("-") if "-" in w else None
    forzata = None
    if pezzi:
        for k, p in enumerate(pezzi):
            if p.startswith("^"):
                forzata = k
        pezzi = [_pulisci(p) for p in pezzi]
        pezzi = [p for p in pezzi if p]
    else:
        if w.startswith("^"):
            forzata = 0
        pulita = _pulisci(w)
        pezzi = (sillabe_it(pulita) if lingua == "it" else sillabe_generico(pulita)) if pulita else []
    if not pezzi:
        return []
    intera = "".join(pezzi)
    fon = fonemi_it(intera)       # anche fuori dall'italiano: per la guida basta un'approssimazione
    # i fonemi vanno alla sillaba che contiene la loro lettera
    limiti, s = [], 0
    for p in pezzi:
        limiti.append((s, s + len(p)))
        s += len(p)
    acc = forzata if forzata is not None else _accento(pezzi, lingua)
    atona = intera in _ATONE.get(lingua, set())
    out = []
    for k, (a, b) in enumerate(limiti):
        f = [ph for ph, idx in fon if a <= idx < b]
        out.append(Sillaba(testo=pezzi[k], fonemi=f, accento=(k == acc and not atona),
                           inizio_parola=(k == 0), fine_parola=(k == len(limiti) - 1)))
    out[-1].extra = stelle
    return out


def sillaba_testo(testo: str, lingua: str = "it") -> list[Sillaba]:
    """Una riga di testo -> sillabe cantabili. ``_`` unisce l'ultima sillaba di una parola
    alla prima della successiva (sinalefe)."""
    out: list[Sillaba] = []
    for tok in testo.split():
        tok = tok.strip(",.;:!?\"“”«»()[]")
        if not tok:
            continue
        parole = [p for p in tok.split("_") if p]
        gruppo: list[Sillaba] = []
        for p in parole:
            s = _parola(p, lingua)
            if not s:
                continue
            if gruppo:
                a, b = gruppo[-1], s[0]
                gruppo[-1] = Sillaba(testo=f"{a.testo}_{b.testo}", fonemi=a.fonemi + b.fonemi,
                                     accento=a.accento or b.accento, extra=a.extra + b.extra,
                                     inizio_parola=a.inizio_parola, fine_parola=b.fine_parola)
                gruppo.extend(s[1:])
            else:
                gruppo.extend(s)
        out.extend(gruppo)
    return out


def fonemi_sillaba(testo: str, lingua: str = "it") -> list[str]:
    """I fonemi di una sillaba gia' scritta su una nota ("cie", "to_il")."""
    fon: list[str] = []
    for p in testo.split("_"):
        pul = _pulisci(p)
        if pul:
            fon.extend(ph for ph, _ in fonemi_it(pul))
    return fon


# --------------------------------------------------------------------------
# notazione delle frasi
# --------------------------------------------------------------------------

_SEGNI = "!?~v0/'"
_TOK_NOTA = re.compile(r"^([A-Ga-g][#b]?-?\d|r|R|\d{1,3})(?::([\d.]+(?:/[\d.]+)?))?([" + re.escape(_SEGNI) + r"]*)$")


@dataclass
class NotaCanto:
    pitch: int | None             # None = pausa
    length: float                 # beat
    segni: str = ""


def parse_note(testo: str) -> list[NotaCanto]:
    """``E4:.5 E4 G4~ G4 r:1 A4:1v`` -> note con durata ed espressione (legature unite)."""
    out: list[NotaCanto] = []
    dur = 1.0
    lega = False
    for tok in testo.split():
        pre = ""
        while tok.startswith(("'", "/")):
            pre += tok[0]
            tok = tok[1:]
        m = _TOK_NOTA.match(tok)
        if not m:
            raise CantoError(f"cannot read the note {tok!r}: write NOTE:BEATS like E4:0.5 (r = rest; marks after "
                             "the beats: ! accent, ? soft, ~ tie, v vibrato, 0 no vibrato, / slide in, ' breath)")
        nome, d, segni = m.groups()
        segni = pre + segni
        if d:
            try:
                if "/" in d:
                    a, b = d.split("/", 1)
                    dur = float(a or 1) / float(b)
                else:
                    dur = float(d)
            except (ValueError, ZeroDivisionError):
                raise CantoError(f"bad duration in {tok!r}") from None
            if dur <= 0:
                raise CantoError(f"duration must be > 0 in {tok!r}")
        if nome in ("r", "R"):
            out.append(NotaCanto(None, dur, ""))
            lega = False
            continue
        try:
            p = theory.parse_pitch(nome)
        except theory.TheoryError as exc:
            raise CantoError(str(exc)) from None
        if lega and out and out[-1].pitch == p:
            out[-1].length += dur
            out[-1].segni += segni.replace("~", "")
        else:
            out.append(NotaCanto(p, dur, segni.replace("~", "")))
        lega = "~" in segni
    return out


@dataclass
class Frase:
    riga: int                     # 1-based nel testo
    bar: float | None             # battuta (1-based, con frazione) o None = dopo la frase prima
    testo: str
    sillabe: list[Sillaba]
    note: list[NotaCanto] | None  # None = da comporre


_BAR = re.compile(r"^\s*(\d+(?:\.\d+)?)(?:\s*\+\s*(\d+(?:\.\d+)?))?\s*$")


def parse_testo(testo: str, lingua: str = "it", bpb: float = 4.0) -> list[Frase]:
    """Il testo dell'agente -> frasi. Righe vuote, ``[Verse]`` e ``# commenti`` si saltano."""
    out = []
    for k, riga in enumerate(str(testo).splitlines(), 1):
        r = riga.strip()
        if not r or r.startswith("#") or re.fullmatch(r"\[[^\]]*\]", r):
            continue
        parti = [p.strip() for p in r.split("|")]
        bar = None
        m = _BAR.match(parti[0]) if len(parti) > 1 else None
        if m:
            bar = float(m.group(1)) + (float(m.group(2)) / bpb if m.group(2) else 0.0)
            parti = parti[1:]
        parole = parti[0] if parti else ""
        note = None
        if len(parti) > 1 and parti[1]:
            note = parse_note(parti[1])
        syl = sillaba_testo(parole, lingua)
        if not syl:
            raise CantoError(f"line {k}: no lyrics to sing in {riga!r}")
        out.append(Frase(riga=k, bar=bar, testo=parole, sillabe=syl, note=note))
    if not out:
        raise CantoError("nothing to sing: write one phrase per line, like '9 | Sot-to il cie-lo | E4:.5 E4 G4 A4:1'")
    return out


def _sinalefe_possibile(a: Sillaba, b: Sillaba) -> bool:
    return (a.fine_parola and b.inizio_parola and bool(a.fonemi) and bool(b.fonemi)
            and a.fonemi[-1] in VOCALI_FON and b.fonemi[0] in VOCALI_FON + ("j", "w"))


def adatta(sillabe: list[Sillaba], n_note: int) -> tuple[list[Sillaba], list[str]]:
    """Fa tornare il conto sillabe/note: sinalefi automatiche se le sillabe sono troppe,
    melisma sull'ultima se sono poche. Restituisce le sillabe e cosa ha fatto."""
    syl = [Sillaba(**s.__dict__) for s in sillabe]
    fatto = []
    serve = sum(1 + s.extra for s in syl)
    # sinalefi: prima fra sillabe atone, poi qualunque
    for solo_atone in (True, False):
        k = 0
        while serve > n_note and k < len(syl) - 1:
            a, b = syl[k], syl[k + 1]
            if _sinalefe_possibile(a, b) and (not solo_atone or not (a.accento and b.accento)):
                syl[k] = Sillaba(testo=f"{a.testo}_{b.testo}", fonemi=a.fonemi + b.fonemi,
                                 accento=a.accento or b.accento, extra=a.extra + b.extra,
                                 inizio_parola=a.inizio_parola, fine_parola=b.fine_parola)
                del syl[k + 1]
                serve -= 1
                fatto.append(f"sinalefe {syl[k].testo}")
            else:
                k += 1
    if serve < n_note and syl:
        syl[-1].extra += n_note - serve
        fatto.append(f"melisma on {syl[-1].testo!r} ({n_note - serve} more notes)")
    return syl, fatto


# --------------------------------------------------------------------------
# melodia automatica (quando l'agente scrive solo le parole)
# --------------------------------------------------------------------------


def componi(sillabe: list[Sillaba], span: float, accordi, scala: list[int], basso: int, alto: int,
            inizio: float, bpb: float = 4.0, alza: int = 0, seme: int = 0) -> list[NotaCanto]:
    """Una melodia cantabile per ``sillabe`` in ``span`` beat a partire dal beat assoluto
    ``inizio``: toniche sui tempi forti, note dell'accordo sugli accenti, gradi congiunti
    fra una e l'altra, un arco che sale e torna giu', l'ultima lunga su una nota stabile.
    ``accordi(beat)`` -> pitch class dell'accordo in quel punto (o None)."""
    rng = np.random.default_rng(seme)
    n = len(sillabe)
    if n == 0:
        return []
    respiro = min(1.0, span * 0.15)
    disp = max(0.25 * n, span - respiro)
    griglia = 0.5 if n * 0.5 <= disp - 0.5 else (0.25 if n * 0.25 <= disp else disp / n)
    dur = [griglia] * n
    extra = disp - griglia * n
    # l'ultima sillaba si allunga, poi le toniche, poi si parte dopo una pausa breve
    add = min(extra, max(0.0, 2.0 - griglia))
    dur[-1] += add
    extra -= add
    for k in [i for i, s in enumerate(sillabe[:-1]) if s.accento]:
        if extra < griglia - 1e-9:
            break
        dur[k] += griglia
        extra -= griglia
    attacco = min(extra, 1.0)
    # l'ultima non si trascina oltre tre beat: il resto e' respiro
    dur[-1] = min(dur[-1] + extra - attacco, max(3.0, griglia))
    centro = (basso + alto) / 2 + alza
    gamma = list(range(basso, alto + 1))
    in_scala = [x for x in gamma if x % 12 in scala] or gamma
    out: list[NotaCanto] = []
    t = attacco
    prec: int | None = None
    salita = 4 + 2 * rng.random()                # quanto sale l'arco della frase
    for k, s in enumerate(sillabe):
        p_rel = k / max(1, n - 1)
        bersaglio = centro - 2 + salita * math.sin(math.pi * min(1.0, p_rel * 1.1))
        forte = s.accento or (abs((inizio + t) % 1.0) < 1e-6 and dur[k] >= 0.5) or k == n - 1
        pcs = accordi(inizio + t) or []
        dell_accordo = [x for x in gamma if x % 12 in pcs] or in_scala
        if prec is None:
            p = min(dell_accordo, key=lambda x: abs(x - bersaglio))
        elif k == n - 1:
            # chiusa su fondamentale o terza dell'accordo, vicino a dove si e'
            stabili = [x for x in gamma if pcs and x % 12 in pcs[:2]] or dell_accordo
            p = min(stabili, key=lambda x: abs(x - prec) + 0.3 * abs(x - bersaglio))
        elif forte:
            vicini = [x for x in dell_accordo if 0 < abs(x - prec) <= 7] or dell_accordo
            p = min(vicini, key=lambda x: abs(x - bersaglio) + 0.25 * abs(x - prec))
        elif rng.random() < 0.25:
            p = prec                              # nota ribattuta, come nel parlato
        else:
            verso = 1 if bersaglio > prec + 0.5 else (-1 if bersaglio < prec - 0.5 else (1 if rng.random() < .5 else -1))
            passi = [x for x in in_scala if 1 <= (x - prec) * verso <= 2]
            p = passi[0] if passi else prec
        out.append(NotaCanto(int(p), dur[k], ""))
        prec = int(p)
        t += dur[k]
    if attacco > 0:
        out.insert(0, NotaCanto(None, attacco, ""))
    return out


def griglia_flow(n: int, span: float) -> float:
    """Il passo del flow per ``n`` sillabe in ``span`` beat: crome se c'e' spazio largo,
    semicrome (il rap), sestine se e' fitto, se no tutte uguali e stipate."""
    for g, quanto in ((0.5, 0.75), (0.25, 1.0), (1 / 6, 1.0)):
        if n <= int(span / g + 1e-6) * quanto:
            return g
    return span / max(1, n)


def flow(sillabe: list[Sillaba], span: float, inizio: float = 0.0, bpb: float = 4.0, pitch: int = 52
         ) -> tuple[list[NotaCanto], float]:
    """Il ritmo di una riga rappata, senza melodia: ogni sillaba su un passo della griglia
    (``griglia_flow``), le toniche sui tempi, l'ultima (la rima) su un tempo forte, niente buchi
    dentro una parola, la riga che parte presto nel suo spazio. ``inizio`` = beat assoluto della
    riga (i tempi forti si contano da li'). Restituisce le note (tutte ``pitch``, pause ``r``) e il
    passo usato."""
    unita: list[tuple[bool, bool]] = []          # (tonica, attaccata alla prima: stessa parola)
    for s in sillabe:
        unita.append((s.accento, not s.inizio_parola))
        unita.extend((False, True) for _ in range(s.extra))
    n = len(unita)
    if n == 0:
        return [], 0.25
    g = griglia_flow(n, span)
    S = max(n, int(span / g + 1e-6))

    def peso(p: int) -> float:
        t = (inizio + p * g) % bpb
        if abs(t) < 1e-6 or abs(t - bpb) < 1e-6:
            return 3.0
        f = t % 1.0
        if f < 1e-6 or f > 1 - 1e-6:
            return 2.0
        return 1.0 if abs(f - 0.5) < 1e-6 else 0.0

    pesi = [peso(p) for p in range(S)]
    MAXBUCO = 6
    NEG = -1e9
    # programmazione dinamica: best[i][p] = punteggio migliore con l'unita' i al passo p
    best = [[NEG] * S for _ in range(n)]
    da = [[-1] * S for _ in range(n)]

    # la rima: l'ultima tonica della riga (o l'ultima sillaba) su un tempo forte
    rima = max((i for i, u in enumerate(unita) if u[0]), default=n - 1)

    def merito(i: int, p: int) -> float:
        tonica = unita[i][0]
        v = pesi[p] * (1.0 if tonica else -0.4)
        if i == rima:
            v += 1.5 * pesi[p]
        return v

    for p in range(S - n + 1):
        best[0][p] = merito(0, p) - 0.25 * p
    for i in range(1, n):
        dentro = unita[i][1]
        for p in range(i, S - (n - 1 - i)):
            m = NEG
            for q in range(max(i - 1, p - 1 - MAXBUCO), p):
                if best[i - 1][q] <= NEG:
                    continue
                buco = p - q - 1
                v = best[i - 1][q] - buco * (1.5 if dentro else 0.4)
                if v > m:
                    m, da[i][p] = v, q
            if m > NEG:
                best[i][p] = m + merito(i, p)
    fine = max(range(S), key=lambda p: best[n - 1][p])
    if best[n - 1][fine] <= NEG:             # piu' sillabe che passi: tutte di fila
        pos = list(range(n))
    else:
        pos = [fine]
        for i in range(n - 1, 0, -1):
            pos.append(da[i][pos[-1]])
        pos.reverse()
    note: list[NotaCanto] = []
    t = 0.0
    for i, p in enumerate(pos):
        a = p * g
        if a > t + 1e-6:
            note.append(NotaCanto(None, round(a - t, 9), ""))
        prossimo = pos[i + 1] * g if i + 1 < n else span
        if i + 1 < n and unita[i + 1][1]:
            durata = prossimo - a                # dentro la parola: fino alla sillaba dopo
        else:
            durata = min(prossimo - a, max(g, 0.5 if i + 1 < n else 1.0))
        durata = max(min(g, span - a), durata)
        note.append(NotaCanto(int(pitch), round(durata, 9), ""))
        t = a + durata
    return note, g


# --------------------------------------------------------------------------
# frase -> note di una clip
# --------------------------------------------------------------------------


def note_clip(sillabe: list[Sillaba], note: list[NotaCanto]) -> tuple[list[dict], list[str]]:
    """Sillabe + note -> note della clip (beat relativi alla frase) con sillaba ed espressione."""
    vere = [x for x in note if x.pitch is not None]
    syl, fatto = adatta(sillabe, len(vere))
    coda = []
    for s in syl:
        coda.append(s)
        coda.extend([None] * s.extra)
    if len(coda) > len(vere):
        fatto.append(f"{len(coda) - len(vere)} syllables without a note (dropped)")
        coda = coda[:len(vere)]
    out, t, i = [], 0.0, 0
    for x in note:
        if x.pitch is None:
            t += x.length
            continue
        s = coda[i]
        i += 1
        vel = 96
        if s is not None:
            vel += 8 if s.accento else -4
        if "!" in x.segni:
            vel = 120
        elif "?" in x.segni:
            vel = 70
        expr = "".join(ch for ch in x.segni if ch in "v0/'")
        out.append({"pitch": x.pitch, "start": round(t, 4), "length": round(x.length, 4), "velocity": vel,
                    "lyric": s.testo if s is not None else "-", **({"expr": expr} if expr else {})})
        t += x.length
    return out, fatto


def controlla(note: list[dict], inizio: float, accordi, basso: int, alto: int, bpb: float = 4.0) -> list[str]:
    """Problemi brevi da dire all'agente: note fuori estensione, note lunghe fuori accordo sui tempi forti."""
    out = []
    fuori = [n for n in note if not basso <= n["pitch"] <= alto]
    if fuori:
        out.append(f"{len(fuori)} notes outside the voice range {theory.pitch_name(basso)}-{theory.pitch_name(alto)}")
    for n in note:
        b = inizio + n["start"]
        if n["length"] >= 1.0 and abs(b % 1.0) < 1e-6 and (b % bpb) in (0.0, bpb / 2):
            pcs = accordi(b)
            if pcs and n["pitch"] % 12 not in pcs:
                out.append(f"{theory.pitch_name(n['pitch'])} ({n['lyric']}) clashes with the chord at bar "
                           f"{int(b // bpb) + 1}")
    return out[:4]


# --------------------------------------------------------------------------
# partitura fonetica: tempi dei fonemi e curve
# --------------------------------------------------------------------------

# durate di base delle consonanti (s)
_DUR_C = {"p": .075, "t": .07, "k": .075, "b": .06, "d": .055, "g": .06, "ts": .09, "tS": .09, "dz": .08, "dZ": .08,
          "f": .085, "s": .095, "S": .095, "v": .06, "z": .07, "m": .065, "n": .06, "J": .075, "l": .055, "L": .075,
          "r": .035, "j": .045, "w": .045}

# formanti (Hz) di una voce maschile media, F1-F4
_FORM_V = {"a": (730, 1200, 2550, 3400), "e": (430, 2000, 2600, 3450), "E": (560, 1800, 2550, 3400),
           "i": (300, 2250, 2950, 3600), "o": (460, 850, 2500, 3350), "O": (580, 960, 2500, 3350),
           "u": (320, 750, 2400, 3300)}
_FORM_C = {"m": (280, 1100, 2400, 3300), "n": (280, 1500, 2500, 3400), "J": (280, 1900, 2700, 3400),
           "l": (360, 1300, 2700, 3400), "L": (300, 1900, 2700, 3500), "r": (480, 1350, 2400, 3300),
           "j": (290, 2200, 2950, 3600), "w": (320, 700, 2400, 3300), "v": (300, 1300, 2400, 3300),
           "z": (300, 1700, 2600, 3400), "b": (250, 1000, 2400, 3300), "d": (250, 1600, 2600, 3400),
           "g": (250, 1700, 2500, 3300), "dZ": (280, 1900, 2600, 3400), "dz": (280, 1700, 2600, 3400)}
_BANDE = (80.0, 100.0, 150.0, 220.0)

# quanto suona ogni fonema: ampiezza della voce, rumore (canale, ampiezza), occlusione
_VOCE_C = {"m": .32, "n": .3, "J": .3, "l": .5, "L": .45, "r": .5, "j": .6, "w": .55, "v": .28, "z": .25,
           "b": .07, "d": .07, "g": .07, "dZ": .12, "dz": .12}
_RUMORE_C = {"s": ("s", .55), "S": ("S", .5), "f": ("f", .3), "v": ("f", .12), "z": ("s", .25),
             "ts": ("s", .5), "tS": ("S", .5), "dz": ("s", .25), "dZ": ("S", .25)}
_SCOPPIO = {"p": "p", "b": "p", "t": "t", "d": "t", "k": "k", "g": "k", "ts": "t", "tS": "t", "dz": "t", "dZ": "t"}


@dataclass
class Evento:
    t0: float          # s, assoluti nella canzone
    t1: float
    pitch: float       # MIDI
    vel: int
    lyric: str
    expr: str = ""


def frasi(eventi: list[Evento], pausa: float = 0.3) -> list[list[Evento]]:
    """Note consecutive -> frasi: una pausa di ``pausa`` secondi o un respiro scritto le separa."""
    out: list[list[Evento]] = []
    for e in sorted(eventi, key=lambda x: x.t0):
        if out and e.t0 - out[-1][-1].t1 < pausa and "'" not in e.expr and e.lyric != "":
            out[-1].append(e)
        else:
            out.append([e])
    return out


def intonazione_rap(frase: list[Evento], par: dict, tt: np.ndarray) -> np.ndarray:
    """La curva (MIDI) di una frase detta a tempo invece che cantata: si parte dal registro di parlato
    della voce (``rap_pitch``, se no ``low``), la frase scende, la sillaba tonica sale, ogni sillaba
    cala un po' e la chiusa cade. ``rap_melody`` (0-1) dosa quanto seguire le note scritte: 0 parlato,
    1 cantato. Le sillabe restano dove sono sul beat: il flow lo decidono i tempi delle note."""
    rif = float(par.get("rap_pitch") or par.get("low", 48))
    mel = float(np.clip(float(par.get("rap_melody", 0.0)), 0.0, 1.0))
    centro = float(np.median([e.pitch for e in frase]))
    vel = float(np.median([e.vel for e in frase]))
    a, b = frase[0].t0, frase[-1].t1
    f = rif + 2.0 - 4.0 * np.clip((tt - a) / max(b - a, 0.2), 0.0, 1.0)      # la frase scende
    for i, e in enumerate(frase):
        m = (tt >= e.t0 - 0.03) & (tt < e.t1)
        rel = np.clip((tt[m] - e.t0) / max(e.t1 - e.t0, 0.05), 0.0, 1.0)
        f[m] += mel * (e.pitch - centro) - 0.8 * rel                      # ogni sillaba cala
        if "!" in e.expr or (e.vel > vel and "?" not in e.expr):
            f[m] += 2.5 * np.sin(np.pi * np.clip(rel * 1.3, 0.0, 1.0))      # la tonica sale
        if "?" in e.expr:
            f[m] -= 1.0
        if i == len(frase) - 1:
            f[m] -= 4.0 * rel ** 1.5                                     # la chiusa cade
    return _lisci(f, max(1, int(0.03 / FRAME)))


def partitura(frase: list[Evento], par: dict, lingua: str = "it", respiro_prima: bool = False) -> dict:
    """Una frase -> partitura fonetica pronta per un motore.

    ``fonemi`` = [(fonema, inizio_s, fine_s)] relativi a ``t0``; ``f0`` (MIDI) ed ``energia``
    (dB) sono curve a passo ``FRAME``. Le consonanti iniziali cadono *prima* della nota, cosi'
    la vocale parte sul battito; le melisme tengono la vocale e cambiano solo la nota."""
    k_cons = float(par.get("consonants", 1.0))
    respiro_prima = respiro_prima or "'" in frase[0].expr
    # spazio prima della frase: le consonanti iniziali, e il respiro se c'e'
    t0 = frase[0].t0 - (0.6 if respiro_prima else 0.35)
    t_fine = frase[-1].t1 + 0.25
    # sillabe: gruppi di note (la prima con il testo, le "-" la continuano)
    gruppi: list[tuple[str, list[Evento]]] = []
    for e in frase:
        if e.lyric == "-" and gruppi:
            gruppi[-1][1].append(e)
        else:
            gruppi.append((e.lyric or "a", [e]))
    syl = []
    for testo, ev in gruppi:
        f = fonemi_sillaba(testo, lingua) or ["a"]
        iv = [i for i, ph in enumerate(f) if ph in VOCALI_FON]
        if not iv:
            f = f + ["a"]
            iv = [len(f) - 1]
        syl.append({"on": f[:iv[0]], "nuc": f[iv[0]:iv[-1] + 1], "coda": f[iv[-1] + 1:],
                    "a": ev[0].t0, "b": ev[-1].t1})
    # attacchi: le consonanti iniziali prendono tempo dalla vocale prima (al massimo meta')
    for k, s in enumerate(syl):
        d = sum(_DUR_C.get(ph, .06) for ph in s["on"]) * k_cons
        limite = s["a"] - (0.3 if k == 0 else 0.5 * (s["a"] - syl[k - 1]["a"]))
        fattore = min(1.0, (s["a"] - limite) / d) if d > 0 else 1.0
        s["on_dur"] = [_DUR_C.get(ph, .06) * k_cons * fattore for ph in s["on"]]
        s["on_t"] = s["a"] - sum(s["on_dur"])
    fon: list[tuple[str, float, float]] = []
    for k, s in enumerate(syl):
        fine = syl[k + 1]["on_t"] if k + 1 < len(syl) else s["b"]
        # una nota staccata dalla seguente finisce prima: la vocale non riempie la pausa
        fine = min(fine, s["b"] + 0.02) if k + 1 < len(syl) else fine
        dc = [_DUR_C.get(ph, .06) * k_cons for ph in s["coda"]]
        lun = max(0.04, fine - s["a"])
        if sum(dc) > 0.35 * lun:
            dc = [x * 0.35 * lun / sum(dc) for x in dc]
        t = s["on_t"]
        for ph, d in zip(s["on"], s["on_dur"]):
            fon.append((ph, t - t0, t + d - t0))
            t += d
        fine_v = max(t + 0.03, fine - sum(dc))
        nuc = s["nuc"]
        # dittonghi discendenti (mai, poi): la vocale piena per 3/4, l'ultima alla fine
        pesi = [3.0] + [1.0] * (len(nuc) - 1)
        tot = sum(pesi)
        for ph, w in zip(nuc, pesi):
            d = (fine_v - t) * w / tot
            fon.append((ph, t - t0, t + d - t0))
            t += d
        for ph, d in zip(s["coda"], dc):
            fon.append((ph, t - t0, t + d - t0))
            t += d
    n = math.ceil((t_fine - t0) / FRAME) + 1
    tt = t0 + np.arange(n) * FRAME
    # intonazione: gradini sulle note (le consonanti prendono la nota che arriva), poi lisciati
    f0 = np.full(n, frase[0].pitch)
    for e in frase:
        f0[tt >= e.t0 - 0.03] = e.pitch
    porta = max(FRAME, float(par.get("portamento", 0.08)))
    w = max(1, int(porta / FRAME))
    if w > 1:
        ker = np.hanning(w + 2)[1:-1]
        ker /= ker.sum()
        f0 = np.convolve(np.pad(f0, (w, w), mode="edge"), ker, mode="same")[w:-w]
    cents = np.zeros(n)
    prof = float(par.get("vibrato", 25.0))
    rate = float(par.get("vibrato_rate", 5.5))
    ritardo = float(par.get("vibrato_delay", 0.25))
    rng = np.random.default_rng(int(hashlib.blake2b(json.dumps([e.__dict__ for e in frase], default=str).encode(),
                                                    digest_size=4).hexdigest(), 16))
    for i, e in enumerate(frase):
        m = (tt >= e.t0) & (tt < e.t1)
        rel = tt[m] - e.t0
        dur = e.t1 - e.t0
        if "/" in e.expr:
            cents[m] += -250 * np.clip(1 - rel / 0.18, 0, 1) ** 2
        elif i == 0 or e.t0 - frase[i - 1].t1 > 0.05:
            cents[m] += -35 * np.clip(1 - rel / 0.07, 0, 1)
        if "0" not in e.expr and (dur > 0.45 or "v" in e.expr) and prof > 0:
            d = prof * (1.35 if "v" in e.expr else 1.0)
            rit = min(ritardo, 0.4 * dur)
            env = np.clip((rel - rit) / 0.3, 0, 1) * np.clip((dur - rel) / 0.05, 0, 1)
            fase = rng.uniform(0, 2 * np.pi)
            cents[m] += d * env * np.sin(2 * np.pi * rate * (1 + 0.04 * np.sin(rel * 1.3)) * rel + fase)
    deriva = np.convolve(rng.normal(0, 1, n + 40), np.hanning(40) / np.hanning(40).sum(), mode="same")[20:20 + n]
    f0 = f0 + (cents + 6 * deriva / (np.abs(deriva).max() + 1e-9)) / 100.0
    if str(par.get("style", "sing")) == "rap":
        f0 = intonazione_rap(frase, par, tt)
    # energia (dB): velocity della nota, accenti, fine frase che cala
    en = np.full(n, -60.0)
    for e in frase:
        m = (tt >= e.t0 - 0.12) & (tt < e.t1 + 0.02)
        en[m] = np.maximum(en[m], (e.vel - 96) * 0.18)
        if e.vel >= 115:
            b = (tt >= e.t0) & (tt < e.t0 + 0.08)
            en[b] += 2.5
    en = np.where(tt > frase[-1].t1 - 0.12, en - np.clip((tt - (frase[-1].t1 - 0.12)) / 0.12, 0, 1) * 8, en)
    return {"t0": t0, "frame": FRAME, "fonemi": fon, "f0": f0, "energia": en, "respiro": respiro_prima,
            "inizio_voce": frase[0].t0 - t0,
            # le note (altezza MIDI, inizio s, fine s): i modelli di durata e intonazione del voicebank
            "note": [(int(e.pitch), e.t0 - t0, e.t1 - t0) for e in frase]}


# --------------------------------------------------------------------------
# motore "guide": sintesi a formanti, armonica per armonica
# --------------------------------------------------------------------------


def _rumore(n: int, seme: int, sr: int) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seme)
    x = rng.standard_normal(n)
    nyq = sr / 2

    def banda(lo, hi, ordine=2):
        sos = butter(ordine, [lo / nyq, min(hi, nyq * 0.95) / nyq], btype="band", output="sos")
        y = sosfilt(sos, x)
        return y / (np.sqrt(np.mean(y ** 2)) + 1e-12)

    return {"s": banda(4200, 10000), "S": banda(1900, 6500), "f": banda(900, 8000), "h": banda(500, 5000),
            "t": banda(3000, 7000), "k": banda(1300, 3600), "p": banda(300, 2600)}


def _lisci(x: np.ndarray, w: int) -> np.ndarray:
    if w <= 1:
        return x
    k = np.hanning(w + 2)[1:-1]
    k /= k.sum()
    return np.convolve(np.pad(x, (w, w), mode="edge"), k, mode="same")[w:-w]


def motore_guida(pt: dict, par: dict, sr: int, seme: int = 0) -> np.ndarray:
    """Partitura -> audio mono: sorgente armonica con il tilt della glottide, inviluppo di 4
    formanti in cascata (interpolate fra un fonema e l'altro), rumori filtrati per le
    consonanti, aspirazione. Grezzo ma leggibile: e' la guida, non la voce finale."""
    f0m = pt["f0"]
    n = len(f0m)
    sposta = 2.0 ** (float(par.get("gender", 0.0)) * 0.13)
    luce = float(np.clip(par.get("brightness", 0.5), 0, 1))
    soffio = float(np.clip(par.get("breath", 0.15), 0, 1))
    tt = np.arange(n) * FRAME
    F = np.zeros((n, 4))
    F[:] = _FORM_V["a"]
    av = np.zeros(n)             # ampiezza della voce
    rum = {c: np.zeros(n) for c in ("s", "S", "f", "h", "t", "k", "p")}
    for ph, a, b in pt["fonemi"]:
        m = (tt >= a) & (tt < b)
        if not m.any():
            continue
        if ph in _FORM_V:
            F[m] = _FORM_V[ph]
            av[m] = 1.0
            continue
        if ph in _FORM_C:
            F[m] = _FORM_C[ph]
        av[m] = _VOCE_C.get(ph, 0.0)
        if ph in _RUMORE_C:
            canale, amp = _RUMORE_C[ph]
            if ph in _SCOPPIO:       # affricate: occlusione e poi fruscio
                mm = m & (tt >= a + (b - a) * 0.4)
                rum[canale][mm] = amp
            else:
                rum[canale][m] = amp
        if ph in _SCOPPIO:           # scoppio alla fine dell'occlusione
            canale = _SCOPPIO[ph]
            mb = (tt >= b - 0.018) & (tt < b + 0.004)
            rum[canale][mb] = np.maximum(rum[canale][mb], 0.45 if ph in "ptk" else 0.25)
            if ph in ("p", "t", "k"):
                ma = (tt >= b) & (tt < b + 0.025)
                rum["h"][ma] = np.maximum(rum["h"][ma], 0.12)
    if pt.get("respiro"):
        a = pt["inizio_voce"] - 0.3
        m = (tt >= max(0.0, a)) & (tt < pt["inizio_voce"] - 0.06)
        rum["h"][m] = np.maximum(rum["h"][m], 0.06 * np.sin(np.linspace(0, np.pi, int(m.sum()))))
    # coarticolazione: formanti e ampiezze scivolano fra un fonema e l'altro
    for j in range(4):
        F[:, j] = _lisci(F[:, j], 7) * sposta
    av = _lisci(av, 3)
    for c, curva in rum.items():
        rum[c] = _lisci(curva, 2)
    g = 10.0 ** (pt["energia"] / 20.0)
    av = av * g
    hz = synth.midi_hz(0) * 2.0 ** (f0m / 12.0)
    # ampiezze delle armoniche a passo di frame
    K = int(min(60, 5500 // max(60.0, float(hz.min()))))
    k = np.arange(1, K + 1)
    f = hz[:, None] * k[None, :]
    H = np.ones_like(f)
    for j in range(4):
        Fj = F[:, j:j + 1]
        Bj = _BANDE[j]
        H *= Fj ** 2 / np.sqrt((Fj ** 2 - f ** 2) ** 2 + (f * Bj) ** 2)
    H *= k[None, :] ** -(1.25 - 0.5 * luce)
    H[f > min(6000.0, sr * 0.45)] = 0.0
    H *= av[:, None]
    # campioni
    ns = int(n * FRAME * sr)
    pos = np.arange(ns) / (FRAME * sr)
    i0 = np.minimum(pos.astype(int), n - 2)
    fr = (pos - i0)[:, None]
    hz_s = np.interp(pos, np.arange(n), hz)
    fase = 2 * np.pi * np.cumsum(hz_s) / sr
    y = np.zeros(ns)
    passo = 8192
    for a in range(0, ns, passo):
        b = min(ns, a + passo)
        A = H[i0[a:b]] * (1 - fr[a:b]) + H[i0[a:b] + 1] * fr[a:b]
        y[a:b] = (A * np.sin(fase[a:b, None] * k[None, :])).sum(axis=1)
    noise = _rumore(ns, seme, sr)
    for c, curva in rum.items():
        cs = np.interp(pos, np.arange(n), curva * (g if c != "h" else 1.0))
        y += noise[c] * cs * 0.05
    # aspirazione della voce
    y += noise["h"] * np.interp(pos, np.arange(n), av) * soffio * 0.02
    return y * 0.06


MOTORI = {"guide": motore_guida, "diffsinger": diffsinger.motore}


# --------------------------------------------------------------------------
# render: clip -> audio
# --------------------------------------------------------------------------

_CACHE: dict[str, np.ndarray] = {}
_CACHE_MAX = 300_000_000
ERRORI: list[str] = []      # gli ultimi errori del motore (le frasi cantate dalla guida al loro posto)

# Le frasi si calcolano una volta sola anche con piu' thread (riproduzione, pre-render, export):
# chi trova una frase gia' in lavorazione aspetta quella invece di rifarla.
_LOCK = threading.RLock()
_IN_CORSO: dict[str, threading.Event] = {}


def _cache(k: str, fare) -> np.ndarray:
    while True:
        with _LOCK:
            v = _CACHE.pop(k, None)
            if v is not None:
                _CACHE[k] = v                # in fondo: usata di recente
                return v
            ev = _IN_CORSO.get(k)
            mia = ev is None
            if mia:
                ev = _IN_CORSO[k] = threading.Event()
                _CODA.pop(k, None)           # la fa chi la chiede adesso: in coda non serve piu'
        if not mia:
            ev.wait()                        # se chi la faceva e' fallito, si riprova da qui
            continue
        try:
            v = fare()
            with _LOCK:
                peso = sum(x.nbytes for x in _CACHE.values())
                while _CACHE and peso + v.nbytes > _CACHE_MAX:
                    peso -= _CACHE.pop(next(iter(_CACHE))).nbytes
                _CACHE[k] = v
            return v
        finally:
            with _LOCK:
                _IN_CORSO.pop(k, None)
            ev.set()


# --------------------------------------------------------------------------
# motori lenti in background (come il Live Rendering di Synthesizer V)
# --------------------------------------------------------------------------
# Un motore neurale (DiffSinger) ci mette ~1 s per 5 s di canto, 10+ s al primo avvio: la
# riproduzione non lo aspetta mai. Una frase non ancora pronta suona con la guida, e la frase
# vera entra in una coda che un thread svuota partendo dal cursore; quando e' pronta, chi
# ascolta (``AVVISI``) rifa' il pezzo. Export, analisi e test aspettano il motore (``attesa``).

ASINCRONI = {"diffsinger"}
_MARGINE_S = 1.0           # quanto prima/dopo le note puo' suonare una frase (respiro 0.6 s, coda 0.25 s)
_CODA: dict[str, tuple[float, float, object]] = {}   # chiave -> (inizio s, fine s, fare)
_SVEGLIA = threading.Event()
_TL = threading.local()
_STATO = {"cursore": 0.0, "thread": None, "fatte": 0}
AVVISI: list = []           # f(t0, t1, coda_vuota) quando il motore lento ha finito una frase


class _Anteprima:
    def __init__(self, solo_coda: bool = False) -> None:
        self.mancanti = 0
        self.solo_coda = solo_coda      # il pre-render: le frasi non pronte vanno in coda e basta


@contextlib.contextmanager
def senza_attesa(cursore: float | None = None, solo_coda: bool = False):
    """Nel blocco, le frasi dei motori lenti non pronte cantano con la guida e vanno in coda.
    ``cursore`` (secondi): da dove si sta ascoltando, la coda parte da li'. ``solo_coda``: al
    posto della guida silenzio (chi chiede butta via il risultato, come il pre-render)."""
    if cursore is not None:
        _STATO["cursore"] = float(cursore)
    prima = getattr(_TL, "anteprima", None)
    a = _TL.anteprima = _Anteprima(solo_coda)
    try:
        yield a
    finally:
        _TL.anteprima = prima
        if prima is not None:
            prima.mancanti += a.mancanti


def mancanti() -> int:
    """Frasi cantate dalla guida al posto del motore vero, nel blocco ``senza_attesa`` corrente."""
    a = getattr(_TL, "anteprima", None)
    return a.mancanti if a is not None else 0


def stato_coda() -> dict:
    with _LOCK:
        return {"pending": len(_CODA) + len(_IN_CORSO), "done": _STATO["fatte"]}


def _accoda(k: str, t0: float, t1: float, fare) -> None:
    with _LOCK:
        if k in _CACHE or k in _IN_CORSO:
            return
        _CODA[k] = (t0, t1, fare)
        th = _STATO["thread"]
        if th is None or not th.is_alive():
            th = _STATO["thread"] = threading.Thread(target=_lavora, daemon=True, name="medit-voce")
            th.start()
    _SVEGLIA.set()


def _prossima() -> tuple[str, tuple] | None:
    with _LOCK:
        if not _CODA:
            _SVEGLIA.clear()
            return None
        c = _STATO["cursore"]
        # prima quello che sta per suonare (dal cursore in avanti), poi quello rimasto indietro
        k = min(_CODA, key=lambda x: (0, _CODA[x][0]) if _CODA[x][1] >= c - 0.5 else (1, -_CODA[x][0]))
        return k, _CODA.pop(k)


def _lavora() -> None:
    while True:
        if not _SVEGLIA.wait(30.0):
            with _LOCK:
                if not _CODA:                # niente da fare da un po': il thread si chiude
                    _STATO["thread"] = None
                    return
            continue
        job = _prossima()
        if job is None:
            continue
        k, (t0, t1, fare) = job
        try:
            _cache(k, fare)
        except Exception as exc:  # noqa: BLE001 - la coda non si ferma per una frase
            ERRORI.append(str(exc))
            del ERRORI[:-5]
            continue
        with _LOCK:
            _STATO["fatte"] += 1
            vuota = not _CODA
        for f in list(AVVISI):
            with contextlib.suppress(Exception):
                f(t0, t1, vuota)


def attendi_coda(timeout: float = 30.0) -> bool:
    """Aspetta che la coda dei motori lenti sia vuota (per i test)."""
    fine = time.monotonic() + timeout
    while time.monotonic() < fine:
        with _LOCK:
            if not _CODA and not _IN_CORSO:
                return True
        time.sleep(0.01)
    return False


def svuota_coda() -> None:
    with _LOCK:
        _CODA.clear()


def motore(par: dict) -> tuple[str, object]:
    """Il motore della traccia; se non c'e' (non installato) si canta con la guida."""
    nome = str(par.get("engine") or "auto")
    if nome == "auto":
        nome = "diffsinger" if diffsinger.stato()["ok"] else "guide"
    if nome == "diffsinger" and not diffsinger.stato()["ok"]:
        return "guide", motore_guida
    return (nome, MOTORI[nome]) if nome in MOTORI else ("guide", motore_guida)


def render_eventi(eventi: list[Evento], par: dict, sr: int, n: int, start: int = 0, seme: int = 0) -> np.ndarray:
    """Eventi (secondi assoluti) -> (2, n) dal campione ``start``. Ogni frase si calcola una
    volta e resta in cache: cambiare una nota rifa' solo la sua frase."""
    p = synth.merged("voice", par)
    nome, fn = motore(p)
    lingua = str(p.get("language") or "it")
    gain = 10.0 ** (float(p.get("gain_db", 0.0)) / 20.0)
    out = np.zeros(n)
    trasp = float(p.get("transpose", 0.0))
    prec_fine = -1e9
    anteprima = getattr(_TL, "anteprima", None)
    lento = anteprima is not None and nome in ASINCRONI
    for fr in frasi(eventi):
        fr = [Evento(e.t0, e.t1, e.pitch + trasp, e.vel, e.lyric, e.expr) for e in fr]
        respiro = float(p.get("breaths", 0.5)) > 0 and fr[0].t0 - prec_fine > 0.6
        prec_fine = fr[-1].t1
        # fuori dal tratto chiesto: la frase non si calcola (prima si cantava tutta la clip a
        # ogni pezzo). Il suono va da t0 - 0.6 s (respiro) a t1 + 0.25 s: margine largo.
        if (fr[0].t0 - _MARGINE_S) * sr >= start + n or (fr[-1].t1 + _MARGINE_S) * sr <= start:
            continue

        def chiave(motore_nome, fr=fr, respiro=respiro):
            return hashlib.sha1(json.dumps([motore_nome, sr, lingua, seme, respiro, sorted(p.items()),
                                            [e.__dict__ for e in fr]], sort_keys=True, default=str).encode()).hexdigest()

        def fare(fr=fr, respiro=respiro, fn=fn):
            # in cache: [inizio in secondi, campioni...]
            pt = partitura(fr, p, lingua, respiro)
            try:
                y = np.asarray(fn(pt, p, sr, seme), dtype=np.float64).ravel()
            except diffsinger.SingerError as exc:
                # la riproduzione non si ferma: questa frase la canta la guida, e si dice perche'
                ERRORI.append(str(exc))
                del ERRORI[:-5]
                y = motore_guida(pt, p, sr, seme)
            return np.concatenate([[pt["t0"]], y])

        k = chiave(nome)
        if lento:
            with _LOCK:
                dati = _CACHE.get(k)
            if dati is None:
                # non ancora pronta: in coda per il motore vero, intanto canta la guida
                _accoda(k, fr[0].t0, fr[-1].t1, fare)
                anteprima.mancanti += 1
                if anteprima.solo_coda:
                    continue
                dati = _cache(chiave("guide"), lambda fare=fare: fare(fn=motore_guida))
        else:
            dati = _cache(k, fare)
        if dati.size < 2:
            continue
        t_inizio, y = float(dati[0]), dati[1:]
        s0 = round(t_inizio * sr) - start
        a, b = max(0, s0), min(n, s0 + len(y))
        if b > a:
            out[a:b] += y[a - s0:b - s0] * gain
    return np.stack([out, out]).astype(np.float32)


def eventi_clip(project, clip, sr: int) -> list[Evento]:
    """Le note di una clip ``voice`` in secondi assoluti (la trasposizione della clip compresa)."""
    if clip.muted or not clip.notes or clip.length <= 0:
        return []
    out = []
    for nt in sorted(clip.notes, key=lambda x: x.start):
        if nt.start >= clip.length - 1e-9 or nt.start < 0:
            continue
        b0 = clip.start + nt.start
        b1 = clip.start + min(nt.start + nt.length, clip.length)
        out.append(Evento(project.beat_to_s(b0), project.beat_to_s(b1), float(nt.pitch + clip.transpose),
                          int(nt.velocity), nt.lyric or "a", nt.expr or ""))
    return out


def render_clip(project, clip, par: dict, n: int, sr: int, seme: int = 0, start: int = 0) -> np.ndarray:
    return render_eventi(eventi_clip(project, clip, sr), par, sr, n, start, seme)


def render_note_semplici(par: dict, notes: list[tuple[int, int, float, int]], length: int, sr: int,
                         seed: int = 0, start: int = 0) -> np.ndarray:
    """Note senza sillaba (anteprima di una nota, test dei suoni): cantate su "a"."""
    ev = [Evento(s0 / sr, (s0 + d) / sr, float(p), int(v), "a") for s0, d, p, v in notes]
    return render_eventi(ev, par, sr, length, start, seed)
