"""La voce dell'utente: conversione con Applio (RVC) sui suoi modelli.

Applio e' un programma a parte, con il suo ambiente Python e i suoi modelli in
``logs/<nome>/``. medit lo chiama da riga di comando (``core.py infer``): niente
torch dentro medit. Si trova da solo in ``~/Downloads/Applio``, ``~/Applio``,
``~/Documents/Applio``, oppure in ``MEDIT_APPLIO`` / ``~/.medit/applio.json``.
"""

from __future__ import annotations

import atexit
import json
import os
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

F0_METHODS = ("rmvpe", "crepe", "crepe-tiny", "fcpe", "hybrid[rmvpe+fcpe]", "hybrid[crepe+rmvpe]")
EMBEDDERS = ("contentvec", "spin", "spin-v2", "chinese-hubert-base", "japanese-hubert-base", "korean-hubert-base")
UI_PORT = 6969


class VoceError(RuntimeError):
    pass


def _conf_file() -> Path:
    base = Path(os.environ.get("MEDIT_HOME") or (Path.home() / ".medit"))
    base.mkdir(parents=True, exist_ok=True)
    return base / "applio.json"


def _python(radice: Path) -> Path | None:
    for p in (radice / "env" / "python.exe", radice / "env" / "bin" / "python", radice / ".venv" / "Scripts" / "python.exe",
              radice / ".venv" / "bin" / "python"):
        if p.is_file():
            return p
    return None


def radice() -> Path | None:
    candidati = []
    if env := os.environ.get("MEDIT_APPLIO"):
        candidati.append(Path(env))
    try:
        conf = json.loads(_conf_file().read_text(encoding="utf-8"))
        if conf.get("path"):
            candidati.append(Path(conf["path"]))
    except (OSError, ValueError):
        pass
    if not os.environ.get("MEDIT_APPLIO"):
        h = Path.home()
        candidati += [h / "Downloads" / "Applio", h / "Applio", h / "Documents" / "Applio"]
    for c in candidati:
        if (c / "core.py").is_file() and _python(c):
            return c
    return None


def imposta(path: str) -> dict:
    p = Path(path)
    if not (p / "core.py").is_file() or not _python(p):
        raise VoceError(f"{path} is not an Applio folder (core.py and its env are missing)")
    _conf_file().write_text(json.dumps({"path": str(p.resolve())}), encoding="utf-8")
    return stato()


def modelli() -> list[dict]:
    """Modelli finiti in logs/: il .pth piccolo (non i checkpoint G_/D_) e il suo .index."""
    r = radice()
    if r is None:
        return []
    out = []
    logs = r / "logs"
    for d in sorted(logs.iterdir()) if logs.is_dir() else []:
        if not d.is_dir():
            continue
        pth = [p for p in d.glob("*.pth") if not p.name.startswith(("G_", "D_"))]
        if not pth:
            continue
        pth.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        idx = sorted(d.glob("*.index"), key=lambda p: ("added" not in p.name, p.name))
        out.append({"name": d.name, "pth": str(pth[0]), "index": str(idx[0]) if idx else ""})
    return out


def stato() -> dict:
    r = radice()
    if r is None:
        return {"ok": False, "hint": "install Applio (github.com/IAHispano/Applio) or tell medit where it is "
                                     "(MEDIT_APPLIO or applio_path)"}
    m = modelli()
    return {"ok": bool(m), "path": str(r), "models": [x["name"] for x in m],
            **({} if m else {"hint": "Applio has no trained voice models in logs/"})}


