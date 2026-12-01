"""I comandi ``/`` nella chat: quelli di Claude Code e quelli degli altri agenti.

Tre famiglie, un solo elenco per la UI (``elenco``) e una sola risoluzione per
la chat (``risolvi``):

- **medit**: ``/clear``, ``/model``, ``/effort``, ``/memory``, ``/settings``,
  ``/help``. Li fa l'interfaccia, valgono con qualunque motore;
- **Claude Code**: con Claude Code come motore ogni suo comando (skill, plugin,
  comandi dell'utente, ``/context``, ``/compact``, ``/usage``...) passa cosi'
  com'e': ``claude -p`` li capisce da se'. L'elenco lo dice Claude Code stesso
  (``llm.comandi_claude_code``);
- **file di comandi degli altri agenti**: i prompt salvati di Codex
  (``~/.codex/prompts``), Gemini CLI (``.gemini/commands/*.toml``), Cursor
  (``.cursor/commands``), GitHub Copilot (``.github/prompts/*.prompt.md``),
  OpenCode, Windsurf, i comandi di Claude Code e quelli di medit
  (``~/.medit/commands``). medit li legge, sostituisce gli argomenti
  (``$ARGUMENTS``, ``{{args}}``, ``$1``...) e manda al modello il testo:
  funzionano con qualunque motore. Con i modelli via API anche le skill si
  lanciano cosi' (``/nome-skill``).

Le cartelle sono quelle globali (nella home) e quelle accanto alla canzone.
"""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from . import estensioni, llm

MAX_CORPO = 60_000
_NOME = re.compile(r"^/([\w.:\-]+)(?:\s+(.*))?$", re.S)

# Quelli dell'interfaccia: la UI li riconosce e li fa senza chiamare il modello
COMANDI_UI = [
    {"name": "clear", "description": "Start a new conversation", "hint": ""},
    {"name": "model", "description": "Switch model (no name: open the menu)", "hint": "[model id]"},
    {"name": "effort", "description": "How much the model thinks before acting", "hint": "[low|medium|high|xhigh|max]"},
    {"name": "memory", "description": "Edit the memory shared by all your songs", "hint": ""},
    {"name": "settings", "description": "Assistant settings: model, key, access", "hint": ""},
    {"name": "help", "description": "List the commands you can use here", "hint": ""},
]

# Le descrizioni dei comandi propri di Claude Code: l'evento init da' solo i nomi
DESCRIZIONI_CLAUDE = {
    "compact": "Summarize the conversation so far to free up context",
    "context": "Show how much of the context window is in use",
    "usage": "Show your plan usage and limits",
    "cost": "Show what this session cost",
    "init": "Write a CLAUDE.md for the song folder",
    "review": "Review code changes",
    "code-review": "Review code changes for bugs",
    "security-review": "Security review of the pending changes",
    "simplify": "Review changed code and simplify it",
    "mcp": "Show the MCP servers and their state",
    "agents": "List the available agents",
    "memory": "Edit Claude Code's memory files",
    "insights": "Report on your Claude Code sessions",
    "recap": "Summary of what happened in this session",
    "goal": "Set a goal Claude keeps working toward",
    "loop": "Run a prompt or command on a recurring interval",
    "schedule": "Schedule a cloud agent",
    "batch": "Run a task in parallel across many items",
}


def _casa() -> Path:
    """La home dell'utente (nei test una cartella vuota)."""
    return Path(os.environ.get("MEDIT_HOME_UTENTE") or Path.home())


def _dati_app() -> Path:
    """Dove gli editor salvano le impostazioni dell'utente (VS Code: i prompt di Copilot)."""
    casa = _casa()
    if os.name == "nt":
        return casa / "AppData" / "Roaming"
    if (casa / "Library" / "Application Support").is_dir():
        return casa / "Library" / "Application Support"
    return casa / ".config"


