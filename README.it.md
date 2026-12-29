<p align="center"><img src="https://raw.githubusercontent.com/metiutek/editormusic-ai/main/docs/logo.svg" alt="logo medit — editor musicale con IA" width="110"/></p>

<h1 align="center">medit — l'editor musicale (DAW) open source con IA, guidabile a parole</h1>

<p align="center">
  <strong>Chiedi a un'IA di scrivere la tua canzone e guardala lavorare in una DAW vera.</strong><br/>
  Accordi, beat, bassi, melodie, testi e voce — synth e kit di batteria interni, 34 effetti, mix e
  mastering a -14 LUFS. Funziona con <b>Claude Code, Cursor, Codex</b> e qualunque client MCP.
  Gratis, locale, MIT.
</p>

<p align="center">
  <a href="https://github.com/metiutek/editormusic-ai/actions/workflows/ci.yml"><img src="https://github.com/metiutek/editormusic-ai/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
  <a href="https://pypi.org/project/medit-mcp/"><img src="https://img.shields.io/pypi/v/medit-mcp.svg?style=flat-square" alt="versione PyPI"/></a>
  <a href="https://pypi.org/project/medit-mcp/"><img src="https://img.shields.io/pypi/pyversions/medit-mcp.svg?style=flat-square" alt="versioni Python"/></a>
  <img src="https://img.shields.io/badge/strumenti%20MCP-95%2B-blueviolet?style=flat-square" alt="95+ strumenti MCP"/>
  <a href="https://glama.ai/mcp/servers/metiutek/editormusic-ai"><img src="https://glama.ai/mcp/servers/metiutek/editormusic-ai/badges/score.svg" alt="server MCP medit su Glama"/></a>
  <img src="https://img.shields.io/badge/gira-100%25%20in%20locale-brightgreen?style=flat-square" alt="Gira in locale"/>
  <a href="https://github.com/metiutek/editormusic-ai/blob/main/LICENSE"><img src="https://img.shields.io/badge/licenza-MIT-blue?style=flat-square" alt="licenza MIT"/></a>
  <a href="https://github.com/metiutek/editormusic-ai/stargazers"><img src="https://img.shields.io/github/stars/metiutek/editormusic-ai?style=flat-square" alt="stelle GitHub"/></a>
</p>

<p align="center">
  <a href="https://metiutek.github.io/editormusic-ai/"><img src="https://raw.githubusercontent.com/metiutek/editormusic-ai/main/docs/medit-promo.gif?v=3" alt="demo di medit: una traccia house scritta da una frase — batteria, basso, accordi, arpeggio e melodia su tracce vere, mastering automatico, una nota spostata a mano, poi cinque canzoni generate in cinque generi" width="820"/></a><br/>
  <a href="https://metiutek.github.io/editormusic-ai/"><b>▶ Guardalo con l'audio</b></a> · <a href="https://metiutek.github.io/editormusic-ai/#hear"><b>Ascolta sei canzoni in sei generi</b></a>
</p>

<p align="center">
  <a href="https://metiutek.github.io/editormusic-ai/">Sito</a> ·
  <a href="#installazione--3-passi">Installazione</a> ·
  <a href="#collega-il-tuo-agente-ia-mcp">MCP</a> ·
  <a href="#cosa-puoi-chiedere">Esempi</a> ·
  <a href="#domande-frequenti">FAQ</a> ·
  <a href="https://github.com/metiutek/editormusic-ai/blob/main/README.md">🇬🇧 English</a>
</p>

Hai un loop di 8 battute che gira da marzo. Con medit dici cosa manca — *"basso in levare, accordi supersaw,
un lead che resta in testa, poi il master"* — e arriva su tracce vere mentre ascolti. Prendi il mouse e sposta
qualunque nota, quando vuoi.

## Perche' medit

Quasi tutti i tool di "musica con l'IA" ti danno un MP3 finito che non puoi toccare. Le DAW classiche
ti danno ogni manopola e nessun minuto indietro. **medit e' le due cose insieme**: una DAW normale —
arrangiamento, piano roll, mixer, effetti — dove **tutto cio' che fai col mouse lo puo' fare anche un
agente IA su comando**, perche' pulsanti, assistente integrato e agenti MCP chiamano le stesse operazioni.

