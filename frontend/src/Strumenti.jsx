// Strumenti veri: scegliere quelli installati, scaricare gli altri (peso e licenza in vista).

import { useEffect, useState } from 'react'
import { api } from './api.js'
import Icon from './Icons.jsx'

export default function RealInstruments({ track, run, onSounds, onClose }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const leggi = () => api('/api/instruments').then(r => { setD(r); onSounds(r.sounds); return r }).catch(e => setErr(e.message))
  useEffect(() => { leggi() }, [])
  const corso = d?.job.running
  useEffect(() => {
    if (!corso) return
    const t = setInterval(leggi, 1500)
    return () => clearInterval(t)
  }, [corso])
  const scarica = id => api(`/api/instruments/${id}`, { method: 'POST', body: {} }).then(leggi).catch(e => setErr(e.message))
  const gruppi = {}
  for (const s of d?.instruments || []) (gruppi[s.category] ||= []).push(s)
  return (
    <div className="real-instruments" style={{ maxHeight: 260, overflow: 'auto', padding: '6px 0' }}>
      <div className="row">
        <span className="hint">Recordings of real instruments, free to use in your music. Downloaded once, for every song.</span>
        <span className="grow" />
        <button onClick={onClose}>Close</button>
      </div>
      {(err || d?.job.error) && <p className="hint" role="alert">{err || d.job.error}</p>}
      {!d && !err && <p className="hint">Loading…</p>}
      {Object.entries(gruppi).map(([c, l]) => <div key={c}>
        <h4>{c}</h4>
        {l.map(s => <div key={s.id} className="row" title={`${s.credit} · ${s.license}`}>
          <Icon name={c === 'drums' ? 'drum' : 'piano'} size={13} />
          <b>{s.sound}</b><span className="hint">{s.desc}{s.articulations.length > 1 ? ` · ${s.articulations.join(', ')}` : ''}</span>
          <span className="grow" />
          {s.installed
            ? <button className={track.instrument === s.sound ? 'on' : ''} onClick={() => run('set_instrument', { track: track.id, sound: s.sound })}>Use</button>
            : corso === s.id ? <span className="hint">{d.job.log || 'starting…'}</span>
              : <button disabled={!!corso} onClick={() => scarica(s.id)}>Download {s.mb} MB</button>}
        </div>)}
      </div>)}
    </div>
  )
}
