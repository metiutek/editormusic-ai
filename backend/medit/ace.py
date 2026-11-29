"""ACE-Step 1.5 senza ComfyUI: installato e lanciato da medit.

Chi ha ComfyUI con il modello lo usa da li' (``comfy.py``). Chi non ce l'ha non
deve installarsi ComfyUI: ``medit acestep install`` (o il pulsante nel pannello
IA) scarica il sorgente ufficiale di ACE-Step 1.5 in ``~/.medit/acestep`` e crea
il suo ambiente con ``uv sync``, che porta anche torch con CUDA e, se serve, un
Python 3.11/3.12. I pesi si scaricano da HuggingFace al primo uso, nella sua
cartella ``checkpoints``.

Due compiti:

- ``song`` (text2music, modello turbo): stile + testo -> canzone, anche cantata;
- ``vocals`` (lego, modello base): data una base, genera la traccia della voce
  cantata sopra, con il testo e lo stile chiesti. E' il "text to sing".

Ogni lavoro gira in un processo a parte (come Demucs e UVR): torch non entra mai
nell'editor. Il lavoro si descrive in un JSON, lo script lo legge e risponde con
una riga ``MEDIT_OUT``. Per una GPU piccola (fino a 6 GB) niente modello
linguistico e pesi parcheggiati sulla CPU: lo decide da solo, o
``~/.medit/acestep.json`` (``lm``, ``offload``, ``quantization``, ``steps_vocals``).

``MEDIT_ACESTEP_PYTHON`` / ``MEDIT_ACESTEP_ROOT`` puntano a un ACE-Step gia'
installato altrove.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import uuid
import zipfile
from pathlib import Path

REPO = "https://github.com/ace-step/ACE-Step-1.5"
ZIP = REPO + "/archive/refs/heads/main.zip"

MODELLO_SONG = "acestep-v15-turbo"
MODELLO_VOCALS = "acestep-v15-base"   # lego/extract/complete esistono solo sul base
TRACCE = ("woodwinds", "brass", "fx", "synth", "strings", "percussion", "keyboard", "guitar", "bass", "drums",
          "backing_vocals", "vocals")
LINGUE = ("ar", "az", "bg", "bn", "ca", "cs", "da", "de", "el", "en", "es", "fa", "fi", "fr", "he", "hi", "hr", "ht",
          "hu", "id", "is", "it", "ja", "ko", "la", "lt", "ms", "ne", "nl", "no", "pa", "pl", "pt", "ro", "ru", "sa",
          "sk", "sr", "sv", "sw", "ta", "te", "th", "tl", "tr", "uk", "ur", "vi", "yue", "zh", "unknown")

# Gira nell'ambiente di ACE-Step, con la cartella del sorgente come cartella corrente.
# I campi di GenerationParams si filtrano su quelli che la versione installata conosce.
_SCRIPT = r"""
import dataclasses, json, os, sys
job = json.load(open(sys.argv[1], encoding="utf-8"))
import torch
vram = torch.cuda.get_device_properties(0).total_memory / 2**30 if torch.cuda.is_available() else 0.0
offload = job["offload"] if isinstance(job["offload"], bool) else vram < 20
lm = job["lm"]
if lm == "auto":
    lm = "acestep-5Hz-lm-1.7B" if vram >= 8 else ""
print("MEDIT_INFO " + json.dumps({"vram_gb": round(vram, 1), "offload": offload, "lm": lm or None}), flush=True)
from acestep.handler import AceStepHandler
from acestep.inference import GenerationParams, GenerationConfig, generate_music
dit = AceStepHandler()
msg, ok = dit.initialize_service(project_root=job["root"], config_path=job["model"], device="auto",
                                 offload_to_cpu=offload, offload_dit_to_cpu=offload,
                                 quantization=job.get("quantization") or None)
if not ok:
    print("MEDIT_ERR " + json.dumps(str(msg)), flush=True)
    sys.exit(2)
