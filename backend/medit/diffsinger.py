"""Motore di canto DiffSinger: voicebank ONNX (come quelli di OpenUtau) cantati da medit.

- **Ambiente a parte** (``~/.medit/singer-env``): onnxruntime (DirectML su Windows: va su
  qualunque GPU), numpy, pyyaml, soundfile. medit lo crea con ``medit singer install``.
- **Voicebank** in ``~/.medit/singers/<nome>/`` (la cartella con ``dsconfig.yaml``). Chiaki si
  scarica dalla pagina ufficiale (i suoi termini vietano di ridistribuirlo: ognuno lo prende da
  li'), qualunque altro voicebank DiffSinger si copia nella cartella.
- **Un worker per voicebank**: un processo che carica i modelli una volta e canta una frase per
  richiesta (righe JSON su stdin/stdout). medit gli passa fonemi con le durate e la curva di
  intonazione gia' decise (``canto.partitura``): respiro e tensione li predice il modello di
  varianza del voicebank.
"""

from __future__ import annotations

import atexit
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

CHIAKI_URL = "https://huggingface.co/chiakic/chiaki-diffsinger/resolve/main/Chiaki.zip"
CHIAKI_SHA = "https://huggingface.co/chiakic/chiaki-diffsinger/resolve/main/SHA256SUMS"
CHIAKI_PAGINA = "https://huggingface.co/chiakic/chiaki-diffsinger"
CHIAKI_TERMINI = ("free to use for songs, also commercially, with the credit \"Vocal: Chiaki\"; the voicebank "
                  "itself may not be redistributed or modified (terms: https://chiaki.ch)")


class SingerError(RuntimeError):
    """Motore o voicebank mancanti, o una frase che non si e' potuta cantare."""


def cartella() -> Path:
    return Path(os.environ.get("MEDIT_SINGERS") or Path.home() / ".medit" / "singers")


def python() -> Path:
    if p := os.environ.get("MEDIT_SINGER_PYTHON"):
        return Path(p)
    env = Path.home() / ".medit" / "singer-env"
    return env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def voicebank() -> dict[str, Path]:
    """I voicebank installati: nome -> cartella con dsconfig.yaml (anche un livello piu' sotto)."""
    out: dict[str, Path] = {}
    base = cartella()
    if not base.is_dir():
        return out
    for d in sorted(base.iterdir()):
        if not d.is_dir():
            continue
        for c in (d, *sorted(x for x in d.iterdir() if x.is_dir())):
            if (c / "dsconfig.yaml").is_file() and (c / "dsvocoder").is_dir():
                out[d.name] = c
                break
    return out


def stato() -> dict:
    py = python()
    vb = voicebank()
    out = {"ok": py.is_file() and bool(vb), "python": str(py), "env": py.is_file(), "voicebanks": sorted(vb)}
    if not out["ok"]:
        out["hint"] = ("install the singing engine from medit (Compose > Sing > Install a singing voice, or "
                       "`medit singer install`): a small Python environment with onnxruntime (~60 MB) and the "
                       f"Chiaki voicebank (~450 MB, {CHIAKI_TERMINI})")
    return out


# --------------------------------------------------------------------------
# installazione
# --------------------------------------------------------------------------


def _esegui(cmd: list[str], stampa) -> None:
    stampa("$ " + " ".join(cmd))
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except OSError as exc:
        raise SingerError(f"cannot run {cmd[0]}: {exc}") from exc
    for riga in p.stdout:   # type: ignore[union-attr]
        stampa(riga.decode("utf-8", "replace").rstrip())
    if p.wait() != 0:
        raise SingerError(f"failed: {' '.join(cmd)}")


def installa_ambiente(stampa=print) -> None:
    py = python()
    if not py.is_file():
        env = py.parent.parent
        stampa(f"creating the singing environment in {env}")
        _esegui([sys.executable, "-m", "venv", str(env)], stampa)
    ort = "onnxruntime-directml" if os.name == "nt" else "onnxruntime"
    _esegui([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", ort, "numpy", "pyyaml",
             "soundfile"], stampa)


def _estrai(dati: bytes, dest: Path) -> None:
    """Estrae uno zip scaricato senza lasciargli scrivere fuori da ``dest``."""
    dest.mkdir(parents=True, exist_ok=True)
    radice = dest.resolve()
    with zipfile.ZipFile(io.BytesIO(dati)) as z:
        for m in z.infolist():
            bersaglio = (dest / m.filename).resolve()
            if radice not in (bersaglio, *bersaglio.parents):
                raise SingerError(f"unsafe path in the archive: {m.filename}")
        z.extractall(dest)


