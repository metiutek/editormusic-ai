// Riproduzione a pezzi senza browser: orologio virtuale, AudioContext e fetch finti, un server
// che ci mette quanto gli si dice. Si misura quanta parte del tempo suona davvero e se ogni
// pezzo cade al punto giusto della canzone. node test-player.mjs [percorso di player.js]
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'

let T = 0                                   // il tempo, in secondi, uguale per contesto audio e timer
let timers = []
let nextId = 1
const addTimer = (fn, ms, every) => { const id = nextId++; timers.push({ id, at: T + Math.max(0, ms) / 1000, fn, every: every ? ms / 1000 : 0 }); return id }
globalThis.setInterval = (fn, ms) => addTimer(fn, ms, true)
globalThis.setTimeout = (fn, ms) => addTimer(fn, ms || 0, false)
globalThis.clearInterval = globalThis.clearTimeout = id => { timers = timers.filter(t => t.id !== id) }
Object.defineProperty(globalThis, 'performance', { value: { now: () => T * 1000 }, configurable: true })

let fonti = []                              // ogni pezzo messo in coda: [inizio, fine] nel contesto, e da dove della canzone
class Ctx {
  get currentTime() { return T }
  get destination() { return {} }
  async resume() {}
  createGain() {
    return { gain: { value: 1, setValueAtTime() {}, linearRampToValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect: x => x }
  }
  createBufferSource() {
    const s = { buffer: null, onended: null, connect: x => x,
      start(at, off = 0) { s.f = { at, off, fine: at + s.buffer.duration - off, song: s.buffer.song + off }; fonti.push(s.f) },
      stop(t = T) { if (s.f) s.f.fine = Math.min(s.f.fine, Math.max(t, T)) } }
    return s
  }
  async decodeAudioData(b) { return b }
}
globalThis.window = { AudioContext: Ctx }

// (inizio, durata) -> secondi di calcolo; oppure {dopo, status} (errore HTTP), {dopo, rete: true}
// (fetch rifiuta), Infinity (non risponde mai: il fetch finto ignora l'abort, come uno lento)
let server = () => 0.1
let richieste = []
globalThis.fetch = (url) => {
  const q = new URL(url, 'http://x').searchParams
  const start = Number(q.get('start'))
  const dur = Number(q.get('dur'))
  richieste.push({ start, dur, t: T })
  const r = server(start, dur)
  if (typeof r === 'object') {
    return new Promise((res, rej) => addTimer(() => r.rete
      ? rej(new TypeError('Failed to fetch'))
      : res({ ok: false, status: r.status, json: async () => ({ detail: `errore ${r.status}` }) }), r.dopo * 1000, false))
  }
  return new Promise(res => addTimer(() => res({
    ok: true, arrayBuffer: async () => ({ duration: dur, song: start }),
  }), r * 1000, false))
}

const flush = async () => { for (let i = 0; i < 6; i++) await new Promise(r => setImmediate(r)) }

async function avanza(fino) {
  while (T < fino - 1e-9) {
    T = Math.min(fino, T + 0.01)
    for (;;) {
      const t = timers.filter(x => x.at <= T + 1e-9).sort((a, b) => a.at - b.at)[0]
      if (!t) break
      if (t.every) t.at += t.every; else timers = timers.filter(x => x !== t)
      t.fn()
      await flush()
    }
    await flush()
  }
}

// parte di [da, a] del contesto coperta da pezzi in coda
function copertura(da, a) {
  const iv = fonti.map(f => [Math.max(da, f.at), Math.min(a, f.fine)]).filter(([x, y]) => y > x).sort((p, q) => p[0] - q[0])
  let tot = 0, fine = da
  for (const [x, y] of iv) { if (y > fine) { tot += y - Math.max(x, fine); fine = y } }
  return tot / (a - da)
}

const percorso = process.argv[2] ? pathToFileURL(process.argv[2]).href : './src/player.js'
const { Player } = await import(percorso)

async function scenario(nome, latenza, durata = 90, { controlla = true, modifica = 0 } = {}) {
  T = 0; timers = []; fonti = []; richieste = []
  server = latenza
  const p = new Player()
  p.setSongEnd(600)
  const partito = p.play('r1', 0)   // il primo pezzo arriva solo se il tempo scorre
  if (modifica) { await avanza(modifica); await p.changed('r2') }
  await avanza(durata)
  await partito
  const t0 = p.startedAt
  // ogni pezzo deve suonare il punto della canzone su cui sta il cursore in quell'istante
  const deriva = Math.max(...fonti.map(f => Math.abs(f.song - (p.offset + (f.at - t0)))))
  const tutto = copertura(t0, T), coda = copertura(T - 30, T)
  console.log(`${nome.padEnd(34)} suona ${(100 * tutto).toFixed(1)}%  ultimi 30 s ${(100 * coda).toFixed(1)}%  ` +
    `pezzi ${richieste.length}  passi ${p.passi}  salti ${p.salti ?? '-'}  deriva ${(deriva * 1000).toFixed(1)} ms`)
  if (controlla) assert.ok(deriva < 0.005, `${nome}: pezzi fuori tempo di ${deriva}s`)
  p.stop()
  return { tutto, coda, p }
}

const solo = process.argv.includes('--report')
const k = s => (start, dur) => s * (dur + Math.min(3, start))   // calcolo proporzionale, con pre-roll di 3 s

// server veloce (tracce pronte): suona tutto, mai salti
let r = await scenario('veloce (0.1 s per s)', k(0.1))
if (!solo) { assert.ok(r.tutto > 0.995, 'server veloce: deve suonare tutto'); assert.equal(r.p.salti, 0) }

// server lento quanto il pre-render in parallelo su un PC carico: prima restava indietro per sempre
r = await scenario('lento (0.6 s per s)', k(0.6), 120)
if (!solo) {
  assert.ok(r.coda > 0.99, 'server lento: dopo l\'avvio i pezzi lunghi tornano in tempo reale')
  assert.ok(r.p.passi > 1, 'server lento: i pezzi si allungano')
}

// lentissimo: piu' lento del tempo reale anche coi pezzi lunghi. Suona a tratti ma il cursore e
// l'audio restano insieme, e non si ammutolisce
r = await scenario('lentissimo (1.1 s per s)', k(1.1), 120)
if (!solo) assert.ok(r.coda > 0.3, 'server lentissimo: deve continuare a suonare qualcosa')

// un blocco di 6 s (il server fa altro) a meta': dopo si torna a suonare tutto
let blocco = true
r = await scenario('blocco di 6 s a t=20', (start, dur) => {
  if (blocco && T > 20) { blocco = false; return 6 }
  return k(0.1)(start, dur)
}, 90)
if (!solo) assert.ok(r.coda > 0.99, 'dopo un blocco del server la riproduzione riprende piena')

// una modifica mentre suona: si richiede da poco piu' in la' del cursore, e niente buchi
r = await scenario('modifica a t=30', k(0.1), 90, { modifica: 30 })
if (!solo) {
  const dopo = richieste.find(q => q.t >= 30)
  assert.ok(dopo && dopo.start > 30 && dopo.start < 31, `dopo la modifica si chiede da ${dopo?.start}`)
  assert.ok(dopo.dur <= 3, "il primo pezzo dopo una modifica e' corto")
  assert.ok(r.tutto > 0.99, 'una modifica non apre buchi')
}

// la voce vera di una frase arriva dal motore di canto (prima suonava la guida): si rifanno i
// pezzi solo se la frase cade nell'audio gia' in coda, non se e' passata o ancora lontana
{
  T = 0; timers = []; fonti = []; richieste = []
  server = k(0.1)
  const p = new Player()
  p.setSongEnd(600)
  const partito = p.play('r1', 0)
  await avanza(10)
  await partito
  if (!solo) {
    assert.equal(p.voiceReady(2, 3), false, "frase gia' suonata: niente")
    assert.equal(p.voiceReady(60, 61), false, "frase lontana: la si prendera' quando tocca")
    assert.equal(p.voiceReady(12, 13), true, 'frase nei pezzi in coda: si rifanno')
  }
  await avanza(30)
  if (!solo) {
    const dopo = richieste.find(q => q.t >= 10)
    assert.ok(dopo && dopo.start > 10 && dopo.start < 11, `dopo la voce si chiede da ${dopo?.start}`)
    assert.ok(copertura(p.startedAt, T) > 0.99, 'la voce nuova non apre buchi')
  }
  p.stop()
  console.log('voce pronta: pezzi rifatti solo quando serve')
}

// prima: una richiesta che non tornava piu' (server fermo dietro un'analisi) teneva il player
// in attesa per sempre, cursore avanti e niente audio. Ora scade, si salta avanti e si riprende.
async function conErrori(nome, risposta, durata = 90) {
  T = 0; timers = []; fonti = []; richieste = []
  server = risposta
  const p = new Player()
  const errori = []
  p.onError = e => errori.push(e.message)
  p.setSongEnd(600)
  const partito = p.play('r1', 0)
  await avanza(durata)
  await partito
  const r = { p, errori, playing: p.playing, coda: copertura(T - 30, T) }
  console.log(`${nome.padEnd(34)} ultimi 30 s ${(100 * r.coda).toFixed(1)}%  errori ${errori.length}  suona ${r.playing}`)
  p.stop()
  return r
}

let appeso = true
r = await conErrori('una richiesta appesa a t=20', (start, dur) => {
  if (appeso && T > 20) { appeso = false; return Infinity }
  return k(0.1)(start, dur)
})
if (!solo) {
  assert.ok(r.playing, 'una richiesta appesa non ferma il play')
  assert.deepEqual(r.errori, [], 'un timeout isolato non e\' un errore da mostrare')
  assert.ok(r.coda > 0.99, 'dopo il timeout la riproduzione riprende piena')
}

let cadute = 0
r = await conErrori('rete giu\' per due richieste', (start, dur) => {
  if (T > 20 && cadute < 2) { cadute++; return { dopo: 0.05, rete: true } }
  return k(0.1)(start, dur)
})
if (!solo) {
  assert.ok(r.playing && r.errori.length === 0, 'due errori di rete di fila: si riprova')
  assert.ok(r.coda > 0.99, 'dopo gli errori di rete si torna a suonare')
}

r = await conErrori('server sempre giu\' (503)', (start, dur) => T > 20 ? { dopo: 0.05, status: 503 } : k(0.1)(start, dur), 40)
if (!solo) assert.ok(!r.playing && r.errori.length === 1, 'errori passeggeri ripetuti: si ferma e lo dice, una volta')

r = await conErrori('file mancante (400)', (start, dur) => T > 20 ? { dopo: 0.05, status: 400 } : k(0.1)(start, dur), 40)
if (!solo) assert.ok(!r.playing && r.errori[0] === 'errore 400', 'un errore della canzone ferma subito il play')

// l'errore di una richiesta fatta prima di una modifica non ferma il play: quella dopo va
{
  T = 0; timers = []; fonti = []; richieste = []
  let vecchie = true
  server = (start, dur) => vecchie && T >= 29 ? { dopo: 2, status: 400 } : k(0.1)(start, dur)
  const p = new Player()
  const errori = []
  p.onError = e => errori.push(e.message)
  p.setSongEnd(600)
  const partito = p.play('r1', 0)
  await avanza(29)
  await partito
  // si aspetta che parta una richiesta che fallira' tra 2 s
  while (!(p.inflight && richieste.at(-1).t >= 29) && T < 35) await avanza(T + 0.01)
  vecchie = false
  if (!solo) assert.ok(p.inflight, "una richiesta e' in volo")
  await p.changed('r2')                  // la modifica la rende superata
  await avanza(60)
  if (!solo) {
    assert.deepEqual(errori, [], "l'errore di una richiesta superata non si mostra")
    assert.ok(p.playing, "l'errore di una richiesta superata non ferma il play")
    assert.ok(copertura(T - 20, T) > 0.99, 'dopo la modifica suona tutto')
  }
  p.stop()
  console.log('errore di una richiesta superata: ignorato')
}

// l'uscita audio non parte (cuffie Bluetooth spente): l'orologio del contesto resta fermo. Il play si
// ferma e lo dice, invece di restare muto; al play dopo un contesto nuovo
{
  T = 0; timers = []; fonti = []; richieste = []
  server = k(0.1)
  class Fermo extends Ctx { get currentTime() { return 0 } }
  window.AudioContext = Fermo
  const p = new Player()
  const errori = []
  p.onError = e => errori.push(e.message)
  p.setSongEnd(600)
  const partito = p.play('r1', 0)
  await avanza(0.2)
  const rotto = p.ctx
  await avanza(3)
  await partito
  window.AudioContext = Ctx
  if (!solo) {
    assert.ok(!p.playing, "con l'uscita ferma il play si ferma")
    assert.equal(errori.length, 1)
    assert.match(errori[0], /audio output/)
    assert.ok(rotto && p.ctx !== rotto, 'il contesto rotto si butta: il prossimo play ne apre uno nuovo')
  }
  console.log('uscita audio ferma: il play lo dice')
}

console.log('player ok')
