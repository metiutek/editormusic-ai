"""La voce che canta: sillabe, notazione, melodia automatica, mappa della base, sing, render."""

import numpy as np
import pytest
from medit import analyze, canto, render, theory
from medit.model import to_dict
from medit.store import EditError


@pytest.mark.parametrize("parola, attese", [
    ("cammino", "cam-mi-no"), ("sotto", "sot-to"), ("cielo", "cie-lo"), ("gioia", "gio-ia"),
    ("aiuto", "a-iu-to"), ("strada", "stra-da"), ("acqua", "ac-qua"), ("gnomo", "gno-mo"),
    ("famiglia", "fa-mi-glia"), ("pasta", "pa-sta"), ("compra", "com-pra"), ("perché", "per-ché"),
    ("insieme", "in-sie-me"), ("uomo", "uo-mo"),
])
def test_sillabe_italiane(parola, attese):
    assert "-".join(canto.sillabe_it(parola)) == attese


def test_fonemi_italiani():
    f = lambda w: [p for p, _ in canto.fonemi_it(w)]
    assert f("cielo") == ["tS", "e", "l", "o"]          # la i di "cie" non si sente
    assert f("chiesa")[:2] == ["k", "j"]
    assert f("famiglia") == ["f", "a", "m", "i", "L", "a"]
    assert f("scena") == ["S", "e", "n", "a"]
    assert f("piano") == ["p", "j", "a", "n", "o"]
    assert f("città")[-1] == "a" and f("perché")[-1] == "e" and f("però")[-1] == "O"


def test_testo_in_sillabe_con_segni():
    syl = canto.sillaba_testo("Sot-to_il cie-lo, l'amore so-lo*")
    assert [s.testo for s in syl] == ["sot", "to_il", "cie", "lo", "la", "mo", "re", "so", "lo"]
    assert syl[1].fonemi == ["t", "o", "i", "l"]        # sinalefe: due parole, una nota
    assert [s.accento for s in syl[:4]] == [True, False, True, False]
    assert syl[-1].extra == 1                           # melisma
    # le parole atone non prendono l'accento
    assert not canto.sillaba_testo("il")[0].accento


def test_notazione_righe():
    fr = canto.parse_testo("[Verse]\n9 | Sot-to_il cie-lo | E4:.5 E4 G4~ G4:1 'A4:1v!\n"
                           "# commento\ne la not-te\n11+2 | di te | C5 r:1 B4:2/")
    assert [f.bar for f in fr] == [9.0, None, 11.5]
    assert fr[0].note[2].length == pytest.approx(1.5)   # legatura unita
    assert fr[0].note[3].segni == "'v!"
    assert fr[1].note is None                            # da comporre
    assert fr[2].note[1].pitch is None and "/" in fr[2].note[2].segni
    with pytest.raises(canto.CantoError, match="NOTE:BEATS"):
        canto.parse_note("E4:.5 zz")


def test_conto_sillabe_e_note():
    syl = canto.sillaba_testo("e la not-te mi a-ma")    # 7 sillabe, "mi_a" si puo' unire
    note, fatto = canto.note_clip(syl, canto.parse_note("C4:.5 D4 E4 F4 G4 A4"))
    assert len(note) == 6 and "sinalefe mi_a" in fatto and note[4]["lyric"] == "mi_a"
    syl = canto.sillaba_testo("e la not-te mi par-la")   # 7 sillabe
    note, fatto = canto.note_clip(syl, canto.parse_note("C4:.5 D4 E4 F4 G4 A4 G4 E4:2"))
    assert [n["lyric"] for n in note][-2:] == ["la", "-"] and any("melisma" in x for x in fatto)
    forte = next(n for n in note if n["lyric"] == "not")
    assert forte["velocity"] > next(n for n in note if n["lyric"] == "la")["velocity"]


def test_melodia_composta():
    syl = canto.sillaba_testo("sotto il cielo nero cammino da solo")
    am = [9, 0, 4]
    note = canto.componi(syl, 8.0, lambda b: am, theory.scale_pcs("A", "minor"), 48, 67, 0.0, seme=1)
    vere = [x for x in note if x.pitch is not None]
    assert len(vere) == len(syl)
    assert all(48 <= x.pitch <= 67 for x in vere)
    assert vere[-1].pitch % 12 in am[:2]                # chiude su una nota stabile
    assert sum(x.length for x in note) <= 8.0 + 1e-6
    assert len({x.pitch for x in vere}) >= 3            # non una nota sola
    again = canto.componi(syl, 8.0, lambda b: am, theory.scale_pcs("A", "minor"), 48, 67, 0.0, seme=1)
    assert [(x.pitch, x.length) for x in again] == [(x.pitch, x.length) for x in note]


def test_riconosce_gli_accordi():
    w = np.zeros(12)
    w[[0, 4, 7]] = 1
    assert analyze.detect_chord(w, 48)[0] == "C"
    w = np.zeros(12)
    w[[9, 0, 4]] = 1
    assert analyze.detect_chord(w, 45)[0] == "Am"
    assert analyze.detect_chord(np.zeros(12)) is None


