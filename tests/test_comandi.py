"""I comandi "/" nella chat: Claude Code li capisce da se', quelli degli altri agenti li espande medit."""

import json
import os
from pathlib import Path

from medit import chat, comandi, llm


def _scrivi(f: Path, testo: str) -> Path:
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(testo, encoding="utf-8")
    return f


def _casa() -> Path:
    return Path(os.environ["MEDIT_HOME_UTENTE"])


def _agenti(song_path: str) -> None:
    casa = _casa()
    _scrivi(casa / ".codex" / "prompts" / "riff.md", "---\ndescription: Write a riff\n---\nA riff in $1 at $2 BPM.")
    _scrivi(casa / ".gemini" / "commands" / "mix" / "loud.toml",
            'description = "Make it loud"\nprompt = """Push the master to {{args}} LUFS."""\n')
    _scrivi(casa / ".cursor" / "commands" / "lofi.md", "# Lo-fi beat\nMake a lo-fi beat.")
    _scrivi(Path(song_path).parent / ".github" / "prompts" / "verse.prompt.md",
            "---\ndescription: New verse\n---\nWrite a verse about ${input:topic}.")
    _scrivi(Path(os.environ["MEDIT_HOME_CLAUDE"]) / "commands" / "drop.md",
            "---\ndescription: Build a drop\nargument-hint: [bars]\n---\nBuild a drop of $ARGUMENTS bars.")


def test_file_commands_of_every_agent(store):
    _agenti(store.path)
    voci = {c["name"]: c for c in comandi.comandi_file(store.path)}
    assert voci["prompts:riff"]["source"] == "Codex"
    assert voci["mix:loud"]["source"] == "Gemini CLI" and voci["mix:loud"]["description"] == "Make it loud"
    assert voci["lofi"]["description"] == "Lo-fi beat"
    assert voci["verse"]["source"] == "GitHub Copilot"
    assert voci["drop"]["hint"] == "[bars]"


def test_arguments_placeholders():
    assert comandi.applica("A riff in $1 at $2 BPM.", "Am 90") == "A riff in Am at 90 BPM."
    assert comandi.applica("To {{args}} LUFS", "-9") == "To -9 LUFS"
    assert comandi.applica("Do $ARGUMENTS now", "it") == "Do it now"
    assert comandi.applica("Topic: ${input:topic:what}", "rain") == "Topic: rain"
    # senza segnaposto gli argomenti vanno in fondo; i prezzi non sono argomenti
    assert comandi.applica("Costs $5.00", "x") == "Costs $5.00\n\nx"
    assert comandi.applica("Plain", "") == "Plain"


def test_resolve_with_api_model_expands_the_file(store):
    _agenti(store.path)
    p, cfg = llm.provider("anthropic"), {**llm.carica(), "accesso": "editor"}
    r = comandi.risolvi("/prompts:riff Am 90", p, cfg, store.path)
    assert r["tipo"] == "espanso" and "A riff in Am at 90 BPM." in r["testo"] and "Codex" in r["testo"]
    # anche i comandi di Claude Code, con un modello via API, li espande medit
    assert "Build a drop of 8 bars." in comandi.risolvi("/drop 8", p, cfg, store.path)["testo"]
    assert comandi.risolvi("/nope", p, cfg, store.path) is None
    assert comandi.risolvi("hello /drop", p, cfg, store.path) is None


def test_resolve_skill_with_api_model(store):
    _scrivi(Path(os.environ["MEDIT_HOME_CLAUDE"]) / "skills" / "trap" / "SKILL.md",
            "---\nname: trap\ndescription: trap beats\n---\nUse 140 BPM and rolling hats.")
    p = llm.provider("anthropic")
    r = comandi.risolvi("/trap dark", p, {**llm.carica(), "accesso": "estensioni"}, store.path)
    assert "rolling hats" in r["testo"] and "dark" in r["testo"]
    # con il solo editor le skill non arrivano
    assert comandi.risolvi("/trap", p, {**llm.carica(), "accesso": "editor"}, store.path) is None


