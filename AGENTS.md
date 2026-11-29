# Istruzioni per un agente su questa repo

Questo file e' il contratto per chi arriva qui con un agente di codice (Claude Code, Codex,
Cursor, Copilot…). Chi legge deve poter partire da una repo appena clonata e arrivare a un
editor funzionante senza fare domande. `CLAUDE.md` importa questo file.

medit e' il gemello per la musica di [vedit](https://github.com/metiutek/editorvideo-ai) e
[pedit](https://github.com/metiutek/editorimage-ai): stessa filosofia, stessa struttura.

---

## 0. Se devi solo *usarlo*

```bash
claude mcp add medit -- uvx medit-mcp
```

## 1. Installazione

```bash
python scripts/setup.py            # --venv, --no-frontend, --no-test, --rebuild, --reinstall, --json
```

Oppure a mano: `pip install -e ".[dev,chat]"` e `cd frontend && npm ci && npm run build`.

## 2. Verificare che funzioni davvero

```bash
medit doctor                        # numpy/scipy/soundfile/mido, MP3, ffmpeg, UI compilata
pytest                              # ~210 test, ~70 s, niente rete
cd frontend && npm run build && npm test
```

## 3. Come e' fatto

La canzone e' **JSON puro** (`model.py`), con il tempo in **beat** (semiminime). Il render
(`render.py`) e' una funzione pura della canzone piu' i file audio: play della UI, analisi
dell'agente ed export escono dallo stesso codice.

```
backend/medit/
  model.py       canzone: tracce (midi, audio, bus), clip, note, strumenti, effetti, automazioni, sezioni
  theory.py      note, scale, accordi, progressioni (anche gradi romani), voicing, generatori
                 (accordi, basso, arpeggi, batteria per genere), notazione melodica testuale
  synth.py       strumenti interni in numpy: synth sottrattivo PolyBLEP, FM, Karplus-Strong, batteria, sampler
  effects.py     registro effetti: parametri, validazione, funzioni; automatizzabili
  render.py      clip -> strumento -> effetti -> fader -> mandate/bus -> master; cache per traccia
  analyze.py     LUFS BS.1770, true peak, bande, stereo; BPM e tonalita' dei file; review della canzone
  visual.py      immagini per l'agente: arrangiamento, piano roll, forma d'onda + spettrogramma
  presets.py     suoni e catene pronti (livelli tarati in LUFS) + quelli dell'utente in ~/.medit/presets.json
  audio_io.py    leggere/scrivere audio (soundfile; ffmpeg per m4a/video)   midi_io.py  file .mid
  ai.py          cosa c'e' di IA e chi la fa (backend auto: ComfyUI / ACE-Step di medit, poi solo il servizio
                 predefinito; la voce su una base preferisce ACE-Step, i servizi in rete non la fanno)
  comfy.py       ComfyUI: ACE-Step 1.5 (canzoni, voce su una base) e Stable Audio (suoni), workflow dai template
  ace.py         ACE-Step 1.5 senza ComfyUI: medit lo installa (`medit acestep install`, sorgente + `uv sync`) in
                 ~/.medit/acestep e lo lancia in un processo a parte; text2music e "lego" (voce sopra una base)
  canto.py       lo strumento "voice": sillabe/accenti/fonemi dell'italiano, notazione delle frasi di sing, melodia
                 composta sugli accordi, partitura fonetica (curve f0/energia), motori di canto (``guide`` interno)
  diffsinger.py  motore di canto: voicebank DiffSinger ONNX (Chiaki) in ~/.medit/singers, onnxruntime in
                 ~/.medit/singer-env (`medit singer install`), un worker per voicebank che tiene i modelli caricati
  cloud.py       ElevenLabs Music, Replicate; chiavi in ~/.medit/ai_api.json; HTTP solo da _http
  separa.py      stem con Demucs (processo a parte)
  uvr.py         modelli di Ultimate Vocal Remover via audio-separator, in ~/.medit/uvr-env creato
                 sopra l'ambiente di Applio (`medit uvr install`); modelli dalle cartelle di UVR installato
  voce.py        Applio/RVC da riga di comando (tutte le opzioni di infer) + la sua interfaccia avviata da medit
  trascrivi.py   audio -> note: YIN per le melodie, attacchi per banda per il beatbox
  store.py       tutte le modifiche + undo/redo + salvataggio atomico + versioni
  progetti.py    le canzoni come file: recenti, rinomina, duplica, sposta, cestino (chat, versioni e _assets
                 viaggiano con la canzone; gli asset la seguono con Store.trasloca)
  raccolte.py    raccolte: cartelle di canzoni (album, artista, cliente) con descrizione e MEMORIA.md comuni,
                 che arrivano all'assistente e all'agente MCP in ogni canzone della raccolta
  mcp_server.py  strumenti MCP          api.py  REST/WebSocket + /mcp per la UI
  chat.py llm.py estensioni.py memoria.py conversazioni.py domande.py segnalazioni.py   come in pedit
  cli.py         riga di comando
frontend/src/    React + Vite: Arrange (timeline), PianoRoll, Inspector, Compose, Mixer, Chat, player.js (WebAudio),
                 Projects (schermata iniziale: recenti, raccolte, cestino)
```

**Regola che tiene in piedi tutto: ogni modifica alla canzone passa da `Store`.** UI, assistente,
agente MCP e CLI chiamano gli stessi metodi. Mai scrivere nel documento da `api.py`,
`mcp_server.py` o `cli.py`.

Scelte non ovvie:

- **Battute 1-based fuori, beat 0-based dentro.** Gli strumenti parlano di `bar`/`bars`; le note
  stanno in beat relativi alla clip. La conversione e' solo in `Store` (`_beat`, `_bars`, `_bar`).
- **`_edit` e' rientrante**: un metodo che ne chiama altri (`add_bus` -> `add_track` +
  `apply_chain`) resta un solo passo di undo; se fallisce torna tutto com'era.
