"""La voce che canta: sillabe, notazione, melodia automatica, mappa della base, sing, render."""

import numpy as np
import pytest
from medit import analyze, canto, presets, render, theory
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

    def __init__(self, naturale=False):
        self.job = None
        self.info = {"natural": naturale}    # il voicebank ha i modelli di durata e intonazione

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


def test_diffsinger_canta_con_durate_e_intonazione_del_voicebank(monkeypatch):
    # con dsdur/dspitch nel voicebank: medit manda le parole (alla DiffSinger: ognuna parte dalla
    # vocale sulla nota, le consonanti prima stanno nella parola precedente) e le note con le pause
    from medit import diffsinger, synth
    w = _WorkerFinto(naturale=True)
    monkeypatch.setattr(diffsinger, "worker", lambda nome=None: w)
    ev = [canto.Evento(1.0, 1.5, 64, 96, "can"), canto.Evento(1.5, 2.5, 67, 100, "to"),
          canto.Evento(3.0, 3.5, 62, 96, "la")]
    par = synth.merged("voice", {"engine": "diffsinger"})
    pt = canto.partitura(ev, par, "it")
    diffsinger.motore(pt, par, 22050)
    j = w.job
    sim = [p for p, _ in j["phonemes"]]
    assert sum(j["words"]) == len(sim)
    # parole: le pause sono parole a se' e si prendono le consonanti che seguono (come in Opencpop:
    # "AP n | i y | ao x"); una parola per nota o pausa
    gruppi, i = [], 0
    for n in j["words"]:
        gruppi.append(sim[i:i + n])
        i += n
    assert gruppi == [["SP", "it/k"], ["it/a", "it/n", "it/t"], ["it/o"], ["SP", "it/l"], ["it/a"], ["SP"]]
    assert len(j["words"]) == len(j["notes"])
    tot = sum(d for _, d in j["phonemes"])
    assert sum(j["word_dur_s"]) == pytest.approx(tot)
    assert sum(d for _, d in j["notes"]) == pytest.approx(tot)
    assert [m for m, _ in j["notes"]] == [64, 64, 67, 62, 62, 62]      # pause con l'altezza della nota dopo
    assert j["ph_midi"][sim.index("it/o")] == 67 and len(j["ph_midi"]) == len(sim)
    assert j["expr"] == 1.0
    # spento a mano: le regole di medit come prima
    w2 = _WorkerFinto(naturale=True)
    monkeypatch.setattr(diffsinger, "worker", lambda nome=None: w2)
    diffsinger.motore(pt, {**par, "natural": False}, 22050)
    assert "words" not in w2.job


def test_voce_maschile_con_un_modello_rvc(monkeypatch):
    # Chiaki e' una voce femminile: per un uomo canta un'ottava sopra (dove sta bene) e RVC riporta
    # giu' la voce col timbro del modello; il genere diventa uno spostamento delle formanti
    import soundfile as sf

    from medit import diffsinger, synth, voce
    w = _WorkerFinto(naturale=True)
    monkeypatch.setattr(diffsinger, "worker", lambda nome=None: w)
    monkeypatch.setattr(voce, "modelli", lambda: [{"name": "uomo", "pth": "u.pth", "index": ""}])
    chiamate = []

    def rvc(src, dst, model, pitch=0, formant_shift=0.0, **k):
        chiamate.append((model, pitch, formant_shift))
        y, sr = sf.read(src)
        sf.write(dst, np.concatenate([y, y[:1000]]) * 3.0, sr)    # RVC: altro livello, lunghezza diversa
        return dst

    monkeypatch.setattr(voce, "converti_frase", rvc)
    ev = [canto.Evento(1.0, 1.5, 55, 96, "can"), canto.Evento(1.5, 2.5, 57, 100, "to")]
    par = synth.merged("voice", {**presets.SOUNDS["male voice"]["params"], "engine": "diffsinger", "gender": -0.5})
    assert diffsinger.timbro_di(par) == "uomo"                   # auto = il modello che c'e'
    pt = canto.partitura(ev, par, "it")
    y = diffsinger.motore(pt, par, 22050)
    assert chiamate == [("uomo", -12, -2.0)]
    assert np.median(np.array(w.job["f0"])) == pytest.approx(440.0, rel=0.03)   # la nota lunga, 57 + 12
    assert [m for m, _ in w.job["notes"]][1:3] == [67, 69] and w.job["gender"] == 0.0
    assert len(y) == round(len(pt["f0"]) * canto.FRAME * 22050)  # stessa lunghezza della partitura
    # la voce del voicebank (timbre vuoto): niente RVC, niente ottava
    chiamate.clear()
    w2 = _WorkerFinto(naturale=True)
    monkeypatch.setattr(diffsinger, "worker", lambda nome=None: w2)
    diffsinger.motore(pt, {**par, "timbre": ""}, 22050)
    assert chiamate == [] and [m for m, _ in w2.job["notes"]][1:3] == [55, 57]
    # note gia' alte (una voce femminile convertita): nessuna ottava
    alte = canto.partitura([canto.Evento(1.0, 2.0, 69, 96, "la")], par, "it")
    diffsinger.motore(alte, par, 22050)
    assert chiamate[-1][1] == 0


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


