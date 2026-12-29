"""I file delle canzoni: recenti, duplicare, rinominare, spostare, eliminare (nel cestino).

Una canzone e' ``<nome>.json`` piu' quello che medit le mette accanto con lo stesso
nome: ``<nome>.chat.json`` (la conversazione), ``<nome>.versions/`` (le versioni
salvate) e ``<nome>_assets/`` (rese, stem, registrazioni, generazioni). Viaggiano
sempre con la canzone. Gli altri file audio che la canzone usa restano dove sono:
se la canzone si sposta, il loro percorso diventa assoluto (``Store.trasloca``).

Quando la canzone ha una cartella tutta sua (``<cartella>/<nome>/<nome>.json``, come
quelle delle raccolte) si sposta la cartella intera, con dentro tutto.

Eliminare non cancella: la canzone va in ``~/.medit/cestino/<id>/`` e si ripristina
da li'. Dopo ``GIORNI_CESTINO`` giorni il cestino si svuota da solo. Le modifiche al
documento (nome, percorsi) passano da ``Store`` come tutte.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import raccolte
from .store import Store, porta_documento

CHAT = ".chat.json"         # <nome>.chat.json
VERSIONI = ".versions"      # <nome>.versions/
ASSET = "_assets"           # <nome>_assets/
GIORNI_CESTINO = 30
MAX_RECENTI = 30

_lock = threading.Lock()


class ProgettoError(ValueError):
    """Operazione impossibile su una canzone: il testo va a chi l'ha chiesta."""


def _home() -> Path:
    return Path(os.environ.get("MEDIT_HOME") or (Path.home() / ".medit"))


def _canzone(path: str | Path) -> Path:
    f = Path(path).expanduser().resolve()
    if not f.is_file():
        raise ProgettoError(f"song not found: {f}")
    if raccolte.e_canzone(f) is None:
        raise ProgettoError(f"{f.name} is not a medit song")
    return f


def _pezzi_di(f: Path, stem: str | None = None) -> list[Path]:
    """Chat, versioni e asset di ``f`` (anche quelli che non esistono): stesso ordine sempre."""
    s = stem or f.stem
    return [f.with_name(s + CHAT), f.with_name(s + VERSIONI), f.with_name(s + ASSET)]


def compagni(f: Path) -> list[Path]:
    """I file che viaggiano con la canzone, quelli che esistono."""
    return [p for p in _pezzi_di(f) if p.exists()]


def _rinominato(p: Path, vecchio: str, nuovo: str) -> str:
    return nuovo + p.name[len(vecchio):] if p.name.startswith(vecchio) else p.name


def cartella_propria(f: Path) -> bool:
    """La canzone ha una cartella tutta sua: ``<x>/<nome>/<nome>.json``, senza altre
    canzoni dentro e che non sia la cartella di una raccolta."""
    d = f.parent
    if d.name != f.stem or raccolte._e_raccolta(d):
        return False
    return not any(g != f and raccolte.e_canzone(g) is not None for g in d.glob("*.json"))


def _occupato(f: Path) -> bool:
    return f.exists() or any(p.exists() for p in _pezzi_di(f))


def _libero_file(cartella: Path, nome: str) -> Path:
    """``<nome>.json`` in ``cartella``, o ``<nome> 2.json``... se c'e' gia'."""
    n = raccolte.nome_file(nome)
    f, i = cartella / f"{n}.json", 2
    while _occupato(f):
        f, i = cartella / f"{n} {i}.json", i + 1
    return f


def _libera_cartella(sopra: Path, nome: str) -> Path:
    """``<sopra>/<nome>/<nome>.json`` con una cartella che non c'e' ancora."""
    n = raccolte.nome_file(nome)
    d, i = sopra / n, 2
    while d.exists():
        d, i = sopra / f"{n} {i}", i + 1
    return d / f"{d.name}.json"


def _nome_di(f: Path) -> str:
    return (raccolte.e_canzone(f) or {}).get("name") or f.stem


def _e_aperta(f: Path, store: Store | None) -> bool:
    return bool(store is not None and store.path and Path(store.path).resolve() == f)