def scarica_chiaki(stampa=print) -> Path:
    """Chiaki dalla pagina ufficiale, con il controllo dello SHA-256 pubblicato accanto."""
    dest = cartella() / "chiaki"
    if "chiaki" in voicebank():
        stampa(f"Chiaki already in {dest}")
        return dest
    stampa(f"downloading Chiaki (~450 MB) from {CHIAKI_PAGINA}")
    with urllib.request.urlopen(CHIAKI_SHA, timeout=60) as r:
        atteso = r.read().decode().split()[0].lower()
    with urllib.request.urlopen(CHIAKI_URL, timeout=1800) as r:
        dati = r.read()
    if hashlib.sha256(dati).hexdigest() != atteso:
        raise SingerError("the Chiaki download is damaged (checksum mismatch): retry")
    _estrai(dati, dest)
    stampa(f"Chiaki installed in {dest}. Credit your songs: \"Vocal: Chiaki\"")
    return dest


def installa(stampa=print, chiaki: bool = True) -> dict:
    installa_ambiente(stampa)
    if chiaki:
        scarica_chiaki(stampa)
    return stato()


# --------------------------------------------------------------------------
# fonemi di medit -> simboli del voicebank
# --------------------------------------------------------------------------

# i nostri fonemi (canto.fonemi_it) nei simboli italiani dei voicebank multilingua (it/...)
_IT = {"a": "a", "e": "e", "E": "e", "i": "i", "o": "o", "O": "o", "u": "u", "j": "y", "w": "w",
       "p": "p", "b": "b", "t": "t", "d": "d", "k": "k", "g": "g", "f": "f", "v": "v", "s": "s", "z": "z",
       "S": "sh", "ts": "ts", "dz": "dz", "tS": "ch", "dZ": "j", "m": "m", "n": "n", "J": "gn", "l": "l",
       "L": "gl", "r": "r"}


def simbolo(ph: str, lingua: str, inventario: set[str]) -> str:
    """Il simbolo del voicebank per un nostro fonema (``it/ch`` per ``tS``)."""
    for cand in (f"{lingua}/{_IT.get(ph, ph)}", f"it/{_IT.get(ph, ph)}", _IT.get(ph, ph), ph):
        if cand in inventario:
            return cand
    raise SingerError(f"the voicebank has no phoneme for {ph!r} in {lingua!r}")


# --------------------------------------------------------------------------
# il worker
# --------------------------------------------------------------------------

