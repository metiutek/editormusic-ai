"""Leggere gli strumenti campionati in formato SFZ (testo): regioni, eredita', #include, #define.

Un file SFZ dice quale registrazione suona a quale altezza, intensita' e articolazione. Qui si
trasforma in una lista di ``dict`` (uno per ``<region>``) con gli opcode gia' ereditati da
``<global>``, ``<master>`` e ``<group>``; chi suona e' ``campioni.py``.
Riferimento: https://sfzformat.com
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Callable

LIVELLI = ("global", "master", "group", "region")
_COMMENTI = re.compile(r"/\*.*?\*/", re.S)
_TESTA = re.compile(r"<(\w+)>")
# un valore arriva fino al prossimo opcode: i nomi dei file possono avere spazi
_OPCODE = re.compile(r"([A-Za-z_][\w$]*)=(.*?)(?=\s+[A-Za-z_][\w$]*=|\s*$)")
_NOTA = re.compile(r"^([a-gA-G])([#b]?)(-?\d+)$")
_PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_MAX_INCLUDE = 2000


class SfzError(ValueError):
    pass


def nota(v: str | int | float, default: int = 60) -> int:
    """``60``, ``c4``, ``f#3``: il do centrale e' c4 = 60. ``-1`` = nessuna nota."""
    try:
        return int(float(v))
    except (TypeError, ValueError):
        pass
    m = _NOTA.match(str(v).strip())
    if not m:
        return default
    return _PC[m[1].lower()] + {"#": 1, "b": -1, "": 0}[m[2]] + 12 * (int(m[3]) + 1)


def percorso(base: str, rel: str) -> str:
    """``rel`` (anche con ``\\`` e ``..``) dentro la cartella ``base``: mai fuori dalla radice."""
    rel = rel.strip().replace("\\", "/")
    if re.match(r"^(/|[A-Za-z]:)", rel):
        raise SfzError(f"absolute path in the instrument: {rel}")
    out: list[str] = []
    for x in [*PurePosixPath(base).parts, *rel.split("/")]:
        if x in ("", "."):
            continue
        if x == "..":
            if not out:
                raise SfzError(f"path outside the instrument folder: {rel}")
            out.pop()
        else:
            out.append(x)
    return "/".join(out)


def _espandi(testo: str, define: dict[str, str]) -> str:
    # i nomi piu' lunghi prima: $KICKX non deve diventare $KICK + X
    if "$" in testo:
        for k in sorted(define, key=len, reverse=True):
            testo = testo.replace(k, define[k])
    return testo


def leggi(nome: str, apri: Callable[[str], str], default_path: str = "") -> dict:
    """``apri(percorso)`` restituisce il testo di un file della libreria; i percorsi sono relativi
    alla radice, con ``/``. -> ``{"regions": [...], "control": {...}, "files": [...]}``."""
    define: dict[str, str] = {}
    radice = str(PurePosixPath(nome).parent)
    stato: dict[str, dict] = {k: {} for k in LIVELLI}
    controllo: dict[str, str] = {"default_path": default_path} if default_path else {}
    curve: dict[int, dict[int, float]] = {}
    regioni: list[dict] = []
    aperti: list[str] = []
    attuale = [None]          # intestazione corrente
    curva: dict[int, float] = {}

    def chiudi() -> None:
        if attuale[0] == "region":
            r = {**stato["global"], **stato["master"], **stato["group"], **stato["region"]}
            if r.get("sample"):
                r["_path"] = r["sample"] if r["sample"].startswith("*") else \
                    percorso(radice, controllo.get("default_path", "") + r["sample"])
                regioni.append(r)
        attuale[:] = [None]

    def intesta(k: str) -> None:
        chiudi()
        attuale[0] = k
        if k == "curve":
            curva.clear()
        if k in LIVELLI:
            for x in LIVELLI[LIVELLI.index(k):]:
                stato[x] = {}

    def file(p: str, prof: int = 0) -> None:
        if prof > 20 or len(aperti) >= _MAX_INCLUDE:
            raise SfzError("too many nested #include")
        aperti.append(p)
        for riga in _COMMENTI.sub(" ", apri(p)).splitlines():
            riga = riga.split("//")[0].strip()
            if not riga:
                continue
            # piu' direttive possono stare sulla stessa riga
            while (m := re.match(r"#define\s+(\$\w+)\s+(\S+)\s*", riga)):
                define[m[1]] = _espandi(m[2], {k: v for k, v in define.items() if k != m[1]})
                riga = riga[m.end():]
            if (m := re.match(r'#include\s+"([^"]+)"', riga)):
                file(percorso(radice, _espandi(m[1], define)), prof + 1)
                riga = riga[m.end():].strip()
            riga = _espandi(riga, define)
            pezzi = _TESTA.split(riga)
            _opcode(pezzi[0])
            for k, corpo in zip(pezzi[1::2], pezzi[2::2]):
                intesta(k.lower())
                _opcode(corpo)

    def _opcode(testo: str) -> None:
        for k, v in _OPCODE.findall(testo):
            k, v = k.lower(), v.strip()
            if attuale[0] == "control":
                controllo[k] = v
            elif attuale[0] == "curve":
                if k == "curve_index":
                    curve[int(v)] = dict(curva)
                    curva.clear()
                    attuale.append(int(v))
                elif re.match(r"^v\d+$", k):
                    (curve[attuale[1]] if len(attuale) > 1 else curva)[int(k[1:])] = float(v)
            elif attuale[0] in LIVELLI:
                d = stato[attuale[0]]
                if k == "key":         # scorciatoia per tre opcode
                    d.update(lokey=v, hikey=v, pitch_keycenter=v)
                else:
                    d[k] = v

    file(nome)
    chiudi()
    files = sorted({r["_path"] for r in regioni if not r["_path"].startswith("*")})
    return {"regions": regioni, "control": controllo, "curves": curve, "files": files, "texts": aperti}


def leggi_file(path: str | Path, radice: str | Path, default_path: str = "") -> dict:
    """Come ``leggi`` da una cartella su disco."""
    radice = Path(radice)
    return leggi(Path(path).relative_to(radice).as_posix() if Path(path).is_absolute() else str(path),
                 lambda p: (radice / p).read_text(encoding="utf-8", errors="replace"), default_path)