# ---- motori lenti: la riproduzione non li aspetta (come il Live Rendering di Synthesizer V)

@pytest.fixture
def lento(monkeypatch):
    """Un motore "neurale" finto: lento e riconoscibile (un valore costante)."""
    import time
    chiamate = []

    def motore(pt, par, sr, seme=0):
        chiamate.append(round(pt["t0"], 3))
        time.sleep(0.05)
        return np.full(int(len(pt["f0"]) * canto.FRAME * sr), 0.25)

    monkeypatch.setitem(canto.MOTORI, "lento", motore)
    monkeypatch.setattr(canto, "ASINCRONI", {"lento"})
    canto.attendi_coda()
    canto.svuota_coda()
    canto._CACHE.clear()
    yield chiamate
    canto.attendi_coda()
    canto.svuota_coda()
    canto._CACHE.clear()


def test_un_pezzo_canta_solo_le_sue_frasi():
    # prima ogni pezzo della riproduzione cantava tutta la clip: con un motore neurale decine di secondi
    sr = 22050
    ev = [canto.Evento(2.0 * i, 2.0 * i + 1.0, 60 + i, 96, "la") for i in range(10)]   # 10 frasi
    canto._CACHE.clear()
    intero = canto.render_eventi(ev, {}, sr, sr * 21)
    canto._CACHE.clear()
    a, n = int(6.5 * sr), sr
    y = canto.render_eventi(ev, {}, sr, n, start=a)
    assert len(canto._CACHE) <= 2                        # solo le frasi vicine al tratto
    assert np.allclose(y, intero[:, a:a + n], atol=1e-6)
    for a in (0, int(1.1 * sr), int(3.95 * sr), int(5.3 * sr), int(19.5 * sr)):
        canto._CACHE.clear()
        assert np.allclose(canto.render_eventi(ev, {}, sr, n, start=a), intero[:, a:a + n], atol=1e-6), a


def test_una_frase_si_calcola_una_volta_anche_da_due_thread():
    # riproduzione e pre-render chiedevano la stessa frase insieme: il motore la cantava due volte
    import threading
    import time
    canto._CACHE.clear()
    fatte = []

    def fare():
        fatte.append(1)
        time.sleep(0.1)
        return np.ones(3)

    th = [threading.Thread(target=canto._cache, args=("stessa", fare)) for _ in range(4)]
    for t in th:
        t.start()
    for t in th:
        t.join()
    assert fatte == [1] and np.array_equal(canto._CACHE["stessa"], np.ones(3))
    canto._CACHE.clear()


def test_la_coda_parte_dal_cursore():
    # prima quello che sta per suonare, poi quello rimasto indietro (il piu' vicino prima)
    canto.attendi_coda()
    canto.svuota_coda()
    canto._SVEGLIA.clear()
    with canto._LOCK:
        for t in (1.0, 5.0, 9.0, 13.0):
            canto._CODA[f"k{t}"] = (t, t + 1, None)
    canto._STATO["cursore"] = 8.0
    assert [canto._prossima()[1][0] for _ in range(4)] == [9.0, 13.0, 5.0, 1.0]
    assert canto._prossima() is None


def test_la_riproduzione_non_aspetta_il_motore_lento(lento):
    sr = 22050
    par = {"engine": "lento"}
    ev = [canto.Evento(0.5, 1.5, 60, 96, "la"), canto.Evento(3.0, 4.0, 62, 96, "lo")]
    avvisi = []
    canto.AVVISI.append(lambda t0, t1, vuota: avvisi.append((t0, vuota)))
    try:
        with canto.senza_attesa(cursore=0.0) as ant:
            y = canto.render_eventi(ev, par, sr, sr * 5)
        # subito, con la guida: il motore vero lavora in background
        assert ant.mancanti == 2 and np.abs(y).max() > 1e-3
        assert canto.attendi_coda(10)
        assert lento == [-0.1, 2.4] and avvisi[-1] == (3.0, True)   # t0 = nota - respiro
        with canto.senza_attesa() as ant:
            y2 = canto.render_eventi(ev, par, sr, sr * 5)
        assert ant.mancanti == 0 and not np.allclose(y2, y)
        assert np.isclose(np.abs(y2).max(), 0.25, atol=0.01)        # ora canta il motore vero
        assert len(lento) == 2                                       # e non ha rifatto niente
    finally:
        canto.AVVISI.pop()
    # fuori dalla riproduzione (export, analisi) si aspetta il motore: nessuna guida al suo posto
    canto._CACHE.clear()
    assert np.isclose(np.abs(canto.render_eventi(ev, par, sr, sr * 5)).max(), 0.25, atol=0.01)