_WORKER = r'''
import json, os, sys, time
import numpy as np, onnxruntime as ort, soundfile as sf, yaml
ROOT = sys.argv[1]
PROV = [p for p in ("DmlExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]
def cfg(p):
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
class Sess:
    # un modello su GPU (DirectML) se ci gira; al primo errore lo si ricarica sulla CPU e si riprova
    def __init__(self, p):
        self.p = p; self.cpu = False; self.s = self._apri(PROV)
    def _apri(self, prov):
        so = ort.SessionOptions(); so.log_severity_level = 3
        try:
            return ort.InferenceSession(self.p, so, providers=prov)
        except Exception:
            self.cpu = True
            return ort.InferenceSession(self.p, so, providers=["CPUExecutionProvider"])
    def get_inputs(self): return self.s.get_inputs()
    def get_outputs(self): return self.s.get_outputs()
    def run(self, out, feed):
        try:
            return self.s.run(out, feed)
        except Exception:
            if self.cpu: raise
            self.cpu = True; self.s = self._apri(["CPUExecutionProvider"])
            return self.s.run(out, feed)
def sess(p):
    return Sess(p)
def nomi(s):
    return {i.name for i in s.get_inputs()}
C = cfg(os.path.join(ROOT, "dsconfig.yaml"))
H = int(C.get("hidden_size", 256)); SR = int(C.get("sample_rate", 44100)); FR = int(C.get("hop_size", 512)) / SR
def emb(base, c):
    return np.fromfile(os.path.join(base, c["speakers"][0] + ".emb"), dtype="<f4")[:H] if c.get("speakers") else None
fon = json.load(open(os.path.join(ROOT, C["phonemes"]), encoding="utf-8"))
lingue = json.load(open(os.path.join(ROOT, C["languages"]), encoding="utf-8")) if C.get("languages") else {}
ac = sess(os.path.join(ROOT, C["acoustic"])); spk = emb(ROOT, C)
vdir = os.path.join(ROOT, C.get("vocoder") or "dsvocoder"); VC = cfg(os.path.join(vdir, "vocoder.yaml"))
voc = sess(os.path.join(vdir, VC.get("model", "model.onnx")))
conv = 1.0
if VC.get("mel_base", "10") != C.get("mel_base", "10"):
    conv = 2.30259 if C.get("mel_base") == "e" else 0.434294
VD = os.path.join(ROOT, "dsvariance"); var = None
if os.path.exists(os.path.join(VD, "dsconfig.yaml")):
    VCF = cfg(os.path.join(VD, "dsconfig.yaml"))
    vling = sess(os.path.join(VD, VCF["linguistic"])); var = sess(os.path.join(VD, VCF["variance"]))
    vfon = json.load(open(os.path.join(VD, VCF["phonemes"]), encoding="utf-8")); vspk = emb(VD, VCF)
    vpred = [k for k in ("energy", "breathiness", "voicing", "tension") if VCF.get("predict_" + k)]
print(json.dumps({"ready": True, "providers": PROV, "sr": SR, "frame_s": FR, "phonemes": sorted(fon)}), flush=True)
def passi(s, depth, steps):
    n = nomi(s); f = {}
    if "depth" in n: f["depth"] = np.array([min(depth, float(C.get("max_depth", depth) or depth))], dtype=np.float32)
    if "steps" in n: f["steps"] = np.array([steps], dtype=np.int64)
    if "speedup" in n: f["speedup"] = np.array([max(1, 1000 // max(1, steps))], dtype=np.int64)
    return f
def canta(job):
    t0 = time.time()
    sim = [p for p, _ in job["phonemes"]]
    acc, dur, prec = 0.0, [], 0
    for _, d in job["phonemes"]:
        acc += d; k = int(round(acc / FR + 0.5)); dur.append(max(1, k - prec)); prec += dur[-1]
    dur = np.array(dur, dtype=np.int64); T = int(dur.sum())
    lang = np.array([[lingue.get(p.split("/")[0], 0) if "/" in p else 0 for p in sim]], dtype=np.int64)
    f0 = np.interp(np.arange(T) * FR, np.arange(len(job["f0"])) * job["frame_s"], job["f0"]).astype(np.float32)
    feed = {"tokens": np.array([[fon[p] for p in sim]], dtype=np.int64), "durations": dur[None, :], "f0": f0[None, :],
            "languages": lang}
    if spk is not None: feed["spk_embed"] = np.tile(spk, (1, T, 1)).astype(np.float32)
    feed["gender"] = np.full((1, T), float(job.get("gender", 0.0)), dtype=np.float32)
    feed["velocity"] = np.full((1, T), float(job.get("velocity", 1.0)), dtype=np.float32)
    curve = {}
    if var is not None:
        lf = {"tokens": np.array([[vfon[p] for p in sim]], dtype=np.int64), "ph_dur": dur[None, :], "languages": lang}
        enc, _ = vling.run(None, {k: v for k, v in lf.items() if k in nomi(vling)})
        vf = {"encoder_out": enc, "ph_dur": dur[None, :],
              "pitch": (12 * np.log2(np.maximum(f0, 1.0) / 440.0) + 69).astype(np.float32)[None, :],
              "retake": np.ones((1, T, len(vpred)), dtype=bool)}
        for k in vpred: vf[k] = np.zeros((1, T), dtype=np.float32)
        if vspk is not None: vf["spk_embed"] = np.tile(vspk, (1, T, 1)).astype(np.float32)
        vf.update(passi(var, 1.0, int(job.get("var_steps", 10))))
        for o, v in zip(var.get_outputs(), var.run(None, {k: v for k, v in vf.items() if k in nomi(var)})):
            curve[o.name.replace("_pred", "")] = v.reshape(-1)[:T]
    for k in ("energy", "breathiness", "voicing", "tension"):
        base = curve.get(k, np.zeros(T, dtype=np.float32)) + float(job.get(k, 0.0))
        lo, hi = (-10, 10) if k == "tension" else (-96, 0)
        feed[k] = np.clip(base, lo, hi).astype(np.float32)[None, :]
    feed.update(passi(ac, float(job.get("depth", 1.0)), int(job.get("steps", 20))))
    mel = ac.run(None, {k: v for k, v in feed.items() if k in nomi(ac)})[0] * conv
    wav = voc.run(None, {"mel": mel.astype(np.float32), "f0": f0[None, :]})[0].reshape(-1)
    sf.write(job["out"], wav, SR, subtype="FLOAT")
    return {"out": job["out"], "frames": T, "seconds": round(time.time() - t0, 3)}
for riga in sys.stdin:
    if riga.strip():
        try:
            r = canta(json.loads(riga))
        except Exception as exc:
            r = {"error": type(exc).__name__ + ": " + str(exc)}
        print(json.dumps(r), flush=True)
'''