- 🎹 **Scrive musica vera e modificabile** — le note restano note, gli accordi accordi, ogni passo si annulla con Ctrl+Z.
- 🧠 **Conosce la teoria musicale** — gradi romani, condotta delle voci, scale, 14 generi di batteria, 10 stili di accordi e 9 di basso.
- 👂 **L'agente "ascolta" misurando** — LUFS, true peak, spettro, immagini del piano roll e una revisione della canzone.
- 🎙️ **Registra e intona la tua voce** — registrazione dal microfono, Auto-Tune, catene voce, il tuo modello vocale RVC.
- 🎤 **Una voce che canta il tuo testo** — `sing` mette una voce sulla base, a tempo, sulle note esatte che scrive l'agente (o su una melodia che medit compone sugli accordi). Sillabe, consonanti a tempo, vibrato e respiri sono automatici; ogni sillaba sta su una nota che modifichi nel piano roll.
- 🤖 **IA generativa, locale o cloud** — text to music (canzoni intere cantate, ACE-Step), text to sing (una voce cantata sopra la tua base), loop (Stable Audio), stem (UVR/Demucs). ComfyUI non serve: medit installa ACE-Step da solo.
- 🔒 **Gira sul tuo computer** — niente abbonamento, niente upload, niente watermark. Licenza MIT.

<p align="center">
  <img src="https://raw.githubusercontent.com/metiutek/editormusic-ai/main/docs/medit-editor.webp" alt="medit, l'editor musicale open source con IA: tracce di batteria, basso, accordi, arpeggio e lead sopra il piano roll" width="820"/>
</p>

## Installazione — 3 passi

**1. Installa uv** (installa le app Python per te), poi chiudi e riapri il terminale.

| Windows (PowerShell) | macOS | Linux |
|---|---|---|
| `winget install astral-sh.uv` | `brew install uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

**2. Installa medit**

```bash
uv tool install medit-mcp
```

**3. Apri l'editor**

```bash
medit ui
```

La DAW si apre nel browser su <http://127.0.0.1:8780>. Manca qualcosa? `medit doctor` dice cosa e come
sistemarlo. Aggiorna con `uv tool upgrade medit-mcp`. Preferisci pip? `pip install medit-mcp`.

## Collega il tuo agente IA (MCP)

**Claude Code**

```bash
claude mcp add medit -- uvx medit-mcp                                    # una canzone sua (stdio)
claude mcp add --transport http medit-live http://127.0.0.1:8780/mcp/    # la canzone aperta nel browser
```

**Codex**

```bash
codex mcp add medit -- uvx medit-mcp
```

**Claude Desktop, Cursor, Windsurf** — aggiungi alla configurazione MCP del client
(`claude_desktop_config.json`, `.cursor/mcp.json`, …):

```json
{
  "mcpServers": {
    "medit": { "command": "uvx", "args": ["medit-mcp"] }
  }
}
```

**VS Code** (`.vscode/mcp.json`)

```json
{
  "servers": {
    "medit": { "command": "uvx", "args": ["medit-mcp"] }
  }
}
```

Con `medit ui` aperto, punta il client a `http://127.0.0.1:8780/mcp/`: vedi l'agente lavorare sulla
timeline in tempo reale e puoi prendere il mouse in qualunque momento.

Funziona anche la scheda **Assistant** integrata: con Claude Code installato non c'e' niente da
configurare; altrimenti una chiave Anthropic, un endpoint compatibile OpenAI o un modello Ollama locale.

## Cosa puoi chiedere

> *"Scrivi una canzone lo-fi triste in La minore a 80 BPM: intro, strofa, ritornello. Batteria
> polverosa, accordi di Rhodes, una melodia morbida, poi masterizzala per Spotify."*

> *"Il ritornello deve essere piu' grande: raddoppia la melodia all'ottava, aggiungi un pad e apri la batteria."*

> *"Il basso impasta — sistemalo."* · *"Metti l'Auto-Tune sulla mia ripresa, naturale, nella tonalita' della canzone."*

