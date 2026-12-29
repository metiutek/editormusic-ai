"""Server MCP: strumenti registrati, risposte compatte, batch, regole nelle istruzioni."""

import asyncio
import json

import pytest

from medit import mcp_server as ms
from medit.mcp_server import Image


def _run(fn, **kw):
    out = fn(**kw)
    return asyncio.run(out) if asyncio.iscoroutine(out) else out


@pytest.fixture
def song(tmp_path):
    ms._current[0] = None
    ms._stores.clear()
    ms.project_create(path=str(tmp_path / "s.json"), bpm=100, key="C")
    return ms._current[0]


def test_instructions_keep_the_rules():
    for frase in ("NON PUOI ASCOLTARE", "review_song", "Non esportare mai", "battute 1-based", "ask_user", "remember"):
        assert frase in ms.ISTRUZIONI


def test_every_tool_has_a_description():
    assert len(ms.STRUMENTI) >= 75
    for nome in ms.STRUMENTI:
        t = ms.mcp._tool_manager.get_tool(nome)
        assert t is not None and len(t.description) > 10, nome
        assert '"title": "' not in json.dumps(t.parameters)
        assert set(t.parameters.get("required", [])) <= set(t.parameters.get("properties", {}))


def test_full_song_through_tools(song):
    ms.structure([{"name": "verse", "bars": 4}, {"name": "chorus", "bars": 4}])
    ms.add_drums("pop", bars=8, fill_every=4)
    ms.add_chords("I V vi IV", bars=8)
    ms.add_bassline("I V vi IV", bars=8, style="pulse")
    ms.add_melody("E5:1 D5:1 C5:2", bar=5)
    info = ms.project_info()
    assert len(info["tracks"]) == 4
    out = _run(ms.preview)
    assert isinstance(out[0], Image)
    out = _run(ms.preview, view="piano_roll", track="Lead")
    assert isinstance(out[0], Image)
    out = _run(ms.preview, view="mix")
    assert isinstance(out[0], Image)
    st = _run(ms.analyze_mix)
    assert st["lufs"] > -40
    r = _run(ms.review_song)
    assert "warnings" in r


def test_batch_one_undo(song):
    r = _run(ms.batch, ops=[{"tool": "add_chords", "args": {"progression": "C G"}},
                            {"tool": "set_track", "args": {"track": "Chords", "volume_db": -6}}])
    assert r["done"] == 2
    assert len(song._undo) == 1
    with pytest.raises(Exception):
        _run(ms.batch, ops=[{"tool": "export_audio", "args": {"path": "x.wav"}}])


def test_music_reference(song):
    r = ms.music_reference(mood="sad")
    assert r["scale"]["key"] == "C"
    assert any("sad" in p["mood"] or "emotional" in p["mood"] for p in r["progressions"])


def test_errors_are_tool_errors(song):
    from mcp.server.mcpserver.exceptions import ToolError

    t = ms.mcp._tool_manager.get_tool("set_track")
    with pytest.raises(ToolError, match="tracks:"):
        t.fn(track="nope", volume_db=1)


def test_memory_tools(song):
    ms.remember("beats at 140 bpm", "genres")
    assert "140" in ms.memory()["testo"]
    ms.forget("140")
    assert "140" not in ms.memory()["testo"]


def test_raccolte_da_mcp(tmp_path):
    # una canzone nuova dentro una raccolta riceve descrizione e memoria comuni; remember con
    # scope="collection" scrive nella memoria della raccolta, non in quella di tutti
    ms._current[0] = None
    ms._stores.clear()
    c = ms.collection_create("Night EP", "slow synthwave, female vocals", str(tmp_path / "Night EP"))
    out = ms.project_create(name="Uno", bpm=90, collection="Night EP")
    assert ms._current[0].path.endswith("Uno.json") and "synthwave" in out["raccolta"]
    ms.remember("pads always through the plate bus", "mix", scope="collection")
    assert "plate bus" in ms.memory(scope="collection")["testo"]
    assert "plate bus" not in ms.memory()["testo"]
    p = ms.projects()
    assert p["recent"][0]["name"] == "Uno" and p["recent"][0]["collection"] == "Night EP"
    assert [s["name"] for s in ms.projects("Night EP")["songs"]] == ["Uno"]
    assert ms.project_open(ms._current[0].path)["raccolta"].count("plate bus") == 1
    ms.forget("plate", scope="collection")
    assert "plate bus" not in ms.memory(scope="collection")["testo"]
    assert c["name"] == "Night EP"


def test_la_chat_ha_le_basi_per_fare_musica():
    from medit import chat
    assert ms.ISTRUZIONI in chat.SYSTEM


def test_lo_stato_in_chat_va_per_differenze(song):
    from medit import chat
    sc: dict = {"messaggi": []}
    intero = chat.stato_per_chat(song, sc)
    assert intero.startswith("Stato della canzone:\n")
    sc["messaggi"].append({"role": "user", "content": [{"type": "text", "text": "ciao\n\n" + intero}]})
    assert chat.stato_per_chat(song, sc) == ""            # niente di nuovo: niente stato
    ms.add_chords("I V vi IV", bars=4)
    d = chat.stato_per_chat(song, sc)
    dati = json.loads(d.split("\n", 1)[1])
    assert [t["name"] for t in dati["tracks_changed"]] and "sections" not in dati and len(d) < len(intero) + 400
    tid = dati["tracks_changed"][0]["id"]
    ms.remove_track(tid)
    assert json.loads(chat.stato_per_chat(song, sc).split("\n", 1)[1])["tracks_removed"] == [tid]
    # la cronologia salvata ha perso il messaggio con lo stato intero: si rimanda intero
    sc["messaggi"] = sc["messaggi"][1:]
    assert chat.stato_per_chat(song, sc).startswith("Stato della canzone:\n")


def test_le_clip_nel_riepilogo_stanno_in_una_riga(song):
    ms.add_chords("I V vi IV", bars=4)
    t = song.summary("normal")["tracks"][0]
    c = song.project.tracks[0].clips[0]
    assert t["clips"] == [f'{c.id} "{c.name}" bar 1 +4 bars, {len(c.notes)} notes ' + song.clip_view(c)["range"]]


def test_long_tool_errors_reach_the_agent_with_their_message():
    """Un EditError dentro _off (con i battiti di progresso) non deve arrivare come ExceptionGroup."""
    from medit.store import EditError

    class Ctx:
        async def report_progress(self, *a):
            pass

    def lavoro():
        raise EditError("UVR separation failed: CUDA error: out of memory")

    async def prova():
        ms._CTX.set(Ctx())
        await ms._off(lavoro)

    with pytest.raises(EditError, match="out of memory"):
        asyncio.run(prova())


def test_istruzioni_strumenti_veri():
    """Le parti acustiche vanno sui suoni campionati, quelle elettroniche restano synth."""
    testo = " ".join(ms.ISTRUZIONI.split())
    for frase in ('scegli sempre un suono "real ..."', "proponi instrument_install", "restano synth"):
        assert frase in testo