class Worker:
    """Il processo che tiene caricato un voicebank."""

    def __init__(self, cartella_vb: Path):
        py = python()
        if not py.is_file():
            raise SingerError(stato()["hint"])
        self.p = subprocess.Popen([str(py), "-c", _WORKER, str(cartella_vb)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                  env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        riga = self.p.stdout.readline()   # type: ignore[union-attr]
        if not riga:
            err = self.p.stderr.read()[-1500:]   # type: ignore[union-attr]
            raise SingerError(f"the singing engine did not start: {err.strip() or 'no output'}")
        self.info = json.loads(riga)
        self.inventario = set(self.info["phonemes"])
        self.lock = threading.Lock()

    def canta(self, job: dict) -> dict:
        with self.lock:
            if self.p.poll() is not None:
                raise SingerError("the singing engine stopped")
            self.p.stdin.write(json.dumps(job) + "\n")   # type: ignore[union-attr]
            self.p.stdin.flush()   # type: ignore[union-attr]
            r = json.loads(self.p.stdout.readline() or '{"error": "no answer"}')   # type: ignore[union-attr]
        if "error" in r:
            raise SingerError(r["error"])
        return r

    def chiudi(self) -> None:
        try:
            self.p.kill()
        except OSError:
            pass


_WORKERS: dict[str, Worker] = {}
_LOCK = threading.Lock()


@atexit.register
def chiudi_tutti() -> None:
    for w in list(_WORKERS.values()):
        w.chiudi()
    _WORKERS.clear()


def worker(nome: str | None = None) -> Worker:
    vb = voicebank()
    if not vb:
        raise SingerError(stato()["hint"])
    nome = nome if nome in vb else next(iter(vb))
    with _LOCK:
        w = _WORKERS.get(nome)
        if w is None or w.p.poll() is not None:
            w = _WORKERS[nome] = Worker(vb[nome])
    return w


def motore(pt: dict, par: dict, sr: int, seme: int = 0) -> np.ndarray:
    """La partitura di ``canto.partitura`` cantata dal voicebank: pause come SP, un respiro AP
    prima della frase se richiesto, intonazione esatta di medit."""
    w = worker(str(par.get("voicebank") or "") or None)
    lingua = str(par.get("language") or "it")
    fr = float(pt["frame"])
    durata = len(pt["f0"]) * fr
    seq: list[list] = []
    t = 0.0
    inizio = pt["fonemi"][0][1] if pt["fonemi"] else 0.0
    if pt.get("respiro") and inizio > 0.15:
        ap = min(0.3, inizio - 0.05)
        if inizio - ap - 0.03 > 0.01:
            seq.append(["SP", inizio - ap - 0.03])
        seq.append(["AP", ap])
        t = inizio - 0.03
    for ph, a, b in pt["fonemi"]:
        if a > t + 1e-3:
            if seq and seq[-1][0] == "SP":
                seq[-1][1] += a - t
            else:
                seq.append(["SP", a - t])
        elif a < t - 1e-3 and seq:   # sovrapposizioni minime: si accorcia il precedente
            seq[-1][1] = max(0.01, seq[-1][1] - (t - a))
        seq.append([simbolo(ph, lingua, w.inventario), max(0.01, b - a)])
        t = b
    if durata > t:
        seq.append(["SP", durata - t])
    hz = 440.0 * 2.0 ** ((np.asarray(pt["f0"]) - 69.0) / 12.0)
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "frase.wav")
        w.canta({"phonemes": seq, "f0": hz.tolist(), "frame_s": fr, "out": out,
                 "gender": float(par.get("gender", 0.0)) * 0.5, "velocity": 1.0,
                 "breathiness": (float(par.get("breath", 0.15)) - 0.15) * 20.0,
                 "steps": int(par.get("quality", 10) or 10), "depth": 1.0})
        y, sr_vb = sf.read(out, dtype="float64")
    if y.ndim > 1:
        y = y.mean(axis=1)
    if sr_vb != sr:
        g = np.gcd(int(sr), int(sr_vb))
        y = resample_poly(y, int(sr) // g, int(sr_vb) // g)
    # energia di medit (velocity, accenti, fine frase) sopra a quella del modello
    en = np.interp(np.arange(len(y)) / sr, np.arange(len(pt["energia"])) * fr, pt["energia"])
    return y * 10.0 ** (np.maximum(en, -30.0) / 20.0) * 0.8