llm = None
if lm:
    try:
        from acestep.llm_inference import LLMHandler
        llm = LLMHandler()
        m, ok = llm.initialize(checkpoint_dir=os.path.join(job["root"], "checkpoints"), lm_model_path=lm,
                               backend="pt", device="auto", offload_to_cpu=offload)
        if not ok:
            print("MEDIT_INFO " + json.dumps({"lm_skipped": str(m)}), flush=True)
            llm = None
    except Exception as exc:
        print("MEDIT_INFO " + json.dumps({"lm_skipped": repr(exc)}), flush=True)
        llm = None
noti = {f.name for f in dataclasses.fields(GenerationParams)}
p = {k: v for k, v in job["params"].items() if k in noti}
if "thinking" in noti:
    p["thinking"] = bool(llm) and job["params"].get("thinking", True)
seed = int(job["params"].get("seed", -1))
cnoti = {f.name for f in dataclasses.fields(GenerationConfig)}
c = {"batch_size": 1, "audio_format": "wav", "use_random_seed": seed < 0}
if seed >= 0:
    c["seeds"] = [seed]
c = {k: v for k, v in c.items() if k in cnoti}
r = generate_music(dit, llm, GenerationParams(**p), GenerationConfig(**c), save_dir=job["out"])
if not getattr(r, "success", False):
    print("MEDIT_ERR " + json.dumps(str(getattr(r, "error", None) or getattr(r, "status_message", "failed"))), flush=True)
    sys.exit(3)
