// Funzioni pure della UI, senza browser: node test-util.mjs
import assert from 'node:assert/strict'
import { barToBeat, beatToBar, clipAt, daVista, fmtPos, fmtTime, isBlack, noteAt, notesFromList, notesToList, parsePitch, pitchName, rangeFor, righeKaraoke, rigaAl, scalePcs, snap } from './src/util.js'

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
