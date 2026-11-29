"""Cosa c'e' di IA su questa macchina e chi fa cosa.

- canzone con voce da stile + testo (text to music): ComfyUI con ACE-Step 1.5,
  ACE-Step 1.5 installato da medit (senza ComfyUI), oppure ElevenLabs Music;
- voce cantata sopra una base gia' esistente (text to sing): ACE-Step 1.5 di
  medit (compito "lego"), oppure ComfyUI (audio -> audio, poi la voce si separa);
- loop, strumenti, effetti sonori: ComfyUI con Stable Audio Open, ACE-Step di
  medit (strumentale), oppure Replicate / ElevenLabs;
- stem: Demucs; voce dell'utente: Applio; audio -> MIDI: sempre (numpy).

``backend="auto"`` usa un motore locale se c'e', altrimenti un servizio in rete
solo se l'utente l'ha reso predefinito: niente spese a sorpresa.
"""

from __future__ import annotations

from . import ace, cloud, comfy, diffsinger, separa, uvr, voce

BACKENDS = ("auto", "comfyui", "acestep", "elevenlabs", "replicate")
# chi sa fare cosa (i servizi in rete non prendono una base audio)
CAPACI = {"song": {"comfyui", "acestep", "elevenlabs", "replicate"},
          "sound": {"comfyui", "acestep", "elevenlabs", "replicate"},
          "vocals": {"comfyui", "acestep"}}


class AIError(RuntimeError):
    pass


def status(check_comfy: bool = True) -> dict:
    c = comfy.status() if check_comfy else {"ok": None, "url": comfy.config()["url"]}
    cl = cloud.stato()
    a = ace.stato()
    pronti = [k for k, v in cl["services"].items() if v["ready"]]
    return {
        "song": {"comfyui": bool(c.get("song_model")), "acestep": a["ok"],
                 "cloud": [k for k in pronti if cl["services"][k]["vocals"]]},
        "vocals": {"acestep": a["ok"], "comfyui": bool(c.get("song_model"))},
        "sound": {"comfyui": bool(c.get("audio_model")), "acestep": a["ok"], "cloud": pronti},
        "comfyui": c, "acestep": a, "cloud": cl, "stems": separa.stato(), "uvr": uvr.stato(), "voice": voce.stato(),
        "applio_ui": voce.ui_stato(), "singer": diffsinger.stato(),
        "audio_to_midi": {"ok": True, "modes": ["melody", "drums"]},
    }


def scegli(backend: str, cosa: str) -> str:
    """Il motore da usare per ``cosa`` (song | sound | vocals)."""
    if backend not in BACKENDS:
        raise AIError(f"backend must be one of {', '.join(BACKENDS)}")
    if backend != "auto":
        if backend not in CAPACI[cosa]:
            raise AIError(f"{backend} cannot do this: vocals over a backing track need a local engine "
                          "(backend='acestep' or 'comfyui')")
        if backend in cloud.SERVIZI and not cloud.chiave(backend):
            raise AIError(f"no {cloud.SERVIZI[backend]['nome']} key: add it in AI services (stays on this computer)")
        if backend == "acestep" and not ace.python():
            raise AIError("ACE-Step is not installed: " + ace.stato()["hint"])
        return backend
    comfy_ok = comfy.available()
    st = comfy.status() if comfy_ok else {"ok": False, "url": comfy.config()["url"]}
    modello_comfy = st.get("audio_model" if cosa == "sound" else "song_model")
    # la voce su una base: il "lego" di ACE-Step e' quello vero, ComfyUI ci arriva per approssimazione
    ordine = ["acestep", "comfyui"] if cosa == "vocals" else ["comfyui", "acestep"]
    for m in ordine:
        if m == "comfyui" and modello_comfy:
            return "comfyui"
        if m == "acestep" and ace.python():
            return "acestep"
    d = cloud.predefinito()
    if d and d in CAPACI[cosa]:
        return d
    motivi = []
    if not st["ok"]:
        motivi.append(f"ComfyUI is not running at {st['url']}")
    else:
        motivi.append(st.get("audio_hint" if cosa == "sound" else "song_hint") or "")
    motivi.append(ace.stato()["hint"])
    if cosa != "vocals":
        motivi.append("or add an ElevenLabs / Replicate key in AI services and make it the default "
                      "(or pass backend='elevenlabs' / 'replicate' explicitly)")
    raise AIError("no AI engine available: " + "; ".join(m for m in motivi if m))