print("MEDIT_OUT " + json.dumps([a.get("path") for a in r.audios if a.get("path")]), flush=True)
"""


class AceError(RuntimeError):
    pass


def _home() -> Path:
    return Path(os.environ.get("MEDIT_HOME") or (Path.home() / ".medit"))


def cartella() -> Path:
    return _home() / "acestep"


def radice() -> Path:
    """Il sorgente di ACE-Step (dove stanno ``acestep/`` e ``checkpoints/``)."""
    if env := os.environ.get("MEDIT_ACESTEP_ROOT"):
        return Path(env)
    return cartella() / "ACE-Step-1.5"


def python() -> str | None:
    if env := os.environ.get("MEDIT_ACESTEP_PYTHON"):
        return env if Path(env).is_file() else None
    for p in (radice() / ".venv" / "Scripts" / "python.exe", radice() / ".venv" / "bin" / "python"):
        if p.is_file():
            return str(p)
    return None


def config() -> dict:
    try:
        cfg = json.loads((_home() / "acestep.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    cfg.setdefault("lm", "auto")            # "auto" | "" (mai) | nome del modello linguistico
    cfg.setdefault("offload", "auto")       # "auto" (sotto 20 GB di VRAM) | true | false
    cfg.setdefault("quantization", "")      # "" | "int8_weight_only"
    cfg.setdefault("steps_vocals", 32)      # il modello base vuole piu' passi del turbo
    return cfg


def _scaricato(nome: str) -> bool:
    d = radice() / "checkpoints" / nome
    return d.is_dir() and any(d.glob("*.safetensors"))


def stato() -> dict:
    py = python()
    out = {"ok": bool(py), "python": py, "root": str(radice()),
           "models": {"song": _scaricato(MODELLO_SONG), "vocals": _scaricato(MODELLO_VOCALS)}}
    if not py:
        out["hint"] = ("install ACE-Step 1.5 from medit (AI panel > Install ACE-Step, or `medit acestep install`): "
                       "~6 GB of Python packages and ~5 GB of song models; the vocals-over-a-backing model "
                       "(~5 GB more) downloads on first use. No ComfyUI needed; an NVIDIA GPU with 4 GB+ helps")
    elif not out["models"]["song"]:
        out["note"] = "the models download on first use (several GB, a few minutes)"
    return out


# --------------------------------------------------------------------------
# installazione
# --------------------------------------------------------------------------


def _uv(stampa) -> list[str]:
    """Il comando di uv: quello sul PATH, o uno installato con pip in ~/.medit/acestep/tools."""
    if u := shutil.which("uv"):
        return [u]
    tools = cartella() / "tools"
    trovati = list(tools.rglob("uv.exe" if os.name == "nt" else "uv")) if tools.is_dir() else []
    if not trovati:
        stampa("installing uv (the Python package manager ACE-Step uses)")
        _esegui([sys.executable, "-m", "pip", "install", "--target", str(tools), "uv"], stampa)
        trovati = [p for p in tools.rglob("uv.exe" if os.name == "nt" else "uv") if p.is_file()]
    if not trovati:
        raise AceError("could not install uv: install it from https://docs.astral.sh/uv/ and retry")
    return [str(trovati[0])]


def _esegui(cmd: list[str], stampa, cwd: Path | None = None) -> None:
    stampa("$ " + " ".join(cmd))
    try:
        p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except OSError as exc:
        raise AceError(f"cannot run {cmd[0]}: {exc}") from exc
    for riga in p.stdout:   # type: ignore[union-attr]
        stampa(riga.decode("utf-8", "replace").rstrip())
    if p.wait() != 0:
        raise AceError(f"failed: {' '.join(cmd)}")


def _sorgente(stampa) -> None:
    r = radice()
    if (r / "pyproject.toml").is_file():
        stampa(f"source already in {r}")
        return
    r.parent.mkdir(parents=True, exist_ok=True)
    if git := shutil.which("git"):
        _esegui([git, "clone", "--depth", "1", REPO + ".git", str(r)], stampa)
        return
    stampa(f"downloading {ZIP}")
    with urllib.request.urlopen(ZIP, timeout=600) as resp:
        dati = resp.read()
    with zipfile.ZipFile(io.BytesIO(dati)) as z:
        tmp = r.parent / f"~{uuid.uuid4().hex[:6]}"
        z.extractall(tmp)
        dentro = next(tmp.iterdir())
        shutil.move(str(dentro), str(r))
        shutil.rmtree(tmp, ignore_errors=True)


def installa(stampa=print, scarica_modelli: bool = True) -> dict:
    """Sorgente + ambiente (``uv sync``) + i modelli per le canzoni. Si puo' rilanciare: rifa' solo
    quello che manca."""
    _sorgente(stampa)
    _esegui([*_uv(stampa), "sync"], stampa, cwd=radice())
    if not python():
        raise AceError(f"uv sync finished but there is no Python in {radice() / '.venv'}")
    if scarica_modelli:
        scarica("song", stampa)
    return stato()


def scarica(cosa: str = "song", stampa=print) -> dict:
    """Scarica in anticipo i pesi (``song`` = turbo + VAE + codificatore; ``vocals`` = modello base)."""
    py = python()
    if not py:
        raise AceError(stato()["hint"])
    cmd = [py, "-m", "acestep.model_downloader"]
    if cosa == "vocals":
        cmd += ["--model", MODELLO_VOCALS]
    elif cosa != "song":
        raise AceError("download song or vocals")
    _esegui(cmd, stampa, cwd=radice())
    return stato()


# --------------------------------------------------------------------------
# generazione
# --------------------------------------------------------------------------


def _lingua(language: str) -> str:
    return language if language in LINGUE else "unknown"


def parametri_song(tags: str, lyrics: str, seconds: float, bpm: float, keyscale: str, time_sig: int,
                   language: str, seed: int, instrumental: bool = False) -> dict:
    return {"task_type": "text2music", "caption": tags, "lyrics": lyrics or "[Instrumental]",
            "instrumental": instrumental, "bpm": round(bpm), "keyscale": keyscale,
            "timesignature": str(time_sig), "duration": float(seconds), "vocal_language": _lingua(language),
            "inference_steps": 8, "shift": 3.0, "seed": int(seed), "thinking": True}


def parametri_vocals(src: str, tags: str, lyrics: str, bpm: float, keyscale: str, time_sig: int, language: str,
                     seed: int, steps: int, track: str = "vocals") -> dict:
    """lego: "Generate the VOCALS track based on the audio context:" (il codice mette il nome in
    maiuscolo). La durata e' quella della base."""
    if track not in TRACCE:
        raise AceError(f"track must be one of {', '.join(TRACCE)}")
    return {"task_type": "lego", "src_audio": src,
            "instruction": f"Generate the {track.upper()} track based on the audio context:",
            "caption": tags, "global_caption": tags, "lyrics": lyrics, "bpm": round(bpm),
            "keyscale": keyscale, "timesignature": str(time_sig), "vocal_language": _lingua(language),
            "inference_steps": int(steps), "guidance_scale": 7.0, "shift": 1.0, "seed": int(seed),
            "thinking": False}