def _cartelle(progetto: str | None) -> list[tuple[str, str, Path, str]]:
    """(agente, nome leggibile, cartella, prefisso del nome), dalla piu' vicina alla piu' lontana."""
    casa = _casa()
    vicino = Path(progetto).parent if progetto else None
    out: list[tuple[str, str, Path, str]] = []

    def aggiungi(agente: str, fonte: str, locali: list[str], globali: list[Path], prefisso: str = "") -> None:
        if vicino is not None:
            out.extend((agente, fonte, vicino / d, prefisso) for d in locali)
        out.extend((agente, fonte, d, prefisso) for d in globali)

    aggiungi("medit", "medit", [".medit/commands"], [estensioni._medit() / "commands"])
    aggiungi("claude", "Claude Code", [".claude/commands"], [estensioni._home() / "commands"])
    codex = Path(os.environ.get("CODEX_HOME") or casa / ".codex")
    aggiungi("codex", "Codex", [], [codex / "prompts"], "prompts:")
    aggiungi("gemini", "Gemini CLI", [".gemini/commands"], [casa / ".gemini" / "commands"])
    aggiungi("cursor", "Cursor", [".cursor/commands"], [casa / ".cursor" / "commands"])
    aggiungi("copilot", "GitHub Copilot", [".github/prompts"], [_dati_app() / "Code" / "User" / "prompts"])
    aggiungi("opencode", "OpenCode", [".opencode/command", ".opencode/commands"],
             [casa / ".config" / "opencode" / "command", casa / ".config" / "opencode" / "commands"])
    aggiungi("windsurf", "Windsurf", [".windsurf/workflows"],
             [casa / ".codeium" / "windsurf" / "global_workflows"])
    # i comandi dei plugin di Claude Code: plugin:comando
    for gruppo in ("synced", "cache"):
        for d in estensioni._cartelle_plugin(estensioni._home() / "plugins" / gruppo, nome="commands"):
            out.append(("claude", "Claude Code plugin", d, estensioni._nome_plugin(d.parent) + ":"))
    return out


# --------------------------------------------------------------------------
# lettura dei file
# --------------------------------------------------------------------------


def _toml(testo: str) -> dict:
    """``description`` e ``prompt`` di un comando di Gemini CLI."""
    try:
        import tomllib
        return tomllib.loads(testo)
    except ImportError:   # Python 3.10: bastano le stringhe semplici e quelle a tre virgolette
        out: dict = {}
        for m in re.finditer(r'^(\w+)\s*=\s*("""|\'\'\'|"|\')(.*?)\2', testo, re.M | re.S):
            out[m.group(1)] = m.group(3).strip("\n")
        return out
    except ValueError:
        return {}


def _leggi(f: Path) -> tuple[dict, str] | None:
    try:
        testo = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if f.suffix.lower() == ".toml":
        conf = _toml(testo)
        if not isinstance(conf.get("prompt"), str):
            return None
        return {"description": str(conf.get("description") or "")}, conf["prompt"]
    return estensioni._frontmatter(testo)


