"""Il processo che ospita i plugin VST3 (``python -m medit.vst_worker``), avviato da ``vst.py``.

Sta da solo per due motivi: un plugin e' codice di altri, che puo' bloccarsi o cadere senza trascinarsi
dietro la canzone; e pedalboard (GPL) resta un programma a parte, facoltativo.

Ogni messaggio, nei due sensi: 4 byte di lunghezza, un JSON, poi ``n`` byte di audio (float32, un canale
dopo l'altro). Finito stdin, finito il processo.
"""

from __future__ import annotations

import json
import os
import struct
import sys


def _leggi(f, n: int) -> bytes:
    b = b""
    while len(b) < n:
        p = f.read(n - len(b))
        if not p:
            raise EOFError
        b += p
    return b


def _numero(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if abs(v) < 1e9 else None               # -inf dB = spento: in JSON non esiste


def _descrivi(pl) -> list[dict]:
    out = []
    for k, p in pl.parameters.items():
        d = {"name": k, "label": str(getattr(p, "name", k)), "unit": str(getattr(p, "label", "") or "")}
        scelte = [str(x) for x in (getattr(p, "valid_values", None) or [])]
        v = getattr(pl, k)
        if isinstance(v, bool) or getattr(p, "type", None) is bool:
            d.update(type="bool", value=bool(v))
        elif getattr(p, "type", None) is str or isinstance(v, str):
            d.update(type="choice", value=str(v), choices=scelte[:200])
        else:
            r = list(getattr(p, "range", None) or (None, None))
            d.update(type="float", value=_numero(v), min=_numero(r[0]), max=_numero(r[1]))
        out.append(d)
    return out


def main() -> None:
    entra, esce = sys.stdin.buffer, os.fdopen(os.dup(sys.stdout.fileno()), "wb")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())    # quello che un plugin stampa non sporca i messaggi
    import numpy as np
    from pedalboard import load_plugin

    vivi: dict[str, object] = {}

    def plugin(d: dict):
        chiave = json.dumps([d["file"], d.get("settings")], sort_keys=True)
        pl = vivi.pop(chiave, None)
        if pl is None:
            pl = load_plugin(d["file"])
            if not getattr(pl, "is_effect", True):
                raise ValueError("it is an instrument, not an effect")
            imp = d.get("settings") or {}
            # il preset del plugin prima, le manopole poi: altrimenti le coprirebbe
            for k in sorted(imp, key=lambda k: k not in ("preset", "program")):
                if k not in pl.parameters:
                    raise ValueError(f"no parameter {k!r}; parameters: {', '.join(list(pl.parameters)[:60])}")
                try:
                    setattr(pl, k, imp[k])
                except Exception as exc:  # noqa: BLE001
                    raise ValueError(f"{k}={imp[k]!r}: {exc}") from exc
            while len(vivi) >= 8:
                vivi.pop(next(iter(vivi)))
        vivi[chiave] = pl
        return pl

    while True:
        try:
            d = json.loads(_leggi(entra, struct.unpack("<I", _leggi(entra, 4))[0]))
            audio = _leggi(entra, d.get("n", 0))
        except EOFError:
            return
        dati = b""
        try:
            pl = plugin(d)
            r = {"ok": True}
            if d["op"] == "params":
                r["params"] = _descrivi(pl)
            elif d["op"] == "process":
                x = np.frombuffer(audio, dtype=np.float32).reshape(2, -1)
                y = np.asarray(pl(x, float(d["sr"]), reset=True), dtype=np.float32)
                z = np.zeros_like(x)
                m = min(z.shape[1], y.shape[1])
                z[:, :m] = y[:, :m] if y.shape[0] == 2 else y[:1, :m]
                dati = np.nan_to_num(z).tobytes()
        except Exception as exc:  # noqa: BLE001 — qualunque cosa faccia il plugin, si risponde
            r = {"ok": False, "error": str(exc).strip().splitlines()[-1][:600] if str(exc).strip() else type(exc).__name__}
        r["n"] = len(dati)
        b = json.dumps(r).encode()
        esce.write(struct.pack("<I", len(b)) + b + dati)
        esce.flush()


if __name__ == "__main__":
    main()