> *"Separa la voce da questo MP3 e ricantala col mio modello vocale."*

Sotto, l'agente segue la strada di un produttore:

```
project_create(bpm, key) → structure → add_drums / add_chords / add_bassline / add_melody
  → backing_map + sing (la voce)
  → set_instrument / add_effect / add_bus + set_send → preview + analyze_mix
  → review_song → balance_mix / auto_master → export_audio
```

La skill integrata `medit-music` guida i modelli MCP e della chat nella scrittura dei motivi, nell'arrangiamento e nella verifica del render senza ascolto diretto. Prova “Confronta le ultime due battute della strofa con le prime due del ritornello”. `analyze_mix(by_bar=true)` indica RMS, picchi dei campioni, quota di energia sulle basse, correlazione stereo e perdita in mono per un massimo di 64 battute per pagina. Le battute silenziose sono segnalate a parte. Usa `start_bar` ed `end_bar` per scegliere l'intervallo, estremi inclusi.

## Funzioni

| | |
|---|---|
| **Motore di composizione** | Accordi da sigle o gradi romani (`vi IV I V`, `ii7 V7 Imaj7`, `i bVI bIII bVII`) con condotta delle voci da tastierista; 10 stili di accordi, 9 di basso, arpeggiatore, 14 generi di batteria con fill e swing; melodie in notazione testuale (`E5:1 D5:0.5 r:1 [C4 E4 G4]:2`); struttura della canzone con testo per sezione. |
| **Voce che canta** | `sing`: una riga per frase, `9 \| Sot-to_il cie-lo \| E4:.5 E4 G4 A4:1` (o solo il testo: medit compone la melodia sugli accordi). Sillabe e accenti dell'italiano, sinalefe, melisma, consonanti prima del battito, legato, vibrato sulle note lunghe, respiri. `backing_map` legge tonalita', sezioni e accordi della base (MIDI o audio) in poche righe. Il report dice solo cosa non torna, e correggere una riga rifa' solo quella frase. Una voce naturale con `medit singer install` (motore DiffSinger + il voicebank gratuito Chiaki, ~500 MB, credito "Vocal: Chiaki"): tempi e intonazione li decidono i modelli del voicebank, come in OpenUtau. Chiaki e' una voce femminile; con **Voice** nel pannello del suono si canta con un modello di voce di Applio (RVC), per esempio maschile: il voicebank canta dove sta comodo e RVC porta la voce nella sua estensione, e **gender** sposta le formanti. **Style** passa dal canto al **rap**: le sillabe restano esattamente dove sono sul beat, con l'intonazione del parlato nel registro della voce (preset `rap voice`, `female rap voice`). Senza il motore, una voce guida interna abbozza la parte. |
| **Strumenti interni** | 31 suoni — pianoforte, e-piano, organo, pad, archi, supersaw, 808, reese, acid, chitarre, arpa, 5 kit — sintesi sottrattiva (PolyBLEP), FM e Karplus-Strong in numpy, livelli tarati in LUFS. Piu' un sampler per i tuoi file. |
| **Strumenti veri** | 23 strumenti registrati da scaricare quando servono — pianoforte Steinway, Rhodes, chitarre acustiche ed elettriche, basso elettrico e contrabbasso, due batterie dal vivo, archi, ottoni, legni, arpa — con strati di intensita', round robin, articolazioni, campioni di rilascio e legato. Liberi per la tua musica (pubblico dominio e CC0; il Rhodes e' CC BY). `instrument_import` trasforma in strumenti i tuoi file SFZ o le tue cartelle di campioni, `medit instruments` li gestisce |
| **Musicisti, non griglie** | `perform` suona le note scritte come un musicista: batteristi con due mani e note fantasma, accordi diteggiati sulle sei corde con pennate su e giu', rullate di hi-hat trap, basso che scivola, pedale del piano, archi che respirano. Amplificatori per chitarra e basso con la cassa microfonata |
| **Note che si muovono** | Una nota lunga non e' una linea piatta: sugli strumenti veri si gonfia e si spegne (`dyn`: `<`, `>`, `<>` o una tua curva in dB), passando dalla registrazione piano a quella forte. `perform` da' forma alle frasi intere di archi e fiati |
| **Da un giro a una canzone** | `arrange` trasforma un giro completo in intro, strofe, ritornelli e finale: strofe piu' vuote, ritornelli pieni, fill, stacchi e crescendo prima di salire, l'ultimo accordo tenuto |
| **Pedali e i tuoi plugin** | Wah-wah (col tocco, a tempo o disegnando il pedale), octaver (pulito per gli accordi, analogico per i riff), amplificatori, fuzz e distorsione. Anche i tuoi effetti VST3: `pip install pedalboard`, poi aggiungi l'effetto *VST3 plugin*. Girano in un processo a parte: se uno si blocca si salta, senza fermare la canzone |
| **Raddoppio vero** | `double_track` suona la parte una seconda volta — un altro tempo, un altro tocco, mai la stessa registrazione di una nota — e mette le due riprese a sinistra e a destra |
| **Mix e mastering** | 34 effetti (Auto-Tune, pitch shift, EQ parametrico e grafico a 10 bande, compressore, multibanda, transient shaper, de-esser, limiter a picco vero, riverbero a convoluzione, delay a tempo, doubler, chorus, phaser, exciter, saturazione, lo-fi…), 30 catene pronte, bus e mandate, automazioni, `balance_mix`, `auto_master` a -14 LUFS / -1 dBTP. |
| **Analisi che l'agente legge** | `preview` restituisce arrangiamento, piano roll o spettrogramma come immagine; `analyze_mix` da' LUFS (BS.1770), true peak, bande e stereo; `review_song` segnala clipping, impasti, durezze, note fuori tonalita', basso nel registro sbagliato — ognuno con lo strumento che lo sistema. |
| **Registrazione voce** | Premi R: la canzone suona e il microfono registra dal cursore, latenza compensata, con guadagno d'ingresso e **Set level** in un clic (canti la parte piu' forte per 4 s, i picchi finiscono a -8 dBFS), metronomo, count-in e gobbo karaoke (la riga corrente si colora a tempo, sotto la prossima, grandezza del testo A−/A+; `5 | riga` fissa una riga alla battuta 5). **Testo a tempo**: incolla il testo (o chiedilo all'assistente) e ogni sillaba finisce a tempo su una traccia guida muta — un flow rap in sedicesimi con le toniche sui tempi, o una melodia cantata — cosi' le parole si vedono sulla timeline e si accendono una per una mentre registri; togli il mute per sentire il flow, sposta le sillabe nel piano roll per cambiarlo. **Fix timing** rimette sul beat un take fuori tempo (sedicesimi, ottavi, terzine; forza 70-100%), sillaba per sillaba, senza toccare l'intonazione. Un clic aggiunge Auto-Tune (naturale o robotico), una catena voce pop o un raddoppio. |
| **I tuoi file** | Importa WAV, MP3, FLAC, OGG, AIFF (m4a e video con ffmpeg) con rilevamento di BPM e tonalita'; importa/esporta MIDI; esporta mix e stem. |
| **IA generativa** | `generate_song` — canzone intera cantata da uno stile e dal tuo testo (ACE-Step 1.5 in ComfyUI o installato da medit, o ElevenLabs Music); `generate_vocals` — **text to sing**: una voce (o una parte di chitarra, basso, batteria…) generata sopra una base che hai gia', la canzone o una clip audio; `generate_audio` — loop ed effetti lunghi N battute (Stable Audio, Replicate); `separate_stems` — voce/batteria/basso con i tuoi modelli di **Ultimate Vocal Remover** o Demucs; `audio_to_midi` — canticchiato o beatbox in note; `convert_voice` / `voice_cover` — ricanta con **il tuo modello vocale** (Applio RVC). Tutto su tracce nuove. |
| **Memoria** | Preferenze condivise fra le canzoni, domande cliccabili nell'editor, versioni confrontabili, chat salvata accanto a ogni canzone. |
| **Comandi / nella chat** | Scrivi `/` nell'assistente: tutti i comandi di Claude Code (skill, plugin, comandi tuoi, `/context`, `/compact`, `/usage`…) quando il motore e' Claude Code, piu' i prompt salvati di Codex, Gemini CLI, Cursor, GitHub Copilot, OpenCode e Windsurf, che medit completa con i tuoi argomenti e passa a qualunque modello. `/clear`, `/model`, `/effort`, `/help` valgono sempre. |
| **Progetti** | Schermata iniziale con le canzoni recenti; raccolte (un album, un EP, un artista, un cliente) con descrizione e memoria proprie che l'assistente legge in ogni canzone; rinomina, duplica, sposta ed elimina le canzoni, con un cestino di 30 giorni. |

## Confronto

| | medit | Generatori di canzoni IA | DAW classiche |
|---|---|---|---|
| Risultato modificabile (note, tracce, effetti) | ✅ | ❌ un file audio | ✅ |
| Un agente IA fa il lavoro | ✅ 95+ strumenti MCP | ✅ solo prompt | ❌ |
| Mix e master a una loudness obiettivo | ✅ automatico + manuale | ❌ | a mano |
| In locale, senza abbonamento | ✅ | ❌ | dipende |
| Open source | ✅ MIT | ❌ | raramente |

## Domande frequenti

**medit e' gratis?** Si'. Licenza MIT, niente account, niente watermark. I servizi cloud (ElevenLabs,
Replicate) sono opzionali e usano la tua chiave.

**Claude (o ChatGPT, Cursor, Codex) puo' fare musica con medit?** Si' — qualunque client che parla il
Model Context Protocol riceve piu' di 95 strumenti: comporre, arrangiare, mixare, masterizzare, analizzare, esportare.

**medit e' un'alternativa a Suno o Udio?** Risolve un altro problema: i generatori danno un file audio finito,
medit scrive note, tracce ed effetti che cambi uno per uno. Puo' anche generare canzoni intere cantate in locale
con ACE-Step e metterle su una traccia.

**E' un'alternativa gratis a FL Studio, Ableton Live o GarageBand?** Copre il cuore: tracce, piano roll, synth,
kit di batteria, sampler, registrazione, automazioni, mixer, mastering. Carica effetti VST3, non strumenti VST.

**Serve una GPU?** No. DAW, synth, effetti e analisi girano sulla CPU in numpy. Solo i modelli
generativi opzionali (ACE-Step, Stable Audio, RVC, Demucs) vogliono una GPU.

**Serve ComfyUI per l'IA?** No. Se hai ComfyUI con ACE-Step, medit lo usa. Se no, il pannello IA
(o `medit acestep install`) scarica ACE-Step 1.5 e il suo ambiente in `~/.medit/acestep`; i modelli si
scaricano al primo uso. Basta una GPU NVIDIA da 4 GB, solo piu' lenta.

**Posso usare i miei campioni e le mie registrazioni?** Si': trascina i file audio (o video — mp4, mov, mkv, webm, avi… — medit ne tiene solo l'audio), usa il sampler o
registra dal microfono. L'audio importato non viene mai riscritto.

**Cosa esporta?** WAV, FLAC, MP3, OGG, MIDI e stem per traccia.

**Windows, macOS, Linux?** Tutti e tre; Python 3.10+.

## Progetti gemelli

Stessa filosofia, stesso modo di lavorare con l'agente:
[**vedit**](https://github.com/metiutek/editorvideo-ai) — editor video con IA ·
[**pedit**](https://github.com/metiutek/editorimage-ai) — editor immagini con IA.

## Contribuire

Issue e pull request benvenute — vedi [CONTRIBUTING.md](https://github.com/metiutek/editormusic-ai/blob/main/CONTRIBUTING.md)
e [AGENTS.md](https://github.com/metiutek/editormusic-ai/blob/main/AGENTS.md) (il contratto per persone e agenti di codice).
Test: `pytest` e `cd frontend && npm run build && npm test`.

Se medit ti e' utile, una ⭐ aiuta altri musicisti e sviluppatori a trovarlo.

[Licenza MIT](https://github.com/metiutek/editormusic-ai/blob/main/LICENSE).

<p align="center"><sub>Made by <a href="https://metiu.xyz"><b>metiu</b></a><br/>Musica della demo: fatta con medit.</sub></p>