def test_pezzi_e_tracce_pronte_con_il_motore_lento(store, lento):
    store.sing("1 | can-to | A3:1 C4:2\n3 | an-co-ra | E4:1 D4 C4:2")
    p = store.project
    t = next(t for t in p.tracks if t.instrument.type == "voice")
    t.instrument.params["engine"] = "lento"
    sr = p.sample_rate
    a, n = render.beat_sample(p, 8, sr), sr
    with canto.senza_attesa() as ant:
        render.render_track_dry_window(p, t, sr, a, n, store.base_dir)
    assert ant.mancanti == 1
    assert render._cache_get(render._dry_key(p, t, sr, a, n, store.base_dir)) is None   # la guida non resta
    # il pre-render non aspetta: la traccia voce resta da fare finche' la coda non e' vuota
    assert render.prepara(p, store.base_dir, attesa=False) == 0
    assert canto.attendi_coda(10)
    assert render.prepara(p, store.base_dir, attesa=False) == 1
    piena = render._PIENE[render._chiave_piena(p, t, sr, store.base_dir)]
    intero = render.render_track_dry(p, t, sr, piena.shape[-1], store.base_dir)
    assert np.abs(piena - intero).max() < 1e-6
    assert sorted(lento) == sorted(set(lento))                     # ogni frase cantata una volta


def test_il_pre_render_mette_in_coda_senza_cantare_la_guida(lento, monkeypatch):
    # il pre-render butta via una traccia voce non pronta: calcolarle la guida era tempo perso
    guida = []
    monkeypatch.setattr(canto, "motore_guida", lambda *a, **k: guida.append(1) or np.zeros(100))
    ev = [canto.Evento(0.5, 1.5, 60, 96, "la"), canto.Evento(3.0, 4.0, 62, 96, "lo")]
    with canto.senza_attesa(solo_coda=True) as ant:
        canto.render_eventi(ev, {"engine": "lento"}, 22050, 22050 * 5)
    assert ant.mancanti == 2 and guida == []
    assert canto.attendi_coda(10) and len(lento) == 2


def test_rap_e_parlato_a_tempo():
    # stile rap: le sillabe restano dove sono sul beat, l'intonazione e' da parlato (registro della
    # voce, frase che scende, tonica che sale, niente vibrato), le note scritte non si cantano
    from medit import synth
    ev = [canto.Evento(1.0 + 0.2 * i, 1.2 + 0.2 * i, p, 104 if i == 2 else 96, s)
          for i, (p, s) in enumerate(zip([60, 67, 72, 64, 60, 62], ["pas", "so", "la", "not", "te", "va"]))]
    par = synth.merged("voice", {**presets.SOUNDS["rap voice"]["params"], "timbre": ""})
    pt = canto.partitura(ev, par, "it")
    tt = pt["t0"] + np.arange(len(pt["f0"])) * canto.FRAME
    nota = lambda i: (tt >= ev[i].t0) & (tt < ev[i].t1)   # noqa: E731
    assert abs(np.median(pt["f0"]) - 47) < 2.5                       # il registro di parlato, non le note
    assert np.ptp(pt["f0"][nota(1)]) < 2.0                           # niente salto di quinta, niente vibrato
    assert pt["f0"][nota(2)].max() > pt["f0"][nota(3)].max() + 1.0   # la tonica sale
    assert pt["f0"][nota(5)][-1] < pt["f0"][nota(0)][0] - 3          # la frase scende e la chiusa cade
    assert [round(a, 2) for _, a, _ in pt["note"]] == [round(e.t0 - pt["t0"], 2) for e in ev]   # tempi intatti
    # rap_melody = 1: le note scritte tornano a contare
    pt1 = canto.partitura(ev, {**par, "rap_melody": 1.0}, "it")
    assert pt1["f0"][nota(2)].mean() - pt1["f0"][nota(0)].mean() > 8


