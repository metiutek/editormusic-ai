"""Raccolte: tante canzoni sotto un tetto, con una descrizione e una memoria comuni.

Una raccolta e' una cartella per qualunque gruppo di canzoni che hanno qualcosa in
comune: un album o un EP, un artista o una band, i beat per un cliente, le colonne
sonore di un gioco, le cover. Dentro::

    <raccolta>/
      raccolta.json          nome e descrizione
      MEMORIA.md             memoria della raccolta, stesso formato di memoria.py
      <canzone>/<canzone>.json  una canzone per cartella, con chat, versioni e asset accanto

Una canzone fa parte della raccolta se il suo file sta dentro la cartella: si risale
dalle cartelle che la contengono fino a ``raccolta.json``. Niente indice da tenere
allineato: spostare una canzone dentro o fuori basta, e trasformare in raccolta una
cartella che ha gia' delle canzoni le adotta tutte.

La descrizione e la memoria arrivano all'assistente della chat e all'agente MCP con
ogni canzone della raccolta: il "di che cosa si tratta" (genere, tempi, suoni, voce,
riferimenti) non si ripete a ogni brano.

``~/.medit/raccolte.json`` ricorda solo quali cartelle sono raccolte, per elencarle
nella schermata iniziale; quelle sparite si saltano.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from . import memoria

FILE = "raccolta.json"
MEMORIA = "MEMORIA.md"
# fin dove si risale per trovare la raccolta di una canzone: <raccolta>/<canzone>/<canzone>.json
# e' a due livelli, qualche sottocartella in piu' e' organizzazione di chi la usa
RISALITA = 5
# quanto in profondita' cercare le canzoni nella cartella, e quante al massimo
PROFONDITA = 3
MAX_CANZONI = 500
MAX_JSON = 30 * 1024 * 1024        # oltre, non e' una canzone di medit

_INTESTAZIONE = """# Collection memory

What holds for every song in this collection: genre, tempo and key, sounds and
chains, vocals, references, choices already made, mistakes not to repeat. The
assistant and the agent write it (`remember` with scope="collection"); you can
edit it by hand: one entry per line under its heading.
"""

_lock = threading.Lock()


class RaccoltaError(ValueError):
    """Richiesta impossibile su una raccolta: il testo va a chi l'ha fatta."""


def _home() -> Path:
    return Path(os.environ.get("MEDIT_HOME") or (Path.home() / ".medit"))


def cartella_musica() -> Path:
    """Dove proporre canzoni e raccolte nuove: la cartella Musica dell'utente se c'e'."""
    if env := os.environ.get("MEDIT_MUSICA"):
        return Path(env)
    home = Path.home()
    for nome in ("Music", "Musica", "Musique"):
        if (home / nome).is_dir():
            return home / nome
    return home


def nome_file(nome: str) -> str:
    """Un nome che va bene come file e cartella su ogni sistema."""
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", " ".join((nome or "").split())).strip(" .-")
    return n[:80] or "untitled"


# --------------------------------------------------------------------------
# registro delle raccolte
# --------------------------------------------------------------------------


def _registro() -> Path:
    return _home() / "raccolte.json"


def _letti() -> list[str]:
    try:
        voci = json.loads(_registro().read_text(encoding="utf-8"))
        return [str(v) for v in voci if isinstance(v, str)]
    except (OSError, ValueError):
        return []