def converti(src: Path, dst: Path, model: str, pitch: int = 0, f0_method: str = "rmvpe", index_rate: float = 0.5,
             protect: float = 0.33, autotune: bool = False, autotune_strength: float = 1.0, clean: bool = False,
             clean_strength: float = 0.7, split_audio: bool = False, formant_shift: float = 0.0,
             volume_envelope: float = 1.0, embedder: str = "contentvec",
             timeout: float = 1800.0) -> Path:
    """Tutte le opzioni di ``core.py infer`` che servono a una voce cantata. ``formant_shift`` in
    semitoni sposta il timbro (piu' giovane/maturo) senza cambiare le note."""
    r = radice()
    if r is None:
        raise VoceError(stato()["hint"])
    voci = {m["name"]: m for m in modelli()}
    if model not in voci:
        raise VoceError(f"no voice model {model!r}; available: {', '.join(voci) or 'none'}")
    if f0_method not in F0_METHODS:
        raise VoceError(f"f0_method must be one of {', '.join(F0_METHODS)}")
    m = voci[model]
    cmd = [str(_python(r)), "core.py", "infer", "--input-path", str(src), "--output-path", str(dst),
           "--pth-path", m["pth"], "--index-path", m["index"], "--pitch", str(int(max(-24, min(24, pitch)))),
           "--f0-method", f0_method, "--index-rate", f"{max(0.0, min(1.0, index_rate)):.2f}",
           "--protect", f"{max(0.0, min(0.5, protect)):.2f}", "--export-format", "WAV"]
    if embedder not in EMBEDDERS:
        raise VoceError(f"embedder must be one of {', '.join(EMBEDDERS)}")
    cmd += ["--volume-envelope", f"{max(0.0, min(1.0, volume_envelope)):.2f}", "--embedder-model", embedder]
    if autotune:
        cmd += ["--f0-autotune", "--f0-autotune-strength", f"{max(0.0, min(1.0, autotune_strength)):.2f}"]
    if clean:
        cmd += ["--clean-audio", "--clean-strength", f"{max(0.0, min(1.0, clean_strength)):.2f}"]
    if split_audio:
        cmd.append("--split-audio")
    if formant_shift:
        # il timbro si sposta col fattore di Applio; la quefrency (finestra del cepstro) resta 1
        cmd += ["--formant-shifting", "--formant-qfrency", "1.0",
                "--formant-timbre", f"{2 ** (max(-12.0, min(12.0, formant_shift)) / 12):.4f}"]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        p = subprocess.run(cmd, cwd=str(r), capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as exc:
        raise VoceError("Applio took too long") from exc
    if p.returncode != 0 or not dst.is_file():
        coda = (p.stderr or p.stdout or b"").decode("utf-8", "replace")[-600:]
        raise VoceError(f"Applio failed: {coda}")
    return dst


# --------------------------------------------------------------------------
# RVC sempre caricato: il timbro della voce che canta (una frase alla volta)
# --------------------------------------------------------------------------
# ``core.py infer`` riparte da zero a ogni chiamata (35-50 s: torch, HuBERT, il modello). Per
# cantare frase per frase serve un processo che li tenga in memoria: VoiceConverter di Applio
# ricarica modello e HuBERT solo se cambiano.

_RVC_WORKER = r'''
import contextlib, json, os, sys
sys.path.insert(0, os.getcwd())
with contextlib.redirect_stdout(sys.stderr):      # stdout e' solo per le risposte JSON
    from rvc.infer.infer import VoiceConverter
    vc = VoiceConverter()
print(json.dumps({"ready": True}), flush=True)
for riga in sys.stdin:
    if not riga.strip():
        continue
    try:
        j = json.loads(riga)
        with contextlib.redirect_stdout(sys.stderr):
            vc.convert_audio(**j)
        r = {"out": j["audio_output_path"]}
    except BaseException as exc:
        r = {"error": type(exc).__name__ + ": " + str(exc)}
    print(json.dumps(r), flush=True)
'''

_rvc: dict = {}
_RVC_LOCK = threading.Lock()


def _rvc_processo() -> subprocess.Popen:
    r = radice()
    if r is None:
        raise VoceError(stato()["hint"])
    p = _rvc.get("p")
    if p is not None and p.poll() is None:
        return p
    p = subprocess.Popen([str(_python(r)), "-c", _RVC_WORKER], cwd=str(r), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    if not _riga(p):
        raise VoceError("Applio did not start")
    _rvc["p"] = p
    return p


def _riga(p: subprocess.Popen) -> str:
    while True:
        riga = p.stdout.readline()   # type: ignore[union-attr]
        if not riga or riga.lstrip().startswith("{"):
            return riga


def converti_frase(src: Path, dst: Path, model: str, pitch: int = 0, formant_shift: float = 0.0,
                   index_rate: float = 0.6, protect: float = 0.4) -> Path:
    """Come ``converti`` ma con Applio gia' caricato: per le frasi cantate (decimi di secondo, non minuti).
    ``formant_shift`` in semitoni: negativo = timbro piu' scuro e adulto, positivo = piu' chiaro."""
    voci = {m["name"]: m for m in modelli()}
    if model not in voci:
        raise VoceError(f"no voice model {model!r}; available: {', '.join(voci) or 'none'}")
    m = voci[model]
    job = {"audio_input_path": str(src), "audio_output_path": str(dst), "model_path": m["pth"],
           "index_path": m["index"], "pitch": int(max(-24, min(24, pitch))), "f0_method": "rmvpe",
           "index_rate": float(max(0.0, min(1.0, index_rate))), "protect": float(max(0.0, min(0.5, protect))),
           "export_format": "WAV"}
    if formant_shift:
        job.update(formant_shifting=True, formant_qfrency=1.0,
                   formant_timbre=2 ** (max(-12.0, min(12.0, float(formant_shift))) / 12))
    with _RVC_LOCK:
        p = _rvc_processo()
        p.stdin.write(json.dumps(job) + "\n")   # type: ignore[union-attr]
        p.stdin.flush()   # type: ignore[union-attr]
        r = json.loads(_riga(p) or '{"error": "Applio stopped"}')
    if "error" in r or not Path(dst).is_file():
        raise VoceError(f"Applio failed: {r.get('error', 'no output')}")
    return Path(dst)


def ferma_rvc() -> None:
    p = _rvc.pop("p", None)
    if p is not None:
        try:
            p.kill()
        except OSError:
            pass


atexit.register(ferma_rvc)


# --------------------------------------------------------------------------
# l'interfaccia di Applio (Gradio), avviata da medit e mostrata dentro l'editor
# --------------------------------------------------------------------------

_ui: dict = {}


def ui_url(port: int = UI_PORT) -> str:
    return f"http://127.0.0.1:{port}"


def porta_aperta(port: int, host: str = "127.0.0.1", timeout: float = 0.25) -> bool:
    """C'e' qualcuno in ascolto? Un connect breve: su Windows un HTTP verso una porta chiusa resta
    appeso secondi (i SYN si ripetono), e questo controllo sta nel caricamento della UI."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ui_attiva(port: int = UI_PORT) -> bool:
    if not porta_aperta(port):
        return False
    try:
        with urllib.request.urlopen(ui_url(port), timeout=1.5) as r:
            return r.status < 500
    except Exception:  # noqa: BLE001 - spenta, o ancora in avvio
        return False


def ui_avvia(port: int = UI_PORT) -> dict:
    """Avvia l'interfaccia di Applio (training, TTS, modelli, tutto) senza aprire il browser."""
    if ui_attiva(port):
        return {"url": ui_url(port), "running": True, "started_by_medit": bool(_ui.get("proc"))}
    r = radice()
    if r is None:
        raise VoceError(stato()["hint"])
    proc = _ui.get("proc")
    if proc is None or proc.poll() is not None:
        log = open(Path(os.environ.get("MEDIT_HOME") or (Path.home() / ".medit")) / "applio_ui.log", "wb")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        _ui["proc"] = subprocess.Popen([str(_python(r)), "app.py", "--port", str(port)], cwd=str(r), stdout=log,
                                       stderr=subprocess.STDOUT, creationflags=flags,
                                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        _ui["t0"] = time.time()
    return {"url": ui_url(port), "running": False, "starting": True,
            "note": "Applio takes 20-60 s to start; the page refreshes by itself"}


def ui_ferma() -> dict:
    proc = _ui.pop("proc", None)
    if proc is None or proc.poll() is not None:
        return {"stopped": False, "reason": "Applio was not started by medit"}
    proc.terminate()
    return {"stopped": True}


def ui_stato(port: int = UI_PORT) -> dict:
    proc = _ui.get("proc")
    attiva = ui_attiva(port)
    return {"url": ui_url(port), "running": attiva,
            "starting": bool(proc is not None and proc.poll() is None and not attiva),
            "started_by_medit": bool(proc is not None and proc.poll() is None)}