def test_rap_col_timbro_niente_modello_di_intonazione(monkeypatch):
    from medit import diffsinger, synth, voce
    w = _WorkerFinto(naturale=True)
    monkeypatch.setattr(diffsinger, "worker", lambda nome=None: w)
    monkeypatch.setattr(voce, "modelli", lambda: [{"name": "uomo", "pth": "u.pth", "index": ""}])
    chiamate = []

    def rvc(src, dst, model, pitch=0, formant_shift=0.0, **k):
        import shutil
        chiamate.append(pitch)
        shutil.copy(src, dst)
        return dst

    monkeypatch.setattr(voce, "converti_frase", rvc)
    ev = [canto.Evento(1.0, 1.2, 72, 96, "can"), canto.Evento(1.2, 1.6, 74, 96, "to")]   # note alte ma e' rap
    par = synth.merged("voice", presets.SOUNDS["rap voice"]["params"] | {"engine": "diffsinger"})
    diffsinger.motore(canto.partitura(ev, par, "it"), par, 22050)
    assert w.job["pitch_model"] is False and chiamate == [-12]   # l'ottava la decide il parlato (Si2)


# ---- testo a tempo per registrare (lyrics_guide) --------------------------

def test_flow_toniche_sui_tempi_e_parole_attaccate():
    syl = canto.sillaba_testo("cammino da solo nella notte")
    note, g = canto.flow(syl, 4.0, 0.0, 4.0, 50)
    assert g == 0.25                                  # 10 sillabe in una battuta: semicrome
    vere = [n for n in note if n.pitch is not None]
    assert len(vere) == len(syl) and all(n.pitch == 50 for n in vere)
    t, inizi = 0.0, []
    for n in note:
        if n.pitch is not None:
            inizi.append(t)
        t += n.length
    assert t <= 4.0 + 1e-6 and all(b - a >= g - 1e-6 for a, b in zip(inizi, inizi[1:]))
    # le toniche cadono sui tempi, la rima (l'ultima tonica, "not-te") compresa
    toniche = [a for a, s in zip(inizi, syl) if s.accento]
    assert all(abs(a % 1.0) < 1e-6 for a in toniche) and toniche[-1] == inizi[-2]
    # dentro una parola niente buchi: "cam-mi-no" di fila
    assert inizi[1] - inizi[0] == g and inizi[2] - inizi[1] == g


def test_flow_righe_fitte_e_rade():
    poche = canto.sillaba_testo("vai via")
    assert canto.flow(poche, 4.0)[1] == 0.5           # poche sillabe: crome
    tante = canto.sillaba_testo("sopra la citta che dorme corro veloce senza fermarmi mai piu")
    note, g = canto.flow(tante, 4.0)
    assert g < 0.25 and sum(n.length for n in note) <= 4.0 + 1e-6


def test_lyrics_guide_dalle_sezioni(store):
    _base(store)
    passi = len(store._undo)
    r = store.lyrics_guide()
    assert len(store._undo) == passi + 1
    t = store.project.track(r["track_id"])
    assert t.role == "lyrics" and t.mute and t.instrument.params["engine"] == "guide"
    assert r["lines"] == 4 and r["report"] == ["ok"]
    # una riga per due battute (2 righe in 4 battute), il testo intero nel nome della clip
    assert [store._bar(c.start) for c in t.clips][0] == 1
    assert [c.name for c in t.clips] == ["sotto il cielo nero", "cammino da solo", "e la notte mi parla", "di te"]
    assert [n.lyric for n in t.clips[0].notes] == ["sot", "to", "il", "cie", "lo", "ne", "ro"]
    assert all(store._bar(c.start) >= 5 for c in t.clips[2:])
    # sing non canta sulla guida: fa la sua traccia
    s = store.sing()
    assert s["track_id"] != t.id


def test_lyrics_guide_testo_con_intestazioni(store):
    _base(store)
    r = store.lyrics_guide("[Ritornello]\nnella notte\n[Strofa]\nio corro\nda solo\n\n7 | ultima riga")
    t = store.project.track(r["track_id"])
    righe = {c.name: store._bar(c.start) for c in t.clips}
    assert righe["nella notte"] == 5 and righe["io corro"] == 1 and righe["da solo"] == 3
    assert righe["ultima riga"] == 7
    # di nuovo: la guida si riscrive, non si raddoppia
    store.lyrics_guide("[Ritornello]\nnella notte")
    assert sum(c.name == "nella notte" for c in t.clips) == 1


def test_lyrics_guide_righe_libere_e_troppo_fitte(store):
    r = store.lyrics_guide("prima riga\nseconda riga\n"
                           "sopra la citta che dorme corro veloce senza fermarmi mai piu", bar=3)
    t = store.project.track(r["track_id"])
    assert [store._bar(c.start) for c in t.clips] == [3, 4, 5]
    assert "crowded" in " ".join(r["report"]) or r["report"] == ["ok"]
    r = store.lyrics_guide("uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici "
                           "quindici sedici diciassette", bar=1, line_bars=1)
    assert "crowded" in r["report"][0]
    with pytest.raises(EditError, match="style"):
        store.lyrics_guide("ciao", style="opera")
