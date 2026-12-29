// Strumenti veri: scegliere quelli installati, scaricare gli altri (peso e licenza in vista).

import { useEffect, useState } from 'react'
import { api } from './api.js'
import { Modal } from './Dialogs.jsx'
import Icon from './Icons.jsx'

const peso = mb => (mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${Math.round(mb)} MB`)

export default function RealInstruments({ track, run, onSounds, onClose }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const [tutti, setTutti] = useState(false)      // "Download all" chiede conferma: sono gigabyte
  const leggi = () => api('/api/instruments').then(r => { setD(r); onSounds?.(r.sounds) }).catch(e => setErr(e.message))
  useEffect(() => { leggi() }, [])
  const corso = d?.job.running
  useEffect(() => {
    // anche da fermo: l'assistente puo' cominciare a scaricare mentre la finestra e' aperta
    const t = setInterval(leggi, corso ? 1500 : 5000)
    return () => clearInterval(t)
  }, [corso])
  const scarica = ids => { setErr(''); setTutti(false); api('/api/instruments', { body: { ids } }).then(leggi).catch(e => setErr(e.message)) }
  const midi = track?.kind === 'midi' ? track : null
  const usa = s => { run(midi ? 'set_instrument' : 'add_track', midi ? { track: midi.id, sound: s.sound } : { sound: s.sound, name: s.sound }); onClose() }
  const gruppi = {}
  for (const s of d?.instruments || []) (gruppi[s.category] ||= []).push(s)
  const mancano = (d?.instruments || []).filter(s => !s.installed)
  const mb = mancano.reduce((a, s) => a + s.mb, 0)
  return (
    <Modal title="Real instruments" onClose={onClose}>
      <p className="hint">Recordings of real instruments, free to use in your music. Each one is downloaded once and works in every song.</p>
      {(err || d?.job.error) && <p style={{ color: 'var(--bad)' }} role="alert">{err || d.job.error}</p>}
      {!d && !err && <p className="hint">Loading…</p>}
      <div style={{ maxHeight: '55vh', overflow: 'auto' }}>
        {Object.entries(gruppi).map(([c, l]) => <section key={c}>
          <h4 style={{ textTransform: 'capitalize', margin: '12px 0 4px' }}>{c}</h4>
          {l.map(s => <div key={s.id} className="row" style={{ padding: '5px 8px 5px 0', alignItems: 'center' }} title={`${s.credit} · ${s.license}`}>
            <Icon name={c === 'drums' ? 'drum' : 'piano'} size={14} />
            <div className="grow" style={{ minWidth: 0 }}><b>{s.sound.replace(/^real /, '').replace(/^./, x => x.toUpperCase())}</b>
              <div className="hint">{s.desc}{s.articulations.length > 1 ? ` · ${s.articulations.join(', ')}` : ''}</div></div>
            {s.installed
              ? <button onClick={() => usa(s)}>{midi ? `Use on ${midi.name}` : 'Add track'}</button>
              : corso === s.id ? <span className="hint">{(d.job.log || 'starting…').replace(/^.*?: /, '')}</span>
                : d.job.queue.includes(s.id) ? <span className="hint">waiting</span>
                  : <button className="primary" disabled={!!corso} onClick={() => scarica([s.id])}><Icon name="download" size={13} /> Download {peso(s.mb)}</button>}
          </div>)}
        </section>)}
      </div>
      <div className="modal-foot">
        {mancano.length > 0 && !corso && (tutti
          ? <><span className="hint">{mancano.length} instruments, {peso(mb)} on your disk</span>
            <button onClick={() => setTutti(false)}>Cancel</button>
            <button className="primary" onClick={() => scarica(mancano.map(s => s.id))}>Yes, download all</button></>
          : <button onClick={() => setTutti(true)}>Download all ({peso(mb)})</button>)}
        <button onClick={onClose}>Close</button>
      </div>
    </Modal>
  )
}
