// Funzioni pure della UI, senza browser: node test-util.mjs
import assert from 'node:assert/strict'
import { guadagnoPerPicco, GUADAGNO_MAX_DB, GUADAGNO_MIN_DB } from './src/recorder.js'
import { barToBeat, beatToBar, clipAt, daVista, fmtPos, fmtTime, isBlack, noteAt, notesFromList, notesToList, paroleClip, parolaAl, parsePitch, pitchName, rangeFor, righeGuida, righeKaraoke, rigaAl, scalePcs, snap } from './src/util.js'

assert.equal(pitchName(60), 'C4')
assert.equal(pitchName(61), 'C#4')
assert.equal(parsePitch('A4'), 69)
assert.equal(parsePitch('Bb3'), 58)
assert.equal(parsePitch(64), 64)
assert.ok(isBlack(61) && !isBlack(60))

assert.equal(barToBeat(1, 4), 0)
assert.equal(barToBeat(3, 4), 8)
assert.equal(beatToBar(6, 3), 3)
assert.equal(snap(1.13, 0.25), 1.25)
assert.equal(snap(1.13, 0), 1.13)
assert.equal(snap(0.4, 1 / 3), 0.3333)

assert.equal(fmtPos(0, 4), '1.1')
assert.equal(fmtPos(5, 4), '2.2')
assert.equal(fmtTime(75.25), '1:15.3')

const n = notesFromList([['C4', 0, 1, 100], ['E4', 1, 0.5, 90]])
assert.deepEqual(n[1], { pitch: 64, start: 1, length: 0.5, velocity: 90 })
assert.deepEqual(notesToList(n), [[60, 0, 1, 100], [64, 1, 0.5, 90]])
// la dinamica dentro la nota sopravvive al piano roll
const gonfia = [[60, 0, 4, 90, '', '', [-10, 0, -8]], [62, 4, 1, 90, '', 'staccato', [-3]]]
assert.deepEqual(notesToList(notesFromList(gonfia)), gonfia)
assert.equal(noteAt(n, 1.2, 64), 1)
assert.equal(noteAt(n, 3, 64), -1)

assert.equal(clipAt([{ bar: 1, bars: 4 }, { bar: 5, bars: 2 }], 5.5, 4).bar, 5)
assert.deepEqual(rangeFor('cutoff', 4000), [20, 18000])
assert.deepEqual(scalePcs('A', 'minor'), [9, 11, 0, 2, 4, 5, 7])

const v = daVista([{ role: 'user', text: 'hi' }, { role: 'assistant', text: 'ok', tools: [{ name: 'add_drums', state: 'ok', input: {} }] }])
assert.deepEqual(v.map(m => m.role), ['user', 'tool', 'assistant'])

console.log('util ok')

// comandi "/" della chat
{
  const { leggiComando, filtraComandi, aiutoComandi } = await import('./src/util.js')
  assert.deepEqual(leggiComando('/model opus'), { nome: 'model', args: 'opus' })
  assert.deepEqual(leggiComando(' /mix:loud '), { nome: 'mix:loud', args: '' })
  assert.equal(leggiComando('make it /louder'), null)
  const lista = [{ name: 'clear', source: 'medit', description: 'New conversation' },
    { name: 'compact', source: 'Claude Code', description: 'Summarize' },
    { name: 'caveman:compress', source: 'Claude Code', description: '' },
    { name: 'prompts:riff', source: 'Codex', description: 'Write a riff', hint: '[key]' }]
  assert.equal(filtraComandi(lista, '/').length, 4)
  assert.deepEqual(filtraComandi(lista, '/co').map(c => c.name), ['compact', 'caveman:compress'])
  assert.deepEqual(filtraComandi(lista, '/riff').map(c => c.name), ['prompts:riff'])
  assert.equal(filtraComandi(lista, '/clear now'), null)   // con gli argomenti il menu si chiude
  assert.equal(filtraComandi(lista, 'hello'), null)
  assert.ok(aiutoComandi(lista).includes('Codex\n/prompts:riff [key] — Write a riff'))
}