def test_resolve_with_claude_code(store):
    _agenti(store.path)
    p, cfg = llm.provider("claude_code"), llm.carica()
    # i suoi comandi (anche quelli in file e quelli che medit non conosce) passano cosi' come sono
    assert comandi.risolvi("/context", p, cfg, store.path)["tipo"] == "nativo"
    assert comandi.risolvi("/drop 8", p, cfg, store.path)["tipo"] == "nativo"
    # quelli degli altri agenti li espande medit
    assert comandi.risolvi("/mix:loud -9", p, cfg, store.path)["tipo"] == "espanso"


def _init(*nomi, terminale=()):
    return json.dumps({"type": "system", "subtype": "init", "session_id": "s1",
                       "slash_commands": list(nomi), "terminal_slash_commands": list(terminale)})


def test_claude_code_local_command_output_reaches_the_chat(tmp_path):
    righe = [
        _init("context", "compact", "clear", "doctor", "__x", "caveman:caveman", terminale=["doctor"]),
        json.dumps({"type": "assistant", "session_id": "s1", "message": {
            "model": "<synthetic>", "content": [{"type": "text", "text": "## Context Usage"}]}}),
        json.dumps({"type": "result", "session_id": "s2", "local_command": "context",
                    "is_error": False, "result": "## Context Usage"}),
    ]
    stato = {"sessione": "vecchia"}
    eventi = list(llm.eventi_claude_code(righe, stato, {"accesso": "editor"}, str(tmp_path)))
    assert [e for e in eventi if e["type"] == "text"] == [{"type": "text", "text": "## Context Usage"}]
    assert eventi[-1] == {"type": "done"}
    # un comando locale non cambia la conversazione da riprendere
    assert stato["sessione"] == "vecchia"
    # l'elenco viene dall'init: niente comandi del solo terminale, ne' quelli che fa medit
    assert llm.comandi_claude_code({}, str(tmp_path)) == ["context", "compact", "caveman:caveman"]


def test_claude_code_result_text_when_no_synthetic_message(tmp_path):
    righe = [json.dumps({"type": "result", "local_command": "usage", "is_error": False, "result": "42%"})]
    eventi = list(llm.eventi_claude_code(righe, {}, {"accesso": "editor"}, str(tmp_path)))
    assert eventi == [{"type": "text", "text": "42%"}, {"type": "done"}]


def test_list_for_the_ui(store, monkeypatch):
    _agenti(store.path)
    llm.imposta("anthropic", chiave="sk-test")
    voci = comandi.elenco(store.path, store.base_dir)["commands"]
    nomi = [c["name"] for c in voci]
    assert nomi[:6] == ["clear", "model", "effort", "memory", "settings", "help"]
    assert {"prompts:riff", "mix:loud", "lofi", "verse", "drop"} <= set(nomi)
    # con Claude Code arrivano i suoi, con la descrizione quando medit la sa
    llm.imposta("claude_code")
    monkeypatch.setattr(llm, "comandi_claude_code", lambda cfg, cwd: ["context", "drop"])
    monkeypatch.setattr(llm, "_pronto", lambda p, cfg: None)
    voci = {c["name"]: c for c in comandi.elenco(store.path, store.base_dir)["commands"]}
    assert voci["context"]["source"] == "Claude Code" and voci["context"]["description"]
    assert voci["drop"]["kind"] == "claude"
    assert voci["mix:loud"]["kind"] == "file"


def test_chat_sends_native_command_alone(store, monkeypatch):
    llm.imposta("claude_code")
    monkeypatch.setattr(llm, "_pronto", lambda p, cfg: None)
    visto = {}

    def finto(p, cfg, stato_chat, contenuto, mcp_url, cwd, fermo):
        visto["prompt"] = contenuto
        yield {"type": "done"}

    monkeypatch.setattr(llm, "run_claude_code", finto)
    list(chat.run(store, {}, "/context", mcp_url="http://x/mcp", precedente="old talk"))
    # in testa al prompt, senza memoria ne' conversazione davanti: se no non e' un comando
    assert visto["prompt"] == [{"type": "text", "text": "/context"}]