def esegui(model: str, params: dict, outdir: Path, timeout: float = 4 * 3600.0) -> tuple[Path, dict]:
    """Un lavoro nell'ambiente di ACE-Step: (file audio prodotto, informazioni sul motore)."""
    py = python()
    if not py:
        raise AceError(stato()["hint"])
    cfg = config()
    outdir.mkdir(parents=True, exist_ok=True)
    off = cfg["offload"]
    job = {"root": str(radice()), "model": model, "params": params, "out": str(outdir),
           "lm": cfg["lm"], "offload": off if isinstance(off, bool) else "auto",
           "quantization": cfg["quantization"]}
    jf = outdir / f"job_{uuid.uuid4().hex[:6]}.json"
    jf.write_text(json.dumps(job), encoding="utf-8")
    try:
        p = subprocess.run([py, "-c", _SCRIPT, str(jf)], cwd=str(radice()), capture_output=True, timeout=timeout, check=False,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired as exc:
        raise AceError("ACE-Step took too long") from exc
    except OSError as exc:
        raise AceError(f"cannot start ACE-Step: {exc}") from exc
    finally:
        jf.unlink(missing_ok=True)
    out = (p.stdout or b"").decode("utf-8", "replace")
    log = out + "\n" + (p.stderr or b"").decode("utf-8", "replace")
    try:
        (outdir / "acestep.log").write_text(log, encoding="utf-8")
    except OSError:
        pass
    info: dict = {}
    files: list[str] = []
    errore = ""
    for riga in out.splitlines():
        if riga.startswith("MEDIT_INFO "):
            info.update(json.loads(riga[11:]))
        elif riga.startswith("MEDIT_OUT "):
            files = json.loads(riga[10:])
        elif riga.startswith("MEDIT_ERR "):
            errore = json.loads(riga[10:])
    files = [f for f in files if f and Path(f).is_file()]
    if not files:
        motivo = errore or log.strip()[-700:] or f"exit code {p.returncode}"
        if "out of memory" in log.lower():
            motivo += " — out of GPU memory: try a shorter section"
        raise AceError(f"ACE-Step failed: {motivo}")
    return Path(files[0]), info


def generate_song(tags: str, lyrics: str, seconds: float, bpm: float, keyscale: str, time_sig: int,
                  language: str, seed: int, outdir: Path, instrumental: bool = False) -> tuple[Path, dict]:
    return esegui(MODELLO_SONG, parametri_song(tags, lyrics, seconds, bpm, keyscale, time_sig, language, seed,
                                               instrumental), outdir)


def generate_vocals(src: Path, tags: str, lyrics: str, bpm: float, keyscale: str, time_sig: int, language: str,
                    seed: int, outdir: Path, track: str = "vocals") -> tuple[Path, dict]:
    steps = int(config()["steps_vocals"])
    return esegui(MODELLO_VOCALS, parametri_vocals(str(src), tags, lyrics, bpm, keyscale, time_sig, language, seed,
                                                   steps, track), outdir)


__all__ = ["AceError", "generate_song", "generate_vocals", "installa", "scarica", "stato"]