def _base(store):
    store.structure([{"name": "verse", "bars": 4, "lyrics": "sotto il cielo nero\ncammino da solo"},
                     {"name": "chorus", "bars": 4, "lyrics": "e la notte mi parla\ndi te"}])
    store.add_chords("Am F C G", bars=8)
    store.add_drums("pop", bars=8)


def test_mappa_della_base(store):
    _base(store)
    m = store.backing_map()
    assert m["key"] == "A minor" and m["bars"] == "1-8"
    assert m["map"].splitlines()[0] == "verse 1-4 (2 lyric lines): Am F C G"


def test_sing_dai_testi_delle_sezioni(store):
    _base(store)
    passi = len(store._undo)
    r = store.sing()
    t = store.project.track(r["track_id"])
    assert t.instrument.type == "voice" and t.role == "vocal" and r["phrases"] == 4
    assert len(store._undo) == passi + 1                 # un solo passo di undo
    prima = t.clips[0]
    assert store._bar(prima.start) == 1 and [n.lyric for n in prima.notes][:2] == ["sot", "to"]
    assert all(48 <= n.pitch <= 67 for c in t.clips for n in c.notes)
    assert r["engine"] == "guide" and "note" in r


def test_sing_riscrive_solo_quella_frase(store):
    _base(store)
    r = store.sing()
    t = store.project.track(r["track_id"])
    n_clip = len(t.clips)
    r2 = store.sing("5 | e la not-te mi par-la | A3:.5 B3 C4:1 B3:.5 A3 G3:1 A3:2!v")
    assert len(t.clips) == n_clip and r2["track_id"] == t.id
    c = next(c for c in t.clips if store._bar(c.start) == 5)
    assert [n.pitch for n in c.notes][:3] == [57, 59, 60]
    assert c.notes[-1].expr == "v" and c.notes[-1].velocity == 120
    assert r2["report"] == ["ok"]
    alto = store.sing("5 | e la not-te mi par-la | C5:.5 B4 A4 G4 A4:1 G4 E5:2")
    assert "outside the voice range" in alto["report"][0]


def test_sing_senza_testo_ne_sezioni(store):
    with pytest.raises(EditError, match="nothing to sing"):
        store.sing()
    with pytest.raises(EditError, match="NOTE:BEATS"):
        store.sing("1 | ciao | X9")


def test_note_senza_sillaba_restano_come_prima(store):
    store.add_melody("C4:1 D4:1")
    note = to_dict(store.project.tracks[0].clips[0].notes[0])
    assert set(note) == {"pitch", "start", "length", "velocity"}


def test_split_tiene_le_sillabe(store):
    _base(store)
    t = store.project.track(store.sing()["track_id"])
    c = t.clips[0]
    store.split_clip(c.id, at_bar=store._bar(c.start) + 1)
    assert all(n.lyric for c in t.clips for n in c.notes)


def test_render_della_voce(store):
    store.sing("1 | can-to | A3:1 C4:2\n3 | an-co-ra | E4:1 D4 C4:2")
    p = store.project
    t = next(t for t in p.tracks if t.instrument.type == "voice")
    sr = p.sample_rate
    n = render.beat_sample(p, 16, sr)
    y = render.render_track_dry(p, t, sr, n, store.base_dir)
    assert np.isfinite(y).all()
    rms = lambda a, b: float(np.sqrt(np.mean(y[:, render.beat_sample(p, a, sr):render.beat_sample(p, b, sr)] ** 2)))
    assert rms(0.2, 2.8) > 0.01 and rms(8.2, 10.8) > 0.01       # canta dove ci sono le frasi
    assert rms(13.5, 16) < 1e-4                                    # e tace dopo
    # il pezzo della riproduzione a blocchi e' identico allo stesso tratto del render intero
    a, m = render.beat_sample(p, 7.5, sr), sr
    w = render.render_track_dry_window(p, t, sr, a, m, store.base_dir)
    assert np.allclose(w, y[:, a:a + m], atol=1e-5)


def test_cambiare_una_nota_rifa_una_frase(store):
    store.sing("1 | can-to | A3:1 C4:2\n3 | an-co-ra | E4:1 D4 C4:2")
    p = store.project
    t = next(t for t in p.tracks if t.instrument.type == "voice")
    sr = p.sample_rate
    n = render.beat_sample(p, 16, sr)
    canto._CACHE.clear()
    render.render_track_dry(p, t, sr, n, store.base_dir)
    assert len(canto._CACHE) == 2
    store.edit_notes(t.clips[1].id, transpose=2)
    render.render_track_dry(p, t, sr, n, store.base_dir)
    assert len(canto._CACHE) == 3                       # solo la frase cambiata e' nuova


