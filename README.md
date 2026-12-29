<p align="center"><img src="https://raw.githubusercontent.com/metiutek/editormusic-ai/main/docs/logo.svg" alt="medit logo — AI music editor" width="110"/></p>

<h1 align="center">medit — the open-source AI music editor (DAW) you can drive with words</h1>

<p align="center">
  <strong>Tell an AI to write your song, and watch it happen in a real DAW.</strong><br/>
  Chords, beats, bass lines, melodies, lyrics and vocals — built-in synths and drum kits, 34 effects,
  mixing and mastering to -14 LUFS. Works with <b>Claude Code, Cursor, Codex</b> and any MCP client.
  Free, local, MIT.
</p>

<p align="center">
  <a href="https://github.com/metiutek/editormusic-ai/actions/workflows/ci.yml"><img src="https://github.com/metiutek/editormusic-ai/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
  <a href="https://pypi.org/project/medit-mcp/"><img src="https://img.shields.io/pypi/v/medit-mcp.svg?style=flat-square" alt="PyPI version"/></a>
  <a href="https://pypi.org/project/medit-mcp/"><img src="https://img.shields.io/pypi/pyversions/medit-mcp.svg?style=flat-square" alt="Python versions"/></a>
  <img src="https://img.shields.io/badge/MCP%20tools-95%2B-blueviolet?style=flat-square" alt="95+ MCP tools"/>
  <a href="https://glama.ai/mcp/servers/metiutek/editormusic-ai"><img src="https://glama.ai/mcp/servers/metiutek/editormusic-ai/badges/score.svg" alt="medit MCP server on Glama"/></a>
  <img src="https://img.shields.io/badge/runs-100%25%20local-brightgreen?style=flat-square" alt="Runs locally"/>
  <a href="https://github.com/metiutek/editormusic-ai/blob/main/LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT license"/></a>
  <a href="https://github.com/metiutek/editormusic-ai/stargazers"><img src="https://img.shields.io/github/stars/metiutek/editormusic-ai?style=flat-square" alt="GitHub stars"/></a>
</p>

<p align="center">
  <a href="https://metiutek.github.io/editormusic-ai/"><img src="https://raw.githubusercontent.com/metiutek/editormusic-ai/main/docs/medit-promo.gif?v=3" alt="medit demo: a house track written from one sentence — drums, bass, chords, arpeggio and melody on real tracks, automatic mastering, a note moved by hand, then five songs generated in five genres" width="820"/></a><br/>
  <a href="https://metiutek.github.io/editormusic-ai/"><b>▶ Watch it with sound</b></a> · <a href="https://metiutek.github.io/editormusic-ai/#hear"><b>Hear six songs in six genres</b></a>
</p>

<p align="center">
  <a href="https://metiutek.github.io/editormusic-ai/">Website</a> ·
  <a href="#install--3-steps">Install</a> ·
  <a href="#connect-your-ai-agent-mcp">MCP setup</a> ·
  <a href="#what-you-can-ask">Examples</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="https://github.com/metiutek/editormusic-ai/blob/main/README.it.md">🇮🇹 Italiano</a>
</p>

You have an 8-bar loop that has been on repeat since March. With medit you say what is missing — *"offbeat
bass, supersaw chords, a catchy lead, then master it"* — and it lands on real tracks while you listen.
Grab the mouse and move any note at any point.

## Why medit

Most "AI music" tools hand you a finished MP3 you cannot touch. Classic DAWs give you every knob and
none of your time back. **medit is both at once**: an ordinary DAW — arrangement, piano roll, mixer,
effects — where **everything you can do with the mouse, an AI agent can also do on command**, because
the buttons, the built-in assistant and any MCP agent call the exact same operations.

- 🎹 **Writes real, editable music** — notes stay notes, chords stay chords, every step undoes with Ctrl+Z.
- 🧠 **Knows music theory** — roman numerals, voice leading, scales, 14 drum genres, 10 chord and 9 bass styles.
- 👂 **The agent "listens" by measuring** — LUFS, true peak, spectrum, piano-roll images and a song review.
- 🎙️ **Records and tunes your voice** — mic recording, Auto-Tune, vocal chains, your own RVC voice model.
- 🎤 **A voice that sings your lyrics** — `sing` puts a voice on the backing, in time, on the exact notes the agent writes (or on a melody medit composes on the chords). Syllables, consonant timing, vibrato and breaths are automatic; every syllable sits on a note you can edit in the piano roll.
- 🤖 **Generative AI, local or cloud** — text to music (whole sung songs, ACE-Step), text to sing (a voice sung over your own backing track), loops (Stable Audio), stems (UVR/Demucs). No ComfyUI required: medit installs ACE-Step itself.
- 🔒 **Runs on your machine** — no subscription, no upload, no watermark. MIT licensed.

