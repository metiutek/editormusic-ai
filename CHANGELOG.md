# Changelog

## Unreleased

- **Strumenti veri**: nuovo motore `sampled` che suona registrazioni di strumenti come un campionatore
  professionale (strati di intensita', round robin, articolazioni per traccia e per nota, campioni di rilascio,
  legato e glide, hi-hat che si strozza). 23 strumenti liberi da scaricare (`list_instruments`,
  `instrument_install`, pulsante Instruments nell'editor, `medit instruments`) e i propri da importare, SFZ o
  cartelle di WAV (`instrument_import`).
  L'assistente scarica solo col permesso: l'editor mostra nome, peso e licenza e aspetta il si'.
  All'installazione si misurano intonazione d'ottava, ritardo d'attacco e livello, cosi' ogni strumento entra
  a tempo e al volume giusto, e si livellano le registrazioni che saltano fuori dalle vicine (fino a 8 dB nei violini). Lo scaricamento funziona anche dove Windows tiene certificati radice scaduti.
- L'assistente e gli agenti MCP usano i suoni `real ...` per le parti acustiche ed elettriche e propongono di
  scaricare lo strumento che manca; 808, kit trap, pad e lead restano synth.
- **Pedali**: `wah` (col tocco, a tempo, col pedale automatizzabile) e `octaver` (pulito o analogico), con tre
  catene nuove: funk wah, lead amp, octave fuzz.
- **Plugin VST3 dell'utente** come effetti (`list_vst`, effetto `vst`, pannello con le loro manopole). Serve
  `pedalboard`, facoltativo; girano in un processo a parte e uno che si blocca non ferma la canzone.
- **Dinamica dentro la nota** (`dyn`): crescendo, diminuendo e note che si gonfiano sugli strumenti veri,
  passando dalla registrazione piano a quella forte. `perform` la scrive da solo su archi e fiati.
- **`arrange`**: da un giro con tutti gli strumenti a una canzone intera. L'energia di ogni sezione decide chi
  suona e quanto; fill, stacchi e crescendo prima di salire, finale tenuto.
- **`double_track`**: la stessa parte suonata due volte, a sinistra e a destra, mai con la stessa registrazione
  (anche dal menu della traccia). Le note ribattute degli strumenti con una presa sola non sono piu' identiche.
- **`perform`**: una parte scritta sulla griglia suonata come un musicista (batteria, hi-hat trap, chitarra,
  basso, tasti, archi, fiati), con `feel` avanti, a tempo o rilassato.
- **Effetto `amp`**: preamplificatore a valvole, toni e cassa microfonata per chitarra e basso, con quattro
  catene pronte, piu' una per le batterie registrate.
- `add_drums` su una traccia con un kit registrato non lo sostituisce piu' con uno sintetico.
- **Testo a tempo per chi registra** (`lyrics_guide`): ogni sillaba su una traccia guida muta, rap o cantato; timeline
  e gobbo karaoke mostrano le parole mentre la canzone suona. Il report segnala le righe troppo fitte.
- **Livello del microfono**: guadagno d'ingresso e pulsante **Set level** (si canta forte per 4 s, i picchi vanno a -8 dBFS).
- **Import dai video** (mp4, mov, mkv, webm, avi...): medit ne tiene solo l'audio; un video muto lo dice chiaramente.
- Separazione delle tracce (UVR e Demucs): se la GPU non ha memoria si rifa' sulla CPU invece di fallire.
- Le copie in cartelle temporanee non finiscono piu' fra le canzoni recenti; gli errori degli strumenti MCP
  arrivano all'agente col loro messaggio.
- **Nuovo promo, pagina e README**: video con una traccia house scritta da medit e cinque canzoni generate
  con ACE-Step, sei canzoni diverse in sei generi da ascoltare sul sito, configurazione per Codex e VS Code, numero degli strumenti MCP coerente ovunque.
- **`medit update`** (o `medit upgrade`): con l'installazione dalla repo scarica le novita' e ricompila
  l'interfaccia solo se serve. Con quella da PyPI dice il comando da lanciare.
- **File browser su Windows con un disco illeggibile**: un'unita' con un file system che Windows non
  riconosce (WinError 1005) faceva rispondere 500 a `/api/browse` fino a Python 3.13; ora si salta.
- **Progetti e raccolte** (come in vedit): schermata iniziale con le canzoni recenti e le raccolte;
  una raccolta e' una cartella di canzoni (album, EP, artista, cliente) con descrizione e memoria comuni
  che l'assistente e l'agente MCP ricevono in ogni sua canzone (`remember` con `scope="collection"`,
  `projects`, `collection_create`, `project_create(collection=)`). Menu "⋯" su ogni canzone e sul nome in
  testata: rinomina (file e cartella), duplica (con gli asset), sposta in una raccolta o in una cartella,
  elimina nel cestino (30 giorni, ripristinabile). Chat, versioni e `_assets` viaggiano con la canzone.
- UI: il Mixer e il Master chiudono il piano roll (prima si accendevano senza mostrarsi); Esc chiude la
  finestra in cima; Apri non mostra piu' i file `.chat.json` e le cartelle `.versions`; `/api/state` piu'
  veloce (non controlla piu' Applio a ogni caricamento).
- **Play senza buchi su PC lenti**: se il server ci metteva piu' di un pezzo a renderizzarlo, il player
  restava indietro per sempre (audio a scatti, poi muto col cursore che avanzava). Ora salta avanti quando
  e' in ritardo, allunga i pezzi quando il server e' lento e tiene il buffer lungo quanto la latenza.
- Clip audio: ogni pezzo ritaglia solo il suo tratto del file (prima copiava, ricampionava e sfumava il
  file intero a ogni pezzo). Pre-render a blocchi, fermato subito da una modifica nuova; il primo pezzo
  non rilancia piu' il pre-render.

## 0.4.0 — 2026-11-27

- **Pannello traccia** in basso (si apre selezionando traccia o clip): preset per famiglia, manopole
  rapide Reverb/Pan/Volume, rack di effetti a schede con libreria, schede Clip/Track/Sound/Master;
  Mixer e Master stanno li'. EQ parametrico/grafico con curva e spettro vero, compressore con curva di
  trasferimento, riduzione di guadagno nel tempo e meter IN/GR/OUT (`/api/fxview`, stesso codice del render).
- **Play a blocchi in tempo reale**: render a pezzi di 3 s dal cursore (`/api/chunk`, identico al render
  intero); le modifiche durante il play ricalcolano solo i pezzi avanti, con dissolvenza.
- Registrazione voce dal vivo: scelta ingresso, meter, ascolto in cuffia, calibrazione della latenza,
  arma (R), metronomo con count-in, vista del testo. Preset voce nuovi (natural, podcast, rap, trap,
  robot, dreamy, stadium).
- "Made by metiu" in fondo al pannello laterale, con link a metiu.xyz.
- README riscritto (installazione in 3 passi, configurazione dei client MCP, esempi, confronto, FAQ),
  sito su GitHub Pages (`docs/`), CONTRIBUTING, SECURITY, template di issue e PR, CITATION.cff.
- **Registrazione dal microfono**: R o il tasto rosso; la canzone suona, la ripresa (WAV float dal
  segnale grezzo, AudioWorklet) parte dal cursore con la latenza compensata e va sulla traccia audio
  scelta o su una nuova "Vocals"; se si sovrappone a una ripresa vecchia va su una traccia sotto.
  `POST /api/record`, un solo undo.
- **Auto-Tune** (`autotune`): YIN + TD-PSOLA, scala della canzone o scelta, velocita' di correzione
  (0 = robotico), humanize, formanti intatte. Pulsanti Auto-Tune / Hard tune / Pop vocal chain / Double
  nell'Inspector delle tracce audio; catene `vocal tuned`, `vocal hard tune`, `vocal pop`.
- Effetti nuovi: `pitch_shift` (phase vocoder, o PSOLA per la voce), `vibrato`, `doubler`, `phaser`,
  `ring_mod`, `exciter`, `graphic_eq` (10 bande), `transient`, `multiband`. Il menu effetti e'
  diviso per categoria.

## 0.3.0 — 2026-11-26

- Modelli di **Ultimate Vocal Remover** (MDX-Net, VR, MDX23C, Roformer): `separate_stems(engine="uvr")`
  usa quelli di UVR installato; `stem_models` li elenca; `medit uvr install` crea il runner sopra
  l'ambiente di Applio (riusa torch con CUDA, Applio non viene toccato).
- **Applio dentro medit**: `convert_voice` con tutte le opzioni (metodo f0, index, protect, autotune,
  riduzione rumore, formanti, split); `voice_cover` = UVR voce/base -> tua voce -> sulla base;
  `applio_ui` avvia l'interfaccia di Applio e la mostra in un riquadro dell'editor.
- **Pannelli ridimensionabili** (laterale, piano roll, nomi delle tracce; la misura resta) e **allegati in
  chat** (graffetta, trascina, incolla: audio, MIDI, testi letti dall'assistente, immagini).

## 0.2.0 — 2026-11-26

IA generativa, sempre non distruttiva (tracce nuove, originale solo silenziato):
- `generate_song`: canzone intera anche cantata da stile + testo (testi delle sezioni se omessi),
  con ACE-Step 1.5 in ComfyUI o ElevenLabs Music;
- `generate_audio`: loop, strumenti, effetti lunghi N battute (Stable Audio Open in ComfyUI,
  ElevenLabs, Replicate);
- `separate_stems` con Demucs (extra `stems`), `audio_to_midi` (melodia YIN e beatbox, numpy),
  `convert_voice` con i modelli RVC dell'utente in Applio;
- `ai_status`, `ai_services` (chiavi solo da UI/CLI), `comfy_settings`, `voice_models`; scheda AI
  nella UI; `medit key`, `medit ai`; le operazioni lunghe non bloccano l'editor.

## 0.1.0 — 2026-11-26

Prima versione: DAW con tracce MIDI/audio/bus, 5 motori di sintesi, 31 suoni, 21 effetti,
automazioni, teoria musicale e generatori, analisi LUFS/true peak, review, auto master,
import/export audio e MIDI, 83 strumenti MCP, UI React (arrangiamento, piano roll, mixer, chat).