- **Cache per traccia** (`render.track_key`: JSON della traccia senza mute/solo/sends + tempo +
  file usati): mute, solo e modifiche ad altre tracce non ricalcolano niente.
- **Il rumore ha un seme** (per nota, per traccia): il render resta una funzione pura.
- **Limiter a picco vero**: rileva su segnale sovracampionato 4x, curva min+media sulla finestra
  di lookahead: niente overs anche dopo l'MP3.
- **Livelli dei suoni tarati** (`presets._CALIBRAZIONE`, rifatta con `scripts/calibra_suoni.py`):
  batteria -19 LUFS, bassi -21, lead -22, tastiere -23, pad -25.
- **Audio non nativo** (m4a, video): convertito una volta in WAV nella cartella degli asset.
- **Text to sing**: `generate_vocals` renderizza la base (canzone o clip) in un WAV, ACE-Step "lego" genera solo la
  voce; se il risultato somiglia ancora alla base (correlazione > 0.35) o viene da ComfyUI (audio -> audio) la voce
  si separa con UVR/Demucs prima di finire sulla traccia nuova.
- **La voce e' uno strumento** (`voice`, `canto.py`): `sing` scrive note con `lyric`/`expr` su una traccia MIDI, il
  render canta frase per frase con una cache per frase (cambiare una nota rifa' solo la sua frase). `lyric`/`expr`
  restano fuori dal JSON se vuoti (`metadata vuoto_fuori`): le note normali e le chiavi della cache non cambiano.
  Nelle liste di note (`get_notes`, UI) la sillaba e' il quinto elemento. Un motore nuovo va in `canto.MOTORI`;
  `engine="auto"` = DiffSinger se installato, se no la guida; un errore del motore fa cantare la frase alla guida.
- **Riproduzione a pezzi su tracce pronte**: dopo ogni modifica `Session.prerender` calcola in un thread il suono a
  secco intero delle tracce cambiate (`render.prepara`, `_PIENE`); `/api/chunk` ne ritaglia il tratto e applica solo
  effetti e mixer. Identico al render normale (test), che resta il ripiego finche' una traccia non e' pronta.
  Il player (`player.js`) misura quanto ci mette il server per secondo di audio: se non sta al passo allunga i
  pezzi (fino a 12 s, il pre-roll di 3 s pesa meno) e chiede in anticipo quanto serve; se resta indietro salta
  avanti invece di chiedere audio gia' scaduto (prima restava muto per sempre col cursore che andava).
  `frontend/test-player.mjs` lo simula con un server lento.
- **IA lunga fuori dal lucchetto**: `generate_*`, `separate_stems`, `convert_voice` lavorano minuti
  senza bloccare; lo Store prende `self.lock` solo dentro `_edit` per scrivere il risultato. In
  `api.LUNGHE` e `chat.SENZA_LOCK`, e fuori da `batch`.
- **Nei test** ComfyUI e' su una porta chiusa, `MEDIT_APPLIO`/`MEDIT_DEMUCS_PYTHON`/`MEDIT_ACESTEP_PYTHON`/`MEDIT_SINGER_PYTHON` puntano al vuoto,
  `MEDIT_PRERENDER=0` e
  `cloud._http` si sostituisce: mai la GPU, la rete o la voce vera di chi li lancia.

Quando modifichi:

- **nuovo effetto** → `effects.REGISTRY`. Il test parametrico lo esegue; un effetto di tono vuole un
  test di *direzione* in `tests/test_render.py`.
- **nuovo suono** → `presets.SOUNDS`, poi ritara i livelli.
- **nuovo strumento MCP** → metodo in `store.py`, wrapper in `mcp_server.py` (docstring utile: diventa
  la descrizione), nome in `api.OPS` se serve alla UI, test. La chat lo prende da sola.
- **cambio alla UI** → `cd frontend && npm run build`, altrimenti il server serve il `dist` vecchio.

## 4. Guidare l'editor da agente (MCP)

```
project_create(bpm, key, mode) -> structure -> add_drums / add_chords / add_bassline / add_arpeggio / add_melody
-> set_instrument / add_effect / apply_chain / add_bus + set_send -> preview + analyze_mix
-> backing_map + sing (la voce: solo testo, o testo e note; il report dice cosa correggere)
-> (generate_vocals: una voce generata dall'IA sopra la base, con il testo delle sezioni)
-> review_song -> balance_mix / auto_master -> export_audio (solo se l'utente lo chiede)
```

- L'agente non sente: `preview` (arrangement, piano_roll, mix) e `analyze_mix` sono i suoi occhi.
- `batch` = lista di `{"tool", "args"}` in un blocco atomico con un undo.
- `medit ui` espone lo stesso server su `/mcp/` (porta 8780): chi si collega li' lavora sulla canzone
  aperta nel browser. `open_ui` fa il contrario.
- L'export con l'editor aperto chiede conferma nel browser.

Le regole di composizione e mix stanno in `mcp_server.ISTRUZIONI` e arrivano a qualunque client;
`tests/test_mcp.py` controlla che restino.

## 5. Convenzioni della repo

- Codice e commenti **in italiano**. Quello che legge chi usa l'editor e' **in inglese**.
  `README.md` in inglese, `README.it.md` in italiano: se cambi uno, allinea l'altro.
- Niente dipendenze nuove senza motivo. Core: numpy, scipy, soundfile, mido, Pillow, FastAPI, mcp.
  `tests/test_dipendenze.py` pretende che ogni import sia dichiarato.
- Ogni comportamento nuovo arriva con un test.