<p align="center">
  <img src="https://raw.githubusercontent.com/metiutek/editormusic-ai/main/docs/medit-editor.webp" alt="medit, the open-source AI music editor: drums, bass, chords, arpeggio and lead tracks above a piano roll" width="820"/>
</p>

## Install — 3 steps

**1. Install uv** (it installs Python apps for you), then close and reopen the terminal.

| Windows (PowerShell) | macOS | Linux |
|---|---|---|
| `winget install astral-sh.uv` | `brew install uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

**2. Install medit**

```bash
uv tool install medit-mcp
```

**3. Open the editor**

```bash
medit ui
```

The DAW opens in your browser at <http://127.0.0.1:8780>. Something missing? `medit doctor` tells you
what and how to fix it. Update with `uv tool upgrade medit-mcp`. Prefer pip? `pip install medit-mcp`.

## Connect your AI agent (MCP)

**Claude Code**

```bash
claude mcp add medit -- uvx medit-mcp                                    # its own song (stdio)
claude mcp add --transport http medit-live http://127.0.0.1:8780/mcp/    # the song open in your browser
```

**Codex**

```bash
codex mcp add medit -- uvx medit-mcp
```

**Claude Desktop, Cursor, Windsurf** — add to the client's MCP config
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

With `medit ui` running, point the client at `http://127.0.0.1:8780/mcp/` instead and you watch the
agent work on the timeline in real time — and can grab the mouse at any moment.

The built-in **Assistant** tab works too: with Claude Code installed there is nothing to configure;
otherwise use an Anthropic key, any OpenAI-compatible endpoint or a local Ollama model.

## What you can ask

> *"Write a sad lo-fi song in A minor at 80 BPM: intro, verse, chorus. Dusty drums, Rhodes chords,
> a soft lead melody, then master it for Spotify."*

> *"The chorus needs to be bigger: double the melody an octave up, add a pad and open the drums."*

> *"The bass is muddy — fix it."* · *"Put Auto-Tune on my vocal take, natural, in the song's key."*

> *"Separate the vocals from this MP3 and re-sing them with my voice model."*

Under the hood the agent follows the same path a producer would:

```
project_create(bpm, key) → structure → add_drums / add_chords / add_bassline / add_melody
  → backing_map + sing (the vocal)
  → set_instrument / add_effect / add_bus + set_send → preview + analyze_mix
  → review_song → balance_mix / auto_master → export_audio
```

The built-in `medit-music` skill guides MCP and chat models through writing motifs, arranging parts and checking the rendered audio without listening. Try “Compare the last two bars of the verse with the first two of the chorus.” `analyze_mix(by_bar=true)` reports RMS, sample peaks, low-frequency energy share, stereo correlation and mono loss for up to 64 bars per page. Silent bars are marked separately. Use `start_bar` and `end_bar` for an inclusive range.

## Features