// gobbo karaoke: una riga a battuta su 4 righe in 4 battute, "[Verse]" saltato, "11 | ..." fissata alla battuta 11
{
  const sez = [{ name: 'verse', bar: 5, bars: 4, lyrics: ['[Verse]', 'passo la notte', 'le luci basse', '', 'ogni parola', 'conto i giorni'].join('\n') },
    { name: 'hook', bar: 9, bars: 4, lyrics: ['uno', '11 | due | A3:1 B3:1'].join('\n') }]
  const r = righeKaraoke(sez)
  assert.deepEqual(r.map(x => [x.bar0, x.bar1, x.text]), [[5, 6, 'passo la notte'], [6, 7, 'le luci basse'], [7, 8, 'ogni parola'],
    [8, 9, 'conto i giorni'], [9, 11, 'uno'], [11, 13, 'due']])
  assert.deepEqual(rigaAl(r, 6.5), { i: 1, progress: 0.5 })
  assert.equal(rigaAl(r, 3).i, -1)
  assert.equal(rigaAl(r, 3).next, 0)          // prima del testo: si mostra la prima riga che arriva
  assert.equal(rigaAl(r, 14).next, -1)
}
console.log('karaoke ok')

// testo a tempo: le sillabe delle note tornano parole (nome della clip), con i loro tempi
{
  const nl = (...s) => s.map(([l, a, d]) => ['D3', a, d, 96, l])
  const clip = { bar: 3, bars: 1, name: 'Sot-to_il cielo, città', note_list: nl(['sot', 0, .25], ['to_il', .25, .25], ['cie', 1, .25],
    ['lo', 1.25, .5], ['cit', 2, .25], ['tà', 2.25, .5], ['-', 2.75, .5]) }
  assert.deepEqual(paroleClip(clip).map(w => [w.text, w.start, w.end]),
    [['Sotto il', 0, .5], ['cielo,', 1, 1.75], ['città', 2, 3.25]])
  // sillabe cambiate a mano: si mostrano le sillabe
  assert.deepEqual(paroleClip({ ...clip, name: 'altro testo' }).map(w => w.text), ['sot', 'to', 'il', 'cie', 'lo', 'cit', 'tà'])
  const project = { time_sig: [4, 4], sections: [{ name: 'verse', bar: 1, bars: 8 }],
    tracks: [{ kind: 'midi', role: 'lyrics', clips: [clip, { bar: 5, bars: 1, name: 'ciao', note_list: nl(['cia', 0, 1], ['o', 1, 1]) }] },
      { kind: 'midi', role: 'vocal', clips: [{ bar: 1, bars: 1, name: 'no', note_list: nl(['no', 0, 1]) }] }]}
  const r = righeGuida(project)
  assert.deepEqual(r.map(x => [x.bar0, x.text, x.section]), [[3, 'Sotto il cielo, città', 'verse'], [5, 'ciao', 'verse']])
  assert.equal(r[0].bar1, 4.8125)            // resta una battuta dopo l'ultima parola (la prossima e' piu' in la')
  assert.equal(rigaAl(r, 3.3).i, 0)
  assert.deepEqual(parolaAl(r[0].words, 3.3), { w: 1, progress: (3.3 - 3.25) / (3.4375 - 3.25) })
  assert.equal(parolaAl(r[0].words, 2.9).w, -1)
}

// livello d'ingresso: i picchi finiscono a -8 dBFS, con limiti e casi estremi
{
  const db = g => 20 * Math.log10(g)
  const g = guadagnoPerPicco(0.1)                       // -20 dBFS -> +12 dB
  assert.ok(Math.abs(db(g.gain) - 12) < 0.05 && !g.clipped)
  assert.ok(Math.abs(db(guadagnoPerPicco(0.8).gain) + 6.06) < 0.05)   // troppo forte: abbassa
  assert.ok(Math.abs(db(guadagnoPerPicco(0.003).gain) - GUADAGNO_MAX_DB) < 0.05)  // -50 dBFS: tetto
  assert.equal(guadagnoPerPicco(0.0001).gain, null)    // silenzio: non decide
  assert.equal(guadagnoPerPicco(0).gain, null)
  assert.ok(guadagnoPerPicco(1).clipped)                // satura gia' all'ingresso
  assert.ok(db(guadagnoPerPicco(1).gain) >= GUADAGNO_MIN_DB)
}
console.log('testo a tempo ok')