def _salva_registro(voci: list[str]) -> None:
    f = _registro()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"~{f.name}")
    tmp.write_text(json.dumps(voci, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def _registra(cartella: Path) -> None:
    with _lock:
        voci = [v for v in _letti() if Path(v) != cartella]
        _salva_registro([str(cartella), *voci])


def dimentica_raccolta(cartella: str) -> dict:
    """Toglie la raccolta dall'elenco: la cartella e le canzoni restano dove sono."""
    c = Path(cartella).expanduser().resolve()
    with _lock:
        voci = _letti()
        restano = [v for v in voci if Path(v).resolve() != c]
        _salva_registro(restano)
    return {"tolta": len(restano) != len(voci), "path": str(c)}


# --------------------------------------------------------------------------
# riconoscere raccolte e canzoni
# --------------------------------------------------------------------------


def _e_raccolta(cartella: Path) -> bool:
    return (cartella / FILE).is_file()


_LETTE: dict[tuple, dict | None] = {}


def e_canzone(f: Path) -> dict | None:
    """Le informazioni di ``f`` se e' una canzone di medit, altrimenti None. In cache
    per data di modifica: sfogliare una cartella non rilegge i file che non cambiano."""
    nome = f.name.lower()
    if f.suffix.lower() != ".json" or nome.endswith(".chat.json") or nome == FILE or nome.startswith("~"):
        return None
    if f.parent.name.lower().endswith(".versions"):
        return None
    try:
        st = f.stat()
    except OSError:
        return None
    if st.st_size > MAX_JSON:
        return None
    k = (str(f), st.st_mtime_ns, st.st_size)
    if k in _LETTE:
        return _LETTE[k]
    info = None
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("tracks"), list):
            info = {"name": d.get("name") or f.stem, "bpm": d.get("bpm"), "key": d.get("key"),
                    "mode": d.get("mode"), "tracks": len(d["tracks"])}
    except (OSError, ValueError):
        info = None
    if len(_LETTE) > 2000:
        _LETTE.clear()
    _LETTE[k] = info
    return info


def di_progetto(path: str | None) -> Path | None:
    """La raccolta che contiene la canzone ``path``, se c'e'."""
    if not path:
        return None
    d = Path(path).expanduser().resolve().parent
    for _ in range(RISALITA):
        if _e_raccolta(d):
            return d
        if d.parent == d:
            break
        d = d.parent
    return None


def trova(rif: str | None) -> Path:
    """Una raccolta per cartella o per nome (fra quelle in elenco)."""
    if not rif:
        raise RaccoltaError("say which collection (its folder or its name)")
    p = Path(rif).expanduser()
    if p.is_dir() and _e_raccolta(p):
        return p.resolve()
    nomi = {c["name"].lower(): c["path"] for c in elenco()}
    if rif.lower() in nomi:
        return Path(nomi[rif.lower()])
    raise RaccoltaError(f"no collection {rif!r}. Collections: {', '.join(n for n in nomi) or 'none yet'}")


def _dati(cartella: Path) -> dict:
    try:
        d = json.loads((cartella / FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _scrivi_dati(cartella: Path, dati: dict) -> None:
    f = cartella / FILE
    tmp = f.with_name(f"~{f.name}")
    tmp.write_text(json.dumps(dati, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


# --------------------------------------------------------------------------
# creare, modificare, elencare
# --------------------------------------------------------------------------


def crea(nome: str, cartella: str | None = None, descrizione: str = "") -> dict:
    """Una raccolta nuova, o una cartella esistente che diventa raccolta (con le sue canzoni)."""
    nome = " ".join((nome or "").split())
    if not nome:
        raise RaccoltaError("the collection needs a name")
    c = Path(cartella).expanduser() if cartella else cartella_musica() / nome_file(nome)
    c = c.resolve()
    if c.is_file():
        raise RaccoltaError(f"{c} is a file, not a folder")
    if di_progetto(str(c / "x" / "x.json")) not in (None, c):
        raise RaccoltaError("this folder is already inside another collection")
    c.mkdir(parents=True, exist_ok=True)
    dati = {**_dati(c), "name": nome, "description": (descrizione or "").strip(), "created": time.time()}
    _scrivi_dati(c, dati)
    m = c / MEMORIA
    if not m.exists():
        m.write_text(_INTESTAZIONE, encoding="utf-8")
    _registra(c)
    return info(str(c))


def modifica(cartella: str, nome: str | None = None, descrizione: str | None = None) -> dict:
    c = trova(cartella)
    dati = _dati(c)
    if nome is not None:
        nome = " ".join(nome.split())
        if not nome:
            raise RaccoltaError("the collection name cannot be empty")
        dati["name"] = nome
    if descrizione is not None:
        dati["description"] = descrizione.strip()
    _scrivi_dati(c, dati)
    return info(str(c))


def canzoni(cartella: str | Path) -> list[dict]:
    """Le canzoni dentro la cartella (fino a ``PROFONDITA`` livelli), dalla piu' recente."""
    c = Path(cartella)
    out: list[dict] = []

    def giu(d: Path, livello: int) -> None:
        if livello > PROFONDITA or len(out) >= MAX_CANZONI:
            return
        try:
            voci = list(d.iterdir())
        except OSError:
            return
        for p in voci:
            if p.name.startswith((".", "~")):
                continue
            if p.is_dir():
                n = p.name.lower()
                if not (n.endswith(".versions") or n.endswith("_assets")):
                    giu(p, livello + 1)
            elif (i := e_canzone(p)) is not None:
                out.append({**i, "path": str(p), "modified": p.stat().st_mtime})

    giu(c, 0)
    return sorted(out, key=lambda v: -v["modified"])


def file_memoria(cartella: str | Path) -> Path:
    return Path(cartella) / MEMORIA


def breve(cartella: Path) -> dict:
    d = _dati(cartella)
    return {"name": d.get("name") or cartella.name, "path": str(cartella), "description": d.get("description", "")}


def info(cartella: str) -> dict:
    """Tutto della raccolta: nome, descrizione, memoria e canzoni."""
    c = trova(cartella)
    return {**breve(c), "memory": memoria.leggi(file_memoria(c)), "memory_file": str(file_memoria(c)),
            "songs": canzoni(c)}


def elenco() -> list[dict]:
    """Le raccolte in elenco che esistono ancora, con quante canzoni hanno."""
    out = []
    for v in _letti():
        c = Path(v)
        if _e_raccolta(c):
            out.append({**breve(c), "songs": len(canzoni(c))})
    return out


def percorso_canzone(cartella: str, nome: str) -> str:
    """Dove va una canzone nuova della raccolta: ``<raccolta>/<nome>/<nome>.json``."""
    c = trova(cartella)
    n = nome_file(nome)
    d, i = c / n, 2
    while d.exists():
        d, i = c / f"{n} {i}", i + 1
    return str(d / f"{d.name}.json")


def nome_nuovo(cartella: str) -> str:
    """Un titolo libero per una canzone nuova: "Song 1", "Song 2"..."""
    c = trova(cartella)
    i = 1
    while (c / f"Song {i}").exists():
        i += 1
    return f"Song {i}"


# --------------------------------------------------------------------------
# memoria e contesto
# --------------------------------------------------------------------------


def ricorda(cartella: str | None, nota: str, sezione: str = "general", progetto: str | None = None) -> dict:
    c = trova(cartella) if cartella else di_progetto(progetto)
    if c is None:
        raise RaccoltaError("this song is not in a collection: use scope='all' or move it into one")
    return memoria.ricorda(nota, sezione, file_memoria(c), _INTESTAZIONE)


def dimentica(cartella: str | None, testo: str, progetto: str | None = None) -> dict:
    c = trova(cartella) if cartella else di_progetto(progetto)
    if c is None:
        raise RaccoltaError("this song is not in a collection")
    return memoria.dimentica(testo, file_memoria(c))


def scrivi_memoria(cartella: str, testo: str) -> dict:
    return memoria.sostituisci(testo, file_memoria(trova(cartella)))


def contesto(progetto: str | None, limite: int = memoria.MAX_CONTESTO) -> str:
    """Descrizione e memoria della raccolta della canzone, come blocco di contesto."""
    c = di_progetto(progetto)
    if c is None:
        return ""
    b = breve(c)
    righe = [f"Questa canzone fa parte della raccolta «{b['name']}» ({c})."]
    if b["description"]:
        righe.append("Di che cosa si tratta: " + b["description"])
    if m := memoria.corpo(file_memoria(c), limite):
        righe.append("Memoria della raccolta (vale per tutte le sue canzoni; remember con "
                     "scope='collection' per aggiungere):\n" + m)
    return "\n".join(righe)