def test_voce_scelta_e_motore_sconosciuto(store):
    r = store.sing("1 | can-to | A4:1 C5:2", voice="female voice")
    t = store.project.track(r["track_id"])
    assert t.instrument.preset == "female voice"
    with pytest.raises(EditError, match="unknown singing engine"):
        store.sing("1 | can-to | A4:1 C5:2", engine="nope")


def test_le_sillabe_passano_dalla_ui(store):
    # la UI legge e riscrive le note come liste: la sillaba e i segni non si perdono
    store.sing("1 | can-to | A3:1 C4:2v")
    t = next(t for t in store.project.tracks if t.instrument.type == "voice")
    lista = store.get_notes(t.clips[0].id)["notes"]
    assert lista == [["A3", 0.0, 1.0, 104, "can"], ["C4", 1.0, 2.0, 92, "to", "v"]]   # "can" e' tonica
    lista[0][4] = "lu"
    store.set_notes(t.clips[0].id, lista)
    assert [(n.lyric, n.expr) for n in t.clips[0].notes] == [("lu", ""), ("to", "v")]


# ---- motore DiffSinger (con un worker finto: niente onnxruntime, niente voicebank vero)

class _WorkerFinto:
    inventario = frozenset({"SP", "AP", "it/a", "it/e", "it/i", "it/o", "it/u", "it/k", "it/n", "it/t", "it/ch", "it/l",
                  "it/r", "it/s", "it/m", "it/y", "it/gn", "it/gl", "it/sh", "it/j", "it/d", "it/p"})

    def __init__(self):
        self.job = None

    def canta(self, job):
        import soundfile as sf
        self.job = job
        n = int(sum(d for _, d in job["phonemes"]) * 44100)
        sf.write(job["out"], np.full(n, 0.1, dtype=np.float32), 44100, subtype="FLOAT")
        return {"out": job["out"], "frames": n // 512, "seconds": 0.0}


def test_fonemi_nei_simboli_del_voicebank():
    from medit import diffsinger
    inv = _WorkerFinto.inventario
    assert [diffsinger.simbolo(p, "it", inv) for p in ("tS", "J", "L", "S", "dZ", "j", "E")] == \
        ["it/ch", "it/gn", "it/gl", "it/sh", "it/j", "it/y", "it/e"]
    with pytest.raises(diffsinger.SingerError, match="no phoneme"):
        diffsinger.simbolo("ts", "it", inv)


def test_motore_diffsinger_riceve_la_partitura(monkeypatch):
    from medit import diffsinger, synth
    w = _WorkerFinto()
    monkeypatch.setattr(diffsinger, "worker", lambda nome=None: w)
    ev = [canto.Evento(1.0, 1.5, 64, 96, "can"), canto.Evento(1.5, 2.5, 67, 100, "to")]
    par = synth.merged("voice", {"engine": "diffsinger"})
    pt = canto.partitura(ev, par, "it", respiro_prima=True)
    y = diffsinger.motore(pt, par, 22050)
    seq = w.job["phonemes"]
    assert [p for p, _ in seq][:2] == ["SP", "AP"]            # respiro prima della frase
    assert [p for p, _ in seq if p not in ("SP", "AP")] == ["it/k", "it/a", "it/n", "it/t", "it/o"]
    assert sum(d for _, d in seq) == pytest.approx(len(pt["f0"]) * canto.FRAME, abs=0.02)
    assert len(w.job["f0"]) == len(pt["f0"]) and w.job["steps"] == 10
    assert abs(len(y) - len(pt["f0"]) * canto.FRAME * 22050) < 600   # gia' alla frequenza della canzone


def test_motore_auto_e_ripiego_sulla_guida(monkeypatch):
    from medit import diffsinger
    assert canto.motore({"engine": "auto"})[0] == "guide"        # nei test non c'e' un voicebank
    monkeypatch.setattr(diffsinger, "stato", lambda: {"ok": True})
    assert canto.motore({"engine": "auto"})[0] == "diffsinger"

    def rotto(*a, **k):
        raise diffsinger.SingerError("voicebank broken")
    monkeypatch.setitem(canto.MOTORI, "diffsinger", rotto)
    canto._CACHE.clear()
    canto.ERRORI.clear()
    y = canto.render_eventi([canto.Evento(0.2, 0.8, 60, 96, "la")], {"engine": "diffsinger"}, 22050, 22050)
    assert np.abs(y).max() > 1e-3 and canto.ERRORI == ["voicebank broken"]   # la canta la guida


def test_zip_del_voicebank_non_esce_dalla_cartella(tmp_path):
    import io
    import zipfile

    from medit import diffsinger
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../fuori.txt", "x")
    with pytest.raises(diffsinger.SingerError, match="unsafe"):
        diffsinger._estrai(buf.getvalue(), tmp_path / "vb")
    assert not (tmp_path / "fuori.txt").exists()


def test_stato_del_cantante_dice_come_installarlo():
    from medit import diffsinger
    st = diffsinger.stato()
    assert st["ok"] is False and "medit singer install" in st["hint"] and "Vocal: Chiaki" in st["hint"]