| | |
|---|---|
| **Composition engine** | Chords from symbols or roman numerals (`vi IV I V`, `ii7 V7 Imaj7`, `i bVI bIII bVII`) with keyboard-player voice leading; 10 chord styles, 9 bass styles, arpeggiator, 14 drum genres with fills and swing; melodies in a text notation (`E5:1 D5:0.5 r:1 [C4 E4 G4]:2`); song structure with lyrics per section. |
| **Singing voice** | `sing`: one line per phrase, `9 \| Sot-to_il cie-lo \| E4:.5 E4 G4 A4:1` (or just the lyrics: medit composes the melody on the chords). Italian syllables and stress, sinalefe, melisma, consonants before the beat, legato, vibrato on long notes, breaths. `backing_map` reads key, sections and chords of the backing (MIDI or audio) in a few lines. The report lists only what is off, and fixing a line re-renders only that phrase. A natural voice with `medit singer install` (DiffSinger engine + the free Chiaki voicebank, ~500 MB, credit "Vocal: Chiaki"): timing and pitch come from the voicebank's own models, like in OpenUtau. Chiaki is a female voice; pick **Voice** in the sound panel to sing with an Applio (RVC) voice model instead, for example a male one: the voicebank sings where it is comfortable and RVC brings the voice to its range, and **gender** shifts the formants. **Style** switches between singing and **rap**: the syllables stay exactly where they are on the beat with a spoken intonation in the voice's speaking register (presets `rap voice`, `female rap voice`). Without the engine a built-in guide voice sketches the part. |
| **Built-in instruments** | 31 sounds — piano, e-piano, organ, pads, strings, supersaw, 808, reese, acid, guitars, harp, 5 drum kits — subtractive (PolyBLEP), FM and Karplus-Strong synthesis in numpy, levels calibrated in LUFS. Plus a sampler for your own files. |
| **Real instruments** | 23 recorded instruments to download when you need them — Steinway grand, Rhodes, acoustic and electric guitars, electric and upright bass, two live drum kits, strings, brass, woodwinds, harp — with velocity layers, round robin, articulations, release samples and legato. Free for your music (public domain and CC0; the Rhodes is CC BY). `instrument_import` turns your own SFZ files or sample folders into instruments, `medit instruments` manages them |
| **Players, not grids** | `perform` plays the written notes like a musician: drummers with two hands and ghost notes, guitar chords fingered on six strings and strummed up and down, trap hi-hat rolls, bass slides, piano pedal, strings that breathe. Guitar and bass amplifiers with miked cabinets |
| **Notes that move** | A long note is not a flat line: on real instruments it swells and fades inside (`dyn`: `<`, `>`, `<>` or your own curve in dB), crossing from the soft recording to the loud one. `perform` shapes whole phrases of strings and winds |
| **From a loop to a song** | `arrange` turns one full loop into intro, verses, choruses and an ending: emptier verses, fuller choruses, fills, stops and crescendos before a lift, a held last chord |
| **Pedals and your own plugins** | Wah-wah (touch, tempo or a drawn pedal move), octaver (clean for chords, analog for riffs), amps, fuzz and distortion. Your VST3 effects too: `pip install pedalboard`, then add the effect *VST3 plugin*. They run in a separate process, so one that hangs is skipped instead of freezing the song |
| **Real double tracking** | `double_track` plays the part a second time — other timing, other touch, never the same recording of a note — and puts the two takes left and right |
| **Mixing & mastering** | 34 effects (Auto-Tune, pitch shift, parametric and 10-band graphic EQ, compressor, multiband, transient shaper, de-esser, true-peak limiter, convolution reverb, tempo-synced delay, doubler, chorus, phaser, exciter, saturation, lo-fi…), 30 ready chains, buses and sends, automation, `balance_mix` gain staging, `auto_master` to -14 LUFS / -1 dBTP. |
| **Analysis the agent can read** | `preview` returns arrangement, piano roll or spectrogram as an image; `analyze_mix` gives LUFS (BS.1770), true peak, band balance and stereo; `review_song` flags clipping, mud, harshness, notes out of key, bass in the wrong register — each with the tool that fixes it. |
| **Vocal recording** | Press R: the song plays and the mic records from the playhead, latency compensated, with input gain and one-click **Set level** (sing the loudest part for 4 s, peaks land at -8 dBFS), metronome, count-in and a karaoke prompter (the current line fills in time, the next one below, text size A−/A+; `5 | line` pins a line to bar 5). **Lyrics on the beat**: paste your lyrics (or ask the Assistant) and every syllable lands in time on a muted guide track — a rap flow on 16ths with the stresses on the beats, or a sung melody — so the words show on the timeline and light up word by word while you record; unmute it to hear the flow, move syllables in the piano roll to change it. **Fix timing** puts an off-beat take on the grid (16ths, 8ths, triplets; 70-100% strength), syllable by syllable, pitch untouched. One click adds Auto-Tune (natural or hard), a pop vocal chain or a double. |
| **Your files** | Import WAV, MP3, FLAC, OGG, AIFF (m4a and video with ffmpeg) with BPM and key detection; import/export MIDI; export mixdown and stems. |
| **Generative AI** | `generate_song` — a whole sung song from a style and your lyrics (ACE-Step 1.5 in ComfyUI or installed by medit, or ElevenLabs Music); `generate_vocals` — **text to sing**: a vocal (or a guitar, bass, drums… part) generated over a backing you already have, the song or an audio clip; `generate_audio` — loops and effects N bars long (Stable Audio, Replicate); `separate_stems` — vocals/drums/bass with your **Ultimate Vocal Remover** models or Demucs; `audio_to_midi` — humming or beatbox to notes; `convert_voice` / `voice_cover` — re-sing with **your own voice model** (Applio RVC). Everything lands on new tracks. |
| **Memory** | Preferences shared across songs, clickable questions in the editor, versions to compare, a chat saved next to each song. |
| **Slash commands in the chat** | Type `/` in the assistant: every Claude Code command (skills, plugins, your own commands, `/context`, `/compact`, `/usage`…) when Claude Code is the model, plus the saved prompts of Codex, Gemini CLI, Cursor, GitHub Copilot, OpenCode and Windsurf, which medit fills in with your arguments and hands to any model. `/clear`, `/model`, `/effort`, `/help` work everywhere. |
| **Projects** | A start screen with recent songs; collections (an album, an EP, an artist, a client) with their own description and memory the assistant reads in every song; rename, duplicate, move and delete songs, with a 30-day trash. |