def comandi_file(progetto: str | None = None) -> list[dict]:
    """I comandi salvati come file dagli agenti: nome, descrizione, agente, file."""
    visti: dict[str, dict] = {}
    for agente, fonte, base, prefisso in _cartelle(progetto):
        if not base.is_dir():
            continue
        estensioni_ok = (".toml",) if agente == "gemini" else (".md",)
        for f in sorted(base.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in estensioni_ok:
                continue
            rel = f.relative_to(base).with_suffix("")
            parti = list(rel.parts)
            if agente == "copilot":
                if not f.name.lower().endswith(".prompt.md"):
                    continue
                parti[-1] = parti[-1].removesuffix(".prompt")
            nome = prefisso + ":".join(parti)
            if not nome or nome in visti or any(p.startswith(".") for p in parti):
                continue   # il primo trovato vince: accanto alla canzone, poi nella home
            letto = _leggi(f)
            if letto is None:
                continue
            meta, corpo = letto
            descr = meta.get("description") or next(
                (r.strip("# ").strip() for r in corpo.splitlines() if r.strip()), "")
            visti[nome] = {"name": nome, "description": descr[:200], "source": fonte, "kind": "file",
                           "agent": agente, "hint": meta.get("argument-hint", ""), "file": str(f)}
    return sorted(visti.values(), key=lambda c: c["name"].lower())


# --------------------------------------------------------------------------
# argomenti
# --------------------------------------------------------------------------


def _dividi(args: str) -> list[str]:
    try:
        return shlex.split(args)
    except ValueError:
        return args.split()


def applica(corpo: str, args: str) -> str:
    """Sostituisce gli argomenti nei segnaposto dei vari agenti.

    ``$ARGUMENTS`` (Claude Code, Codex, OpenCode), ``{{args}}`` (Gemini CLI),
    ``${input:nome}`` (Copilot), ``$1``...``$9`` (posizionali). Senza
    segnaposto gli argomenti si aggiungono in fondo, come fanno Gemini e Cursor.
    """
    args = (args or "").strip()
    pos = _dividi(args)
    usati = False

    def tutti(_m: re.Match) -> str:
        nonlocal usati
        usati = True
        return args

    def posizionale(m: re.Match) -> str:
        nonlocal usati
        usati = True
        i = int(m.group(1)) - 1
        return pos[i] if i < len(pos) else ""

    out = re.sub(r"\$ARGUMENTS\b|\{\{\s*args\s*\}\}|\$\{input:[^}]*\}", tutti, corpo)
    out = re.sub(r"\$([1-9])(?![\d.,])", posizionale, out)
    if args and not usati:
        out = out.rstrip() + "\n\n" + args
    return out


# --------------------------------------------------------------------------
# per la UI e per la chat
# --------------------------------------------------------------------------


def _descrizione_skill(nome: str, skill: list[dict]) -> str:
    s = next((x for x in skill if x["name"] == nome), None) or \
        next((x for x in skill if x["name"].split(":")[-1] == nome.split(":")[-1]), None)
    return s["description"] if s else ""


def _con_claude_code(p: dict) -> bool:
    return p.get("tipo") == "claude_code"


def elenco(progetto: str | None = None, cwd: str | None = None) -> dict:
    """Tutti i comandi ``/`` per il motore attivo, nell'ordine in cui vincono."""
    try:
        p, cfg = llm.attivo()
    except RuntimeError:
        p, cfg = {}, llm.carica()
    voci: list[dict] = [{**c, "source": "medit", "kind": "ui"} for c in COMANDI_UI]
    nomi = {c["name"] for c in voci}
    skill = estensioni.skill(progetto)

    def metti(c: dict) -> None:
        if c["name"] not in nomi:
            nomi.add(c["name"])
            voci.append(c)

    if _con_claude_code(p):
        for n in llm.comandi_claude_code(cfg, cwd):
            metti({"name": n, "description": DESCRIZIONI_CLAUDE.get(n) or _descrizione_skill(n, skill),
                   "source": "Claude Code", "kind": "claude", "hint": ""})
    elif p and cfg.get("accesso") != "editor":
        for s in skill:
            metti({"name": s["name"], "description": s["description"][:200],
                   "source": "skill", "kind": "skill", "hint": ""})
    for c in comandi_file(progetto):
        metti({k: c[k] for k in ("name", "description", "source", "kind", "hint")})
    return {"commands": voci, "engine": p.get("nome", "")}


def risolvi(testo: str, p: dict, cfg: dict, progetto: str | None = None) -> dict | None:
    """Cosa fare di un messaggio che comincia con ``/``.

    None: non e' un comando (va al modello com'e'). ``{"tipo": "nativo"}``: lo
    capisce Claude Code da se'. ``{"tipo": "espanso", "testo": ...}``: medit ha
    letto il file del comando (o la skill) e il modello riceve le istruzioni.
    """
    m = _NOME.match((testo or "").strip())
    if not m:
        return None
    nome, args = m.group(1), (m.group(2) or "").strip()
    # i comandi di Claude Code (anche quelli in file) li espande lui, con !comandi e @file
    file = next((c for c in comandi_file(progetto) if c["name"] == nome), None)
    if _con_claude_code(p) and (file is None or file["agent"] == "claude"):
        return {"tipo": "nativo", "nome": nome}
    if file is not None:
        letto = _leggi(Path(file["file"]))
        if letto is None:
            return None
        corpo = applica(letto[1], args)[:MAX_CORPO]
        return {"tipo": "espanso", "nome": nome, "testo":
                f"L'utente ha lanciato il comando /{nome} (un suo comando salvato, da {file['source']}). "
                "Sono istruzioni sue per questo compito: seguile con gli strumenti che hai; "
                "quello che non puoi fare da qui (comandi di shell, file da includere) fallo con "
                f"gli strumenti di medit o dillo.\n\n{corpo}"}
    if cfg.get("accesso") != "editor":
        try:
            s = estensioni.usa_skill(nome, progetto)
        except ValueError:
            return None
        return {"tipo": "espanso", "nome": nome, "testo":
                f"L'utente ha lanciato la skill /{s['name']}" + (f" con: {args}" if args else "") +
                ". Le sue istruzioni (gli altri file con read_skill_file):\n\n" + s["istruzioni"]}
    return None

