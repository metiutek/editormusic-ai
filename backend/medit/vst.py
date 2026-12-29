"""Plugin VST3 dell'utente come effetti (facoltativo: serve ``pedalboard``).

Una canzone nomina un plugin, mai un file: si carica solo cio' che sta gia' nelle cartelle VST3 del
sistema (o in ``MEDIT_VST_PATH``). Aprire la canzone di qualcun altro non puo' far partire una DLL sua.
Il plugin gira nel processo di ``vst_worker``: se si blocca si chiude quello, e da li' in poi la traccia
suona senza (``review_song`` lo dice).
"""

from __future__ import annotations

import atexit
import importlib.util
import json
import os
import struct
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np

ATTESA_S = 20.0      # caricare un plugin; elaborare ha in piu' la durata dell'audio
_LOCK = threading.RLock()
_PROC: subprocess.Popen | None = None
_ROTTI: dict[tuple, str] = {}          # (file, data) -> perche'
_PARAMETRI: dict[tuple, list[dict]] = {}


class VstError(ValueError):
    pass


def disponibile() -> bool:
    return importlib.util.find_spec("pedalboard") is not None


def cartelle() -> list[Path]:
    if (v := os.environ.get("MEDIT_VST_PATH")) is not None:
        return [Path(p) for p in v.split(os.pathsep) if p]
    if sys.platform == "win32":
        return [Path(os.environ.get("CommonProgramFiles", r"C:\Program Files\Common Files")) / "VST3",
                Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / "Common" / "VST3"]
    if sys.platform == "darwin":
        return [Path("/Library/Audio/Plug-Ins/VST3"), Path.home() / "Library/Audio/Plug-Ins/VST3"]
    return [Path.home() / ".vst3", Path("/usr/lib/vst3"), Path("/usr/local/lib/vst3")]


def installati() -> dict[str, Path]:
    """Nome -> file da caricare. Un .vst3 puo' essere un file o una cartella: su Windows si apre la DLL dentro."""
    out: dict[str, Path] = {}
    for c in cartelle():
        pila = [(c, 0)]
        while pila:
            d, prof = pila.pop()
            try:
                voci = sorted(d.iterdir())
            except OSError:
                continue
            for p in voci:
                if p.suffix.lower() == ".vst3":
                    f = p
                    if p.is_dir() and sys.platform == "win32":
                        f = next(iter(sorted(p.glob("Contents/x86_64-win/*.vst3"))), None)
                    if f is not None:
                        out.setdefault(p.stem, f)
                elif p.is_dir() and prof < 3:
                    pila.append((p, prof + 1))
    return dict(sorted(out.items(), key=lambda x: x[0].lower()))


def _trova(nome: str) -> Path:
    if not disponibile():
        raise VstError('VST3 plugins need the free "pedalboard" package: pip install pedalboard')
    ci = installati()
    k = nome if nome in ci else next((x for x in ci if x.lower() == str(nome).strip().lower()), None)
    if k is None:
        raise VstError(f"no VST3 plugin called {nome!r}; installed: {', '.join(ci) or 'none'}")
    return ci[k]


def _chiave(f: Path) -> tuple:
    try:
        return str(f), f.stat().st_mtime_ns
    except OSError:
        return str(f), 0


def firma(effetti: list) -> list:
    """Per le chiavi delle cache: un plugin installato, aggiornato o che ha smesso di andare rifa' la traccia."""
    nomi = [str(e.params.get("plugin", "")) for e in effetti if e.type == "vst"]
    if not nomi:
        return []
    ci = installati()
    return [[n, *(_chiave(ci[n]) if n in ci else ("", 0)), n in ci and _chiave(ci[n]) in _ROTTI, disponibile()] for n in nomi]


def chiudi() -> None:
    global _PROC
    with _LOCK:
        p, _PROC = _PROC, None
        if p is not None:
            p.kill()
            p.wait()
            for f in (p.stdin, p.stdout):
                try:
                    f.close()
                except OSError:
                    pass


atexit.register(chiudi)


def _avvia() -> subprocess.Popen:
    global _PROC
    if _PROC is None or _PROC.poll() is not None:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(
            x for x in (str(Path(__file__).resolve().parents[1]), os.environ.get("PYTHONPATH", "")) if x)}
        _PROC = subprocess.Popen([sys.executable, "-m", "medit.vst_worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return _PROC


def _chiama(f: Path, d: dict, audio: bytes = b"", attesa: float = ATTESA_S) -> tuple[dict, bytes]:
    """Una domanda al processo dei plugin. Se non risponde in tempo si chiude, e il plugin resta segnato."""
    k = _chiave(f)
    with _LOCK:
        if k in _ROTTI:
            raise VstError(_ROTTI[k])
        p = _avvia()
        esito: dict = {}

        def parla() -> None:
            try:
                b = json.dumps({**d, "file": str(f), "n": len(audio)}).encode()
                p.stdin.write(struct.pack("<I", len(b)) + b + audio)
                p.stdin.flush()
                testa = p.stdout.read(4)
                r = json.loads(p.stdout.read(struct.unpack("<I", testa)[0]))
                esito["r"], esito["dati"] = r, p.stdout.read(r.get("n", 0))
            except (OSError, ValueError, struct.error):
                pass
        t = threading.Thread(target=parla, daemon=True)
        t.start()
        t.join(attesa)
        if "dati" not in esito:
            lento = t.is_alive()
            chiudi()
            t.join(2)
            _ROTTI[k] = f"the plugin {f.stem!r} " + (f"did not answer in {attesa:.0f} s (it may be waiting for a window or a licence)"
                                                     if lento else "crashed") + ": it is skipped until medit restarts"
            raise VstError(_ROTTI[k])
        if not esito["r"].get("ok"):
            raise VstError(f"{f.stem}: {esito['r'].get('error')}")
        return esito["r"], esito["dati"]


def parametri(nome: str) -> list[dict]:
    """Le manopole del plugin: nome, unita', limiti o scelte, valore di partenza."""
    f = _trova(nome)
    k = _chiave(f)
    if k not in _PARAMETRI:
        _PARAMETRI[k] = _chiama(f, {"op": "params"})[0]["params"]
    return _PARAMETRI[k]


def prova(nome: str, settings: dict | None) -> None:
    """Solleva se il plugin non si carica o non accetta queste impostazioni."""
    if nome:
        _chiama(_trova(nome), {"op": "load", "settings": settings or {}})


def processa(nome: str, settings: dict | None, x: np.ndarray, sr: int) -> np.ndarray:
    n = x.shape[-1]
    _, dati = _chiama(_trova(nome), {"op": "process", "settings": settings or {}, "sr": sr},
                      np.ascontiguousarray(x, dtype=np.float32).tobytes(), ATTESA_S + 2 * n / sr)
    return np.frombuffer(dati, dtype=np.float32).reshape(2, n).astype(np.float64)