def _porta_su_disco(doc: Path, vecchia_base: Path, nuova_base: Path, mappa: list[tuple[str, str]]) -> None:
    """Gli asset di un documento su disco (la canzone, una sua versione) seguono lo spostamento.
    I percorsi relativi sono sempre rispetto alla cartella della canzone."""
    try:
        dati = json.loads(doc.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return      # una versione illeggibile non ferma lo spostamento
    if porta_documento(dati, str(vecchia_base), str(nuova_base), mappa):
        tmp = doc.with_name(f"~{doc.name}")
        tmp.write_text(json.dumps(dati, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, doc)


def _segui(f: Path, dest: Path, mappa: list[tuple[str, str]], store: Store | None) -> None:
    """Dopo lo spostamento dei file: documento, versioni e canzone aperta puntano agli asset giusti."""
    vecchia_base = f.parent
    if _e_aperta(f, store):
        store.trasloca(str(dest), mappa)
    else:
        _porta_su_disco(dest, vecchia_base, dest.parent, mappa)
    v = dest.with_name(dest.stem + VERSIONI)
    for g in v.glob("*.json") if v.is_dir() else []:
        _porta_su_disco(g, vecchia_base, dest.parent, mappa)


def _sposta_tutto(coppie: list[tuple[Path, Path]]) -> None:
    """Sposta i file o le cartelle; se uno non riesce torna tutto com'era."""
    fatti: list[tuple[Path, Path]] = []
    try:
        for p, q in coppie:
            q.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(q))
            fatti.append((p, q))
    except OSError as exc:
        for p, q in reversed(fatti):
            shutil.move(str(q), str(p))
        raise ProgettoError(f"cannot move {coppie[len(fatti)][0].name}: {exc}. Close the programs "
                            "using its files and try again") from exc


def _trasferisci(f: Path, dest: Path, store: Store | None) -> Path:
    """Sposta la canzone ``f`` in ``dest`` (un ``.json``) con i suoi pezzi. Se ha una cartella
    sua e ``dest`` e' fatto cosi', si sposta la cartella intera."""
    if _occupato(dest):
        raise ProgettoError(f"{dest} already exists")
    vecchio, nuovo = f.stem, dest.stem
    intera = cartella_propria(f) and dest.parent.name == dest.stem and not dest.parent.exists()
    if intera:
        _sposta_tutto([(f.parent, dest.parent)])
        dentro = dest.parent / f.name
        for p in [dentro, *compagni(dentro)]:
            if (n := _rinominato(p, vecchio, nuovo)) != p.name:
                p.rename(p.with_name(n))
        mappa = [(str(f.with_name(vecchio + ASSET)), str(dest.with_name(nuovo + ASSET))),
                 (str(f.parent), str(dest.parent))]
    else:
        _sposta_tutto([(p, dest.parent / _rinominato(p, vecchio, nuovo)) for p in [f, *compagni(f)]])
        mappa = [(str(f.with_name(vecchio + ASSET)), str(dest.with_name(nuovo + ASSET)))]
        _togli_se_sua(f)
    _segui(f, dest, mappa, store)
    _aggiorna_recente(f, dest)
    return dest


def _togli_se_sua(f: Path) -> None:
    """Andata via la canzone, la sua cartella (``<nome>/<nome>.json``) se e' rimasta vuota."""
    d = f.parent
    if d.name == f.stem and d.is_dir() and not any(p.is_file() for p in d.rglob("*")):
        shutil.rmtree(d, ignore_errors=True)


def _esito(f: Path, **extra) -> dict:
    c = raccolte.di_progetto(str(f))
    return {"path": str(f), "name": _nome_di(f), "collection": raccolte.breve(c) if c else None, **extra}


# --------------------------------------------------------------------------
# recenti
# --------------------------------------------------------------------------


def _file_recenti() -> Path:
    return _home() / "recenti.json"


def _letti() -> list[dict]:
    try:
        v = json.loads(_file_recenti().read_text(encoding="utf-8"))
        return [x for x in v if isinstance(x, dict) and x.get("path")]
    except (OSError, ValueError):
        return []


def _scrivi_recenti(voci: list[dict]) -> None:
    f = _file_recenti()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"~{uuid.uuid4().hex[:6]}{f.name}")
    tmp.write_text(json.dumps(voci[:MAX_RECENTI], ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def _temporaneo(p: Path) -> bool:
    """Una copia nella cartella temporanea del sistema (prove, benchmark, export): non e' una canzone
    dell'utente. Se anche la casa di medit sta li' (i test), vale come le altre."""
    tmp = Path(tempfile.gettempdir()).resolve()
    return p.is_relative_to(tmp) and not _home().resolve().is_relative_to(tmp)


def ricorda_recente(path: str | None) -> None:
    """La canzone aperta, creata o salvata va in cima ai recenti (non le copie temporanee)."""
    if not path:
        return
    p = str(Path(path).resolve())
    if _temporaneo(Path(p)):
        return
    with _lock:
        voci = [v for v in _letti() if v["path"] != p]
        _scrivi_recenti([{"path": p, "opened": time.time()}, *voci])


def dimentica_recente(path: str) -> dict:
    p = str(Path(path).resolve())
    with _lock:
        voci = _letti()
        restano = [v for v in voci if v["path"] != p]
        _scrivi_recenti(restano)
    return {"tolta": len(restano) != len(voci)}


def _aggiorna_recente(da: Path, a: Path) -> None:
    with _lock:
        voci = _letti()
        for v in voci:
            if v["path"] == str(da):
                v["path"] = str(a)
        _scrivi_recenti(voci)


def recenti() -> list[dict]:
    """Le ultime canzoni aperte che esistono ancora, con la raccolta di ognuna."""
    out = []
    for v in _letti():
        f = Path(v["path"])
        if _temporaneo(f):
            continue
        info = raccolte.e_canzone(f) if f.is_file() else None
        if info is None:
            continue
        c = raccolte.di_progetto(str(f))
        out.append({**info, "path": str(f), "opened": v.get("opened"), "modified": f.stat().st_mtime,
                    "collection": raccolte.breve(c) if c else None})
    return out


# --------------------------------------------------------------------------
# operazioni
# --------------------------------------------------------------------------


def _copia_nome(nome: str) -> str:
    return nome if nome.endswith(" copy") else f"{nome} copy"


def duplica(path: str, nome: str | None = None, raccolta: str | None = None) -> dict:
    """Una copia della canzone, con i suoi asset (rese, registrazioni): si lavora per conto
    suo. Conversazione e versioni no: la copia riparte pulita."""
    f = _canzone(path)
    originale = Store.open(str(f))
    nome = " ".join((nome or "").split()) or _copia_nome(originale.project.name)
    if raccolta:
        dest = Path(raccolte.percorso_canzone(raccolta, nome))
    elif cartella_propria(f):
        dest = _libera_cartella(f.parent.parent, nome)
    else:
        dest = _libero_file(f.parent, nome)
    dest.parent.mkdir(parents=True, exist_ok=True)
    asset = f.with_name(f.stem + ASSET)
    if asset.is_dir():
        shutil.copytree(asset, dest.with_name(dest.stem + ASSET))
    dati = originale.project.to_dict()
    # gli asset suoi puntano alla copia; gli altri file audio restano condivisi (assoluti)
    porta_documento(dati, str(f.parent), str(dest.parent), [(str(asset), str(dest.with_name(dest.stem + ASSET)))])
    dati["name"] = nome
    tmp = dest.with_name(f"~{dest.name}")
    tmp.write_text(json.dumps(dati, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, dest)
    ricorda_recente(str(dest))
    return _esito(dest, da=str(f))


def rinomina(path: str, nome: str, store: Store | None = None) -> dict:
    """Nuovo nome alla canzone, e ai suoi file quando si puo' (la cartella sua compresa).
    Se il nome del file e' occupato cambia solo il nome mostrato."""
    f = _canzone(path)
    nome = " ".join((nome or "").split())
    if not nome:
        raise ProgettoError("the song name cannot be empty")
    n = raccolte.nome_file(nome)
    dest = f
    if n != f.stem:
        if cartella_propria(f):
            if not (f.parent.parent / n).exists():
                dest = _trasferisci(f, f.parent.parent / n / f"{n}.json", store)
        elif not _occupato(f.with_name(f"{n}.json")):
            dest = _trasferisci(f, f.with_name(f"{n}.json"), store)
    s = store if _e_aperta(dest, store) else Store.open(str(dest))
    s.set_song(name=nome)
    if s is not store:
        s.save()
    return _esito(dest, da=str(f))


def sposta(path: str, raccolta: str | None = None, cartella: str | None = None,
           store: Store | None = None) -> dict:
    """Porta la canzone in una raccolta (nella sua cartella per canzone) o in una cartella."""
    f = _canzone(path)
    if bool(raccolta) == bool(cartella):
        raise ProgettoError("give collection= (to move it into a collection) or folder=")
    if raccolta:
        c = raccolte.trova(raccolta)
        if raccolte.di_progetto(str(f)) == c:
            raise ProgettoError(f"the song is already in the collection {raccolte.breve(c)['name']}")
        dest = Path(raccolte.percorso_canzone(str(c), f.stem))
    else:
        d = Path(cartella).expanduser().resolve()
        if d.is_file():
            raise ProgettoError(f"{d} is a file, not a folder")
        if d == f.parent or (cartella_propria(f) and d == f.parent.parent):
            raise ProgettoError("the song is already in that folder")
        dest = _libera_cartella(d, f.stem) if cartella_propria(f) else _libero_file(d, f.stem)
    dest = _trasferisci(f, dest, store)
    return _esito(dest, da=str(f))


# --------------------------------------------------------------------------
# cestino
# --------------------------------------------------------------------------


def _cestino() -> Path:
    d = _home() / "cestino"
    d.mkdir(parents=True, exist_ok=True)
    return d


def elimina(path: str) -> dict:
    """La canzone va nel cestino di medit, con chat, versioni e asset; si ripristina da li'.
    Se ha una cartella sua ci va la cartella intera. Gli altri file audio restano dove sono."""
    f = _canzone(path)
    nome = _nome_di(f)
    c = raccolte.di_progetto(str(f))
    vid = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    d = _cestino() / vid
    intera = cartella_propria(f)
    if intera:
        _sposta_tutto([(f.parent, d / "file" / f.parent.name)])
        pezzi = [f.parent.name]
    else:
        pezzi = [p.name for p in [f, *compagni(f)]]
        _sposta_tutto([(f.parent / n, d / "file" / n) for n in pezzi])
    voce = {"id": vid, "name": nome, "path": str(f), "when": time.time(), "folder": intera,
            "file": pezzi, "collection": raccolte.breve(c)["name"] if c else None}
    (d / "voce.json").write_text(json.dumps(voce, ensure_ascii=False, indent=1), encoding="utf-8")
    dimentica_recente(str(f))
    return voce


def _voci() -> list[tuple[Path, dict]]:
    out = []
    for d in _cestino().iterdir():
        try:
            out.append((d, json.loads((d / "voce.json").read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return out


def cestino() -> list[dict]:
    """Le canzoni eliminate, dalla piu' recente. Quelle troppo vecchie se ne vanno."""
    limite = time.time() - GIORNI_CESTINO * 86400
    out = []
    for d, v in _voci():
        if float(v.get("when", 0)) < limite:
            shutil.rmtree(d, ignore_errors=True)
            continue
        out.append({k: v.get(k) for k in ("id", "name", "path", "when", "collection")})
    return sorted(out, key=lambda v: -float(v["when"] or 0))


def _voce(vid: str) -> tuple[Path, dict]:
    for d, v in _voci():
        if v.get("id") == vid:
            return d, v
    raise ProgettoError(f"{vid!r} is not in the trash")


def ripristina(vid: str) -> dict:
    """Rimette la canzone dov'era. Se li' c'e' gia' una canzone con quel nome, torna
    accanto con un numero."""
    d, v = _voce(vid)
    f = Path(v["path"])
    if v.get("folder"):
        dest = f if not f.parent.exists() else _libera_cartella(f.parent.parent, f.stem)
        _sposta_tutto([(d / "file" / v["file"][0], dest.parent)])
        dentro = dest.parent / f.name
        for p in [dentro, *compagni(dentro)]:
            if (n := _rinominato(p, f.stem, dest.stem)) != p.name:
                p.rename(p.with_name(n))
        mappa = [(str(f.with_name(f.stem + ASSET)), str(dest.with_name(dest.stem + ASSET))),
                 (str(f.parent), str(dest.parent))]
    else:
        dest = f if not _occupato(f) else _libero_file(f.parent, f.stem)
        _sposta_tutto([(d / "file" / n, dest.parent / _rinominato(Path(n), f.stem, dest.stem))
                       for n in v.get("file", []) if (d / "file" / n).exists()])
        mappa = [(str(f.with_name(f.stem + ASSET)), str(dest.with_name(dest.stem + ASSET)))]
    if dest != f:
        _segui(f, dest, mappa, None)
    shutil.rmtree(d, ignore_errors=True)
    ricorda_recente(str(dest))
    return _esito(dest)


def svuota(vid: str | None = None) -> dict:
    """Cancella per sempre dal cestino una canzone, o tutte senza ``vid``."""
    voci = [_voce(vid)] if vid else _voci()
    for d, _ in voci:
        shutil.rmtree(d, ignore_errors=True)
    return {"deleted": len(voci)}