## How it compares

| | medit | AI song generators | Classic DAWs |
|---|---|---|---|
| Editable result (notes, tracks, effects) | ✅ | ❌ one audio file | ✅ |
| An AI agent does the work | ✅ 95+ MCP tools | ✅ prompt only | ❌ |
| Mix & master to a loudness target | ✅ automatic + manual | ❌ | manual |
| Runs locally, no subscription | ✅ | ❌ | depends |
| Open source | ✅ MIT | ❌ | rarely |

## FAQ

**Is medit free?** Yes. MIT license, no account, no watermark. Cloud services (ElevenLabs, Replicate)
are optional and use your own key.

**Can Claude (or ChatGPT, Cursor, Codex) make music with it?** Yes — any client that speaks the
Model Context Protocol gets more than 95 tools: compose, arrange, mix, master, analyze and export.

**Is medit an alternative to Suno or Udio?** It solves a different problem: song generators return one
finished audio file, medit writes notes, tracks and effects you can change one by one. It can also generate
whole sung songs locally with ACE-Step and put them on a track.

**Is it a free alternative to FL Studio, Ableton Live or GarageBand?** It covers the core — tracks, piano roll,
synths, drum kits, sampler, recording, automation, mixer, mastering. It hosts VST3 effects, not VST instruments.

**Does it need a GPU?** No. The DAW, synths, effects and analysis run on the CPU in numpy. Only the
optional generative models (ACE-Step, Stable Audio, RVC, Demucs) want a GPU.

**Do I need ComfyUI for the AI?** No. If you have ComfyUI with ACE-Step, medit uses it. If not, the AI panel
(or `medit acestep install`) downloads ACE-Step 1.5 and its environment into `~/.medit/acestep`; the models
download on first use. A 4 GB NVIDIA GPU is enough, just slower.

**Can I use my own samples and recordings?** Yes: drag audio files in (or videos — mp4, mov, mkv, webm, avi… — medit keeps only their audio), use the sampler, or record
from the microphone. Imported audio is never rewritten.

**What does it export?** WAV, FLAC, MP3, OGG, MIDI and per-track stems.

**Windows, macOS, Linux?** All three; Python 3.10+.

## Sister projects

Same philosophy, same agent workflow:
[**vedit**](https://github.com/metiutek/editorvideo-ai) — AI video editor ·
[**pedit**](https://github.com/metiutek/editorimage-ai) — AI image editor.

## Contributing

Issues and pull requests are welcome — see [CONTRIBUTING.md](https://github.com/metiutek/editormusic-ai/blob/main/CONTRIBUTING.md)
and [AGENTS.md](https://github.com/metiutek/editormusic-ai/blob/main/AGENTS.md) (the contract for humans and coding agents).
Tests: `pytest` and `cd frontend && npm run build && npm test`.

If medit is useful to you, a ⭐ helps other musicians and developers find it.

[MIT license](https://github.com/metiutek/editormusic-ai/blob/main/LICENSE).

<p align="center"><sub>Created by <a href="https://metiu.xyz/"><b>Mattia Cibin (Metiu)</b></a> — independent developer from Italy.<br/>Music in the demo: made with medit.</sub></p>
