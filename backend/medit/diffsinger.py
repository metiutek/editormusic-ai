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


def _conf_file() -> Path:
    return Path(os.environ.get("MEDIT_HOME") or Path.home() / ".medit") / "singer.json"


def _conf() -> dict:
    try:
        v = json.loads(_conf_file().read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _salva_conf(conf: dict) -> None:
    try:
        _conf_file().parent.mkdir(parents=True, exist_ok=True)
        _conf_file().write_text(json.dumps(conf, indent=1), encoding="utf-8")
    except OSError:
        pass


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
import contextlib, json, os, sys, time
import numpy as np, onnxruntime as ort, soundfile as sf, yaml
ROOT = sys.argv[1]
DML = "DmlExecutionProvider" in ort.get_available_providers()
def cfg(p):
    with open(p, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}
def _so():
    so = ort.SessionOptions(); so.log_severity_level = 3
    return so
# la GPU: DirectML prende la scheda 0, che sui portatili e' l'integrata (Iris Xe: 3 volte piu' lenta
# della GTX misurata). Se medit non la sa ancora, si prova ogni scheda sul vocoder e si tiene la piu' veloce.
def scegli_gpu():
    if not DML:
        return None
    if os.environ.get("MEDIT_SINGER_DEVICE", "") not in ("", "auto"):
        v = os.environ["MEDIT_SINGER_DEVICE"]
        return None if v == "cpu" else int(v)
    vd = os.path.join(ROOT, cfg(os.path.join(ROOT, "dsconfig.yaml")).get("vocoder") or "dsvocoder")
    vp = os.path.join(vd, cfg(os.path.join(vd, "vocoder.yaml")).get("model", "model.onnx"))
    mel = np.random.default_rng(0).normal(-5, 1, (1, 300, int(cfg(os.path.join(ROOT, "dsconfig.yaml")).get("num_mel_bins", 128)))).astype(np.float32)
    f0 = np.full((1, 300), 220.0, dtype=np.float32)
    tempi = {}
    for dev in range(4):
        try:
            # una scheda che non c'e': onnxruntime lo scrive su stdout (il canale delle risposte) e
            # ripiega sulla CPU senza eccezione
            with contextlib.redirect_stdout(sys.stderr):
                s = ort.InferenceSession(vp, _so(), providers=[("DmlExecutionProvider", {"device_id": dev})])
            if s.get_providers()[0] != "DmlExecutionProvider":
                break
            s.run(None, {"mel": mel, "f0": f0})
            t = time.time(); s.run(None, {"mel": mel, "f0": f0}); tempi[dev] = time.time() - t
        except Exception:
            break
    return min(tempi, key=tempi.get) if tempi else None
GPU = scegli_gpu()
PROV = ([("DmlExecutionProvider", {"device_id": GPU})] if GPU is not None else []) + ["CPUExecutionProvider"]
class Sess:
    # un modello su GPU (DirectML) se ci gira; al primo errore lo si ricarica sulla CPU e si riprova
    def __init__(self, p):
        self.p = p; self.cpu = False; self.s = self._apri(PROV)
    def _apri(self, prov):
        with contextlib.redirect_stdout(sys.stderr):    # stdout e' solo per le risposte JSON
            try:
                return ort.InferenceSession(self.p, _so(), providers=prov)
            except Exception:
                self.cpu = True
                return ort.InferenceSession(self.p, _so(), providers=["CPUExecutionProvider"])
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
# durata dei fonemi e intonazione cantate dal voicebank stesso (come OpenUtau): attacchi, code,
# scavalcamenti e vibrato di un cantante vero invece delle regole fisse di medit
def predittore(sub, chiave):
    d = os.path.join(ROOT, sub)
    if not os.path.exists(os.path.join(d, "dsconfig.yaml")):
        return None
    c = cfg(os.path.join(d, "dsconfig.yaml"))
    return {"ling": sess(os.path.join(d, c["linguistic"])), "net": sess(os.path.join(d, c[chiave])),
            "fon": json.load(open(os.path.join(d, c["phonemes"]), encoding="utf-8")), "spk": emb(d, c)}
PDUR = predittore("dsdur", "dur"); PPIT = predittore("dspitch", "pitch")
print(json.dumps({"ready": True, "providers": [p if isinstance(p, str) else p[0] for p in PROV], "gpu": GPU,
                  "natural": bool(PDUR and PPIT), "sr": SR, "frame_s": FR, "phonemes": sorted(fon)}), flush=True)
def frame(durate_s):
    acc, out, prec = 0.0, [], 0
    for d in durate_s:
        acc += d; k = int(round(acc / FR)); out.append(max(1, k - prec)); prec += out[-1]
    return np.array(out, dtype=np.int64)
def tile(v, n):
    return np.tile(v, (1, n, 1)).astype(np.float32)
def durate_naturali(job, sim, lang):
    # parole alla DiffSinger: ognuna parte dalla vocale sulla nota (o da SP/AP), le consonanti
    # iniziali stanno nella parola prima. Il modello decide le durate, poi si riscalano sulla parola.
    wdiv = np.array(job["words"], dtype=np.int64); wdur = frame(job["word_dur_s"])
    tok = np.array([[PDUR["fon"][p] for p in sim]], dtype=np.int64)
    enc, mask = PDUR["ling"].run(None, {"tokens": tok, "languages": lang, "word_div": wdiv[None, :], "word_dur": wdur[None, :]})
    f = {"encoder_out": enc, "x_masks": mask, "ph_midi": np.array([job["ph_midi"]], dtype=np.int64)}
    if PDUR["spk"] is not None: f["spk_embed"] = tile(PDUR["spk"], len(sim))
    pred = np.maximum(PDUR["net"].run(None, {k: v for k, v in f.items() if k in nomi(PDUR["net"])})[0].reshape(-1), 1e-3)
    out, i = [], 0
    for n, w in zip(wdiv, wdur):
        p = pred[i:i + n]; i += n
        c = np.round(np.cumsum(p / p.sum() * w)).astype(np.int64)
        d = np.diff(np.concatenate([[0], c]))
        while (d < 1).any() and d.sum() > len(d):   # ogni fonema almeno un frame: si presta dal piu' lungo
            d[np.argmin(d)] += 1; d[np.argmax(d)] -= 1
        out.extend(int(x) for x in d)
    return np.array(out, dtype=np.int64)
def intonazione_naturale(job, sim, lang, dur, T, f0_medit):
    tok = np.array([[PPIT["fon"][p] for p in sim]], dtype=np.int64)
    enc, _ = PPIT["ling"].run(None, {"tokens": tok, "languages": lang, "ph_dur": dur[None, :]})
    nd = frame([d for _, d in job["notes"]]); nd[-1] += T - int(nd.sum())
    if nd[-1] < 1:
        nd = np.maximum(nd, 1); nd[np.argmax(nd)] -= int(nd.sum()) - T
    f = {"encoder_out": enc, "ph_dur": dur[None, :], "note_midi": np.array([[m for m, _ in job["notes"]]], dtype=np.float32),
         "note_dur": nd[None, :], "pitch": f0_medit[None, :].astype(np.float32),
         "expr": np.full((1, T), float(job.get("expr", 1.0)), dtype=np.float32), "retake": np.ones((1, T), dtype=bool)}
    f.update(passi(PPIT["net"], 1.0, int(job.get("pitch_steps", 10))))
    if PPIT["spk"] is not None: f["spk_embed"] = tile(PPIT["spk"], T)
    return PPIT["net"].run(None, {k: v for k, v in f.items() if k in nomi(PPIT["net"])})[0].reshape(-1)[:T]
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
    naturale = bool(job.get("words") and PDUR and PPIT)
    if naturale:
        dur = durate_naturali(job, sim, lang)
        T = int(dur.sum())   # le parole arrotondate a frame possono differire di uno dai fonemi
        f0 = np.interp(np.arange(T) * FR, np.arange(len(job["f0"])) * job["frame_s"], job["f0"]).astype(np.float32)
        if job.get("pitch_model", True):
            midi = (12 * np.log2(np.maximum(f0, 1.0) / 440.0) + 69).astype(np.float32)
            pp = intonazione_naturale(job, sim, lang, dur, T, midi)
            f0 = (440.0 * 2.0 ** ((pp - 69.0) / 12.0)).astype(np.float32)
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
    return {"out": job["out"], "frames": T, "seconds": round(time.time() - t0, 3), "natural": naturale}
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
        conf = _conf()
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        if "MEDIT_SINGER_DEVICE" not in env and "device" in conf:
            env["MEDIT_SINGER_DEVICE"] = str(conf["device"])
        self.p = subprocess.Popen([str(py), "-c", _WORKER, str(cartella_vb)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                  env=env)
        riga = self._riga()
        if not riga:
            err = self.p.stderr.read()[-1500:]   # type: ignore[union-attr]
            raise SingerError(f"the singing engine did not start: {err.strip() or 'no output'}")
        self.info = json.loads(riga)
        if "device" not in conf and "MEDIT_SINGER_DEVICE" not in os.environ:
            # la scheda piu' veloce l'ha misurata il worker: la prossima volta si parte da quella
            _salva_conf({**conf, "device": "cpu" if self.info.get("gpu") is None else self.info["gpu"]})
        self.inventario = set(self.info["phonemes"])
        self.lock = threading.Lock()

    def canta(self, job: dict) -> dict:
        with self.lock:
            if self.p.poll() is not None:
                raise SingerError("the singing engine stopped")
            self.p.stdin.write(json.dumps(job) + "\n")   # type: ignore[union-attr]
            self.p.stdin.flush()   # type: ignore[union-attr]
            r = json.loads(self._riga() or '{"error": "no answer"}')
        if "error" in r:
            raise SingerError(r["error"])
        return r

    def _riga(self) -> str:
        """La prossima riga JSON del worker: quello che una libreria stampa da se' si salta."""
        while True:
            riga = self.p.stdout.readline()   # type: ignore[union-attr]
            if not riga or riga.lstrip().startswith("{"):
                return riga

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
    n_atteso = int(round(durata * sr))
    pt_voce = pt
    timbro = timbro_di(par)
    sposta = _ottava(pt, par) if timbro else 0
    if sposta:
        # il voicebank canta dove sta bene (Chiaki: una voce femminile), RVC riporta giu' la voce
        pt = {**pt, "f0": np.asarray(pt["f0"], dtype=float) + sposta,
              "note": [(m + sposta, a, b) for m, a, b in pt.get("note", [])]}
    seq: list[list] = []
    parola: list[bool] = []          # il fonema apre una parola (alla DiffSinger: SP/AP o vocale sulla nota)
    t = 0.0
    inizio = pt["fonemi"][0][1] if pt["fonemi"] else 0.0
    attacchi = [a for _, a, _ in pt.get("note", [])]

    def metti(sim: str, d: float, apre: bool) -> None:
        seq.append([sim, d])
        parola.append(apre or not parola)

    if pt.get("respiro") and inizio > 0.15:
        ap = min(0.3, inizio - 0.05)
        if inizio - ap - 0.03 > 0.01:
            metti("SP", inizio - ap - 0.03, True)
        metti("AP", ap, True)
        t = inizio - 0.03
    for ph, a, b in pt["fonemi"]:
        if a > t + 1e-3:
            if seq and seq[-1][0] == "SP":
                seq[-1][1] += a - t
            else:
                metti("SP", a - t, True)
        elif a < t - 1e-3 and seq:   # sovrapposizioni minime: si accorcia il precedente
            seq[-1][1] = max(0.01, seq[-1][1] - (t - a))
        sulla_nota = ph in _VOCALI and any(abs(a - x) < 0.012 for x in attacchi)
        metti(simbolo(ph, lingua, w.inventario), max(0.01, b - a), sulla_nota)
        t = b
    if durata > t:
        metti("SP", durata - t, True)
    hz = 440.0 * 2.0 ** ((np.asarray(pt["f0"]) - 69.0) / 12.0)
    # con un timbro RVC il genere sposta le formanti dopo la conversione: il voicebank resta naturale
    job = {"phonemes": seq, "f0": hz.tolist(), "frame_s": fr,
           "gender": 0.0 if timbro else float(par.get("gender", 0.0)) * 0.5, "velocity": 1.0,
           "breathiness": (float(par.get("breath", 0.15)) - 0.15) * 20.0,
           "steps": int(par.get("quality", 10) or 10), "depth": 1.0}
    naturale = bool(par.get("natural", True)) and bool(pt.get("note")) and w.info.get("natural")
    if naturale:
        job.update(_parole(seq, parola, pt, fr))
        job["expr"] = float(par.get("expression", 1.0))
        # rap: i tempi del voicebank si', la sua intonazione no (canterebbe): resta la curva di parlato
        job["pitch_model"] = str(par.get("style", "sing")) != "rap"
    with tempfile.TemporaryDirectory() as tmp:
        job["out"] = os.path.join(tmp, "frase.wav")
        w.canta(job)
        y, sr_vb = sf.read(job["out"], dtype="float64")
        if timbro:
            from . import voce
            dst = Path(tmp) / "timbro.wav"
            try:
                voce.converti_frase(Path(job["out"]), dst, timbro, pitch=-sposta,
                                    formant_shift=float(par.get("gender", 0.0)) * 4.0)
            except voce.VoceError as exc:
                raise SingerError(f"voice model {timbro!r}: {exc}") from exc
            prima = y.mean(axis=1) if y.ndim > 1 else y
            y, sr_vb = sf.read(dst, dtype="float64")
            y = y.mean(axis=1) if y.ndim > 1 else y
            # RVC ha il suo livello: si torna a quello del voicebank (i livelli dei suoni sono tarati)
            rms = lambda v: float(np.sqrt(np.mean(v ** 2))) + 1e-9   # noqa: E731
            y = y * (rms(prima) / rms(y))
    if y.ndim > 1:
        y = y.mean(axis=1)
    if sr_vb != sr:
        g = np.gcd(int(sr), int(sr_vb))
        y = resample_poly(y, int(sr) // g, int(sr_vb) // g)
    # stessa lunghezza della partitura (RVC arrotonda a modo suo)
    y = np.pad(y, (0, max(0, n_atteso - len(y))))[:n_atteso] if timbro else y
    pt = pt_voce
    # energia di medit (velocity, accenti, fine frase) sopra a quella del modello
    en = np.interp(np.arange(len(y)) / sr, np.arange(len(pt["energia"])) * fr, pt["energia"])
    if naturale:
        # le code e gli attacchi li decide il cantante: medit dosa solo il volume delle note, senza
        # chiudere la voce fuori dalle note (prima tagliava le code a -30 dB)
        en = np.maximum(en, float(np.max(pt["energia"])) - 4.0)
    return y * 10.0 ** (np.maximum(en, -30.0) / 20.0) * 0.8


_VOCALI = ("a", "e", "E", "i", "o", "O", "u")     # canto.VOCALI_FON (canto importa questo modulo)


def timbro_di(par: dict) -> str:
    """Il modello RVC che da' la voce: ``auto`` = quello scelto in ~/.medit/singer.json, se no il
    primo modello di Applio; vuoto (o nessun modello) = la voce del voicebank."""
    t = str(par.get("timbre") or "").strip()
    if t != "auto":
        return t
    from . import voce
    nomi = [m["name"] for m in voce.modelli()]
    pref = _conf().get("timbre")
    return pref if pref in nomi else (nomi[0] if nomi else "")


def _ottava(pt: dict, par: dict) -> int:
    """Di quanto sale il voicebank prima di RVC: un'ottava se la frase sta sotto la sua zona comoda
    (Chiaki: da Sol3 in su), cosi' non canta mai in fondo alla sua estensione."""
    if "timbre_shift" in par:
        return int(par["timbre_shift"])
    rap = str(par.get("style", "sing")) == "rap"       # in rap conta la curva di parlato, non le note
    note = ([] if rap else [m for m, _, _ in pt.get("note", [])]) or list(np.asarray(pt["f0"]))
    return 12 if float(np.median(note)) < 62 else 0


def _parole(seq: list[list], apre: list[bool], pt: dict, fr: float) -> dict:
    """Quello che servono i modelli di durata e intonazione: fonemi per parola, durata delle parole,
    nota di ogni fonema, e le note con le pause in mezzo (che coprono tutta la frase)."""
    words, wdur = [], []
    for (_, d), a in zip(seq, apre):
        if a or not words:
            words.append(0)
            wdur.append(0.0)
        words[-1] += 1
        wdur[-1] += d
    f0 = np.asarray(pt["f0"], dtype=float)
    ph_midi, t = [], 0.0
    for _, d in seq:
        i = min(len(f0) - 1, int((t + d / 2) / fr))
        ph_midi.append(int(round(f0[i])))
        t += d
    totale = sum(d for _, d in seq)
    note, cur = [], 0.0
    for m, a, b in pt["note"]:
        a = max(a, cur)
        if b <= a:
            continue
        if a > cur + 1e-3:
            note.append([float(m), a - cur])     # pausa: l'altezza della nota che arriva
        note.append([float(m), b - a])
        cur = b
    if totale > cur + 1e-3:
        note.append([note[-1][0] if note else 60.0, totale - cur])
    return {"words": words, "word_dur_s": wdur, "ph_midi": ph_midi, "notes": note}
