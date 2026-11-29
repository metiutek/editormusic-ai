// Progetti: la schermata iniziale con le canzoni recenti e le raccolte (progetti.py,
// raccolte.py). Una raccolta e' una cartella di canzoni che vanno insieme (un album, un
// artista, un cliente) con una descrizione e una memoria che l'assistente legge in ognuna.
// Da qui e dal nome in testata: rinominare, duplicare, spostare, eliminare (nel cestino).
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { Browse, Modal } from './Dialogs.jsx'
import Icon from './Icons.jsx'

const quando = t => {
  if (!t) return ''
  const d = new Date(t * 1000)
  return d.toDateString() === new Date().toDateString()
    ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString([], { day: 'numeric', month: 'short', year: 'numeric' })
}
const tono = s => [s.bpm && `${Math.round(s.bpm)} BPM`, s.key && `${s.key} ${s.mode || ''}`.trim()].filter(Boolean).join(' · ')
const sep = p => (p && p.includes('\\') ? '\\' : '/')
const nomeCartella = n => (n || 'collection').trim().replace(/[<>:"/\\|?*]+/g, '-')
// idee per il nome: dicono a colpo d'occhio a cosa serve una raccolta
const ESEMPI = ['My album', 'EP', 'Beats', 'Client: Acme', 'Covers', 'Game soundtrack']

/** Il menu "…" di una canzone: nella schermata dei progetti, in una raccolta, in testata. */
export function SongMenu({ song, collections, onOpen, onForget, onDone, setErr, title }) {
  const [open, setOpen] = useState(false)
  const [win, setWin] = useState(null)      // 'rename' | 'move' | 'delete'
  const box = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const fuori = e => { if (!box.current?.contains(e.target)) setOpen(false) }
    window.addEventListener('pointerdown', fuori)
    return () => window.removeEventListener('pointerdown', fuori)
  }, [open])
  const fai = (url, body) => api(url, { body: { path: song.path, ...body } }).then(onDone).catch(e => setErr(e.message))
  const voce = (icon, text, fn, cls = '') => (
    <button className={cls} onClick={() => { setOpen(false); fn() }}><Icon name={icon} size={14} />{text}</button>
  )
  return (
    <span className="song-menu" ref={box} onClick={e => e.stopPropagation()} onDoubleClick={e => e.stopPropagation()}
      onKeyDown={e => e.stopPropagation()}>
      <button className="icon-btn" title={title || 'Rename, duplicate, move, delete'} aria-haspopup="menu"
        aria-expanded={open} onClick={() => setOpen(o => !o)}>⋯</button>
      {open && <div className="ctx-menu song-menu-list" role="menu">
        {onOpen && voce('external', 'Open', onOpen)}
        {voce('stamp', 'Rename…', () => setWin('rename'))}
        {voce('copy', 'Duplicate', () => fai('/api/progetti/duplica'))}
        {voce('folder', 'Move to…', () => setWin('move'))}
        {onForget && voce('eye', 'Remove from recent', onForget)}
        <span className="menu-sep" />
        {voce('trash', 'Delete…', () => setWin('delete'), 'danger')}
      </div>}
      {win === 'rename' && <Rename name={song.name} onClose={() => setWin(null)}
        onOk={name => fai('/api/progetti/rinomina', { name })} />}
      {win === 'move' && <Move song={song} collections={collections} onClose={() => setWin(null)}
        onOk={dove => fai('/api/progetti/sposta', dove)} />}
      {win === 'delete' && <Modal title="Delete the song" onClose={() => setWin(null)}>
        <p>Move «{song.name}» to the trash, with its chat, versions and recordings? You can restore it for 30 days.</p>
        <div className="modal-foot">
          <button onClick={() => setWin(null)}>Cancel</button>
          <button className="danger-btn" onClick={() => { setWin(null); fai('/api/progetti/elimina') }}>Move to trash</button>
        </div>
      </Modal>}
    </span>
  )
}

function Rename({ name, onOk, onClose }) {
  const [v, setV] = useState(name || '')
  const ok = v.trim() && v.trim() !== name
  const vai = () => { if (ok) { onOk(v.trim()); onClose() } }
  return (
    <Modal title="Rename the song" onClose={onClose}>
      <input className="wide-input" autoFocus value={v} onChange={e => setV(e.target.value)}
        onKeyDown={e => e.key === 'Enter' && vai()} onFocus={e => e.target.select()} />
      <p className="hint">The file and its folder follow the name when they can.</p>
      <div className="modal-foot"><button onClick={onClose}>Cancel</button>
        <button className="primary" disabled={!ok} onClick={vai}>Rename</button></div>
    </Modal>
  )
}

/** Dove portare la canzone: in una raccolta (nella sua cartella) o in una cartella qualunque. */
function Move({ song, collections, onOk, onClose }) {
  const [sfoglia, setSfoglia] = useState(false)
  const vai = dove => { onOk(dove); onClose() }
  return (
    <Modal title={`Move «${song.name}»`} onClose={onClose}>
      <p className="hint">Into a collection: the song gets its own folder there, and the collection's description and memory.</p>
      <div className="pj-list">
        {(collections || []).map(c => {
          const dentro = song.path.startsWith(c.path + sep(c.path))
          return <button key={c.path} className="pj-row" disabled={dentro} title={c.path} onClick={() => vai({ collection: c.path })}>
            <Icon name="folder" size={14} /><b>{c.name}</b>{dentro && <span className="hint">already here</span>}
          </button>
        })}
        {!collections?.length && <p className="hint pad">No collections yet.</p>}
      </div>
      <div className="modal-foot">
        <button onClick={() => setSfoglia(true)}><Icon name="folder" size={14} /> To a folder…</button>
        <span className="grow" />
        <button onClick={onClose}>Cancel</button>
      </div>
      {sfoglia && <Browse mode="folder" onClose={() => setSfoglia(false)} onPick={([p]) => vai({ folder: p })} />}
    </Modal>
  )
}

function NewCollection({ home, onClose, onDone, setErr }) {
  const [nome, setNome] = useState('')
  const proposta = n => (home ? `${home}${sep(home)}${nomeCartella(n || 'collection')}` : '')
  const [cartella, setCartella] = useState(() => proposta(''))
  const [manuale, setManuale] = useState(false)
  const [desc, setDesc] = useState('')
  const [sfoglia, setSfoglia] = useState(false)
  const rinomina = n => { setNome(n); if (!manuale) setCartella(proposta(n)) }
  const crea = () => {
    if (!nome.trim()) return
    api('/api/raccolte', { body: { name: nome.trim(), folder: cartella.trim() || null, description: desc } })
      .then(r => { onDone(r); onClose() }).catch(e => setErr(e.message))
  }
  return (
    <Modal title="New collection" onClose={onClose}>
      <label className="field wide"><span>Name</span>
        <input autoFocus value={nome} placeholder="e.g. My album" onChange={e => rinomina(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && crea()} /></label>
      <div className="row wrap">{ESEMPI.map(e => <button key={e} className="chip" onClick={() => rinomina(e)}>{e}</button>)}</div>
      <label className="field wide"><span>Folder</span>
        <div className="row"><input className="grow" value={cartella} onChange={e => { setManuale(true); setCartella(e.target.value) }} />
          <button className="icon-btn" title="Choose a folder" onClick={() => setSfoglia(true)}><Icon name="folder" size={14} /></button></div></label>
      <label className="field wide"><span>About (the assistant reads it in every song)</span>
        <textarea rows={3} value={desc} placeholder="Genre, mood, tempo, vocals, references: what these songs have in common"
          onChange={e => setDesc(e.target.value)} /></label>
      <p className="hint">Each song gets its own folder inside. An existing folder with songs becomes a collection with all of them.</p>
      <div className="modal-foot"><button onClick={onClose}>Cancel</button>
        <button className="primary" disabled={!nome.trim()} onClick={crea}>Create</button></div>
      {sfoglia && <Browse mode="folder" home={cartella} onClose={() => setSfoglia(false)} onPick={([p]) => { setManuale(true); setCartella(p) }} />}
    </Modal>
  )
}

/** Le canzoni eliminate: si ripristinano dov'erano, o si cancellano per sempre. */
function Trash({ onClose, onDone, setErr }) {
  const [voci, setVoci] = useState(null)
  const [svuota, setSvuota] = useState(false)
  const ricarica = useCallback(() => api('/api/progetti/cestino').then(setVoci).catch(e => setErr(e.message)), [setErr])
  useEffect(() => { ricarica() }, [ricarica])
  const fai = (url, id) => api(url, { body: { id } }).then(r => { onDone(r); ricarica() }).catch(e => setErr(e.message))
  return (
    <Modal title="Trash" onClose={onClose}>
      <p className="hint">Deleted songs stay here for 30 days, with their chat, versions and recordings.</p>
      <div className="pj-list">
        {voci?.map(v => <div key={v.id} className="pj-row static">
          <Icon name="music" size={14} /><b title={v.path}>{v.name}</b>
          <span className="hint grow">{[v.collection, quando(v.when)].filter(Boolean).join(' · ')}</span>
          <button title={`Back to ${v.path}`} onClick={() => fai('/api/progetti/cestino/ripristina', v.id)}><Icon name="undo" size={13} /> Restore</button>
          <button className="icon-btn danger" title="Delete forever" onClick={() => fai('/api/progetti/cestino/svuota', v.id)}>✕</button>
        </div>)}
        {voci && !voci.length && <p className="hint pad">The trash is empty.</p>}
      </div>
      <div className="modal-foot">
        <button className="danger-btn" disabled={!voci?.length} onClick={() => setSvuota(true)}><Icon name="trash" size={14} /> Empty the trash</button>
        <span className="grow" /><button onClick={onClose}>Close</button>
      </div>
      {svuota && <Modal title="Empty the trash" onClose={() => setSvuota(false)}>
        <p>Delete {voci.length} song{voci.length === 1 ? '' : 's'} forever? This cannot be undone.</p>
        <div className="modal-foot"><button onClick={() => setSvuota(false)}>Cancel</button>
          <button className="danger-btn" onClick={() => { setSvuota(false); fai('/api/progetti/cestino/svuota', null) }}>Delete forever</button></div>
      </Modal>}
    </Modal>
  )
}

function SongRow({ s, aperta, collections, onOpen, onDone, setErr, forget, showCollection = true }) {
  return (
    <div className={'pj-row song' + (aperta ? ' open' : '')} role="button" tabIndex={0} title={s.path}
      onClick={() => onOpen(s.path)} onKeyDown={e => e.key === 'Enter' && onOpen(s.path)}>
      <Icon name="music" size={15} />
      <span className="pj-name">{s.name}{aperta && <span className="tag">open</span>}</span>
      <span className="hint pj-meta">{tono(s)}{s.tracks !== undefined && ` · ${s.tracks} track${s.tracks === 1 ? '' : 's'}`}</span>
      {showCollection && s.collection && <span className="tag" title={s.collection.path}>{s.collection.name}</span>}
      <span className="hint pj-when">{quando(s.modified)}</span>
      <SongMenu song={s} collections={collections} onOpen={() => onOpen(s.path)} onDone={onDone} setErr={setErr}
        onForget={forget ? () => api('/api/progetti/dimentica', { body: { path: s.path } }).then(onDone).catch(e => setErr(e.message)) : null} />
    </div>
  )
}

/** Una raccolta: canzoni, descrizione e memoria comuni. */
function CollectionView({ path, lists, onBack, onOpen, onNewSong, onDone, setErr }) {
  const [c, setC] = useState(null)
  const [desc, setDesc] = useState('')
  const [mem, setMem] = useState('')
  const [nome, setNome] = useState('')
  const ricarica = useCallback(() => api(`/api/raccolta?path=${encodeURIComponent(path)}`).then(r => {
    setC(r); setDesc(r.description || ''); setMem(r.memory || ''); setNome(r.name)
  }).catch(e => setErr(e.message)), [path, setErr])
  useEffect(() => { ricarica() }, [ricarica, lists])
  const salva = body => api('/api/raccolta/modifica', { body: { path, ...body } }).then(r => { onDone(r); ricarica() }).catch(e => setErr(e.message))
  if (!c) return <div className="pj-body"><p className="hint">Loading…</p></div>
  return (
    <div className="pj-body pj-coll">
      <div className="pj-col">
        <div className="pj-head">
          <button className="icon-btn" title="All projects" onClick={onBack}>←</button>
          <input className="pj-title" value={nome} onChange={e => setNome(e.target.value)}
            onBlur={() => nome.trim() && nome !== c.name && salva({ name: nome })} onKeyDown={e => e.key === 'Enter' && e.target.blur()} />
          <span className="grow" />
          <button className="primary" onClick={() => onNewSong(path)}><Icon name="plus" size={14} /> New song here</button>
        </div>
        <p className="hint ellipsis" title={c.path}>{c.path}</p>
        <div className="pj-list big">
          {c.songs.map(s => <SongRow key={s.path} s={s} aperta={s.path === lists?.open} collections={lists?.collections}
            onOpen={onOpen} onDone={onDone} setErr={setErr} showCollection={false} />)}
          {!c.songs.length && <p className="hint pad">No songs yet: <b>New song here</b> makes one in its own folder.</p>}
        </div>
      </div>
      <div className="pj-side">
        <h4>About</h4>
        <textarea rows={4} value={desc} placeholder="Genre, mood, tempo, vocals, references: what these songs have in common"
          onChange={e => setDesc(e.target.value)} onBlur={() => desc !== (c.description || '') && salva({ description: desc })} />
        <p className="hint">The assistant and MCP agents read this in every song of the collection.</p>
        <h4>Memory</h4>
        <textarea rows={10} className="mono" value={mem} onChange={e => setMem(e.target.value)} />
        <div className="row"><span className="hint grow">Notes the assistant keeps for this collection (remember, scope=collection).</span>
          <button disabled={mem === (c.memory || '')} onClick={() => salva({ memory: mem })}>Save memory</button></div>
        <button className="link" onClick={() => api('/api/raccolta/dimentica', { body: { path } }).then(r => { onDone(r); onBack() }).catch(e => setErr(e.message))}>
          Remove from the list (the folder stays)</button>
      </div>
    </div>
  )
}

/**
 * La schermata dei progetti. ``onOpened(state)`` riceve lo stato del server dopo che una
 * canzone si e' aperta (o creata in una raccolta); ``onNew`` apre la finestra "nuova canzone".
 */
export default function Projects({ onOpened, onNew, onOpenFile, onClose, openPath, setErr }) {
  const [lists, setLists] = useState(null)
  const [coll, setColl] = useState(null)
  const [win, setWin] = useState(null)        // 'collection' | 'trash'
  const ricarica = useCallback(() => api('/api/progetti').then(setLists).catch(e => setErr(e.message)), [setErr])
  useEffect(() => { ricarica() }, [ricarica, openPath])
  // Esc torna alla canzone, se non c'e' una finestra aperta sopra
  useEffect(() => {
    if (!onClose) return undefined
    const esc = e => { if (e.key === 'Escape' && !document.querySelector('.modal-bg')) onClose() }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onClose])
  const done = r => { if (r?.recent) setLists(r); else ricarica() }
  const apri = async path => {
    try { onOpened(await api('/api/project/open', { body: { path } })) } catch (e) { setErr(e.message) }
  }
  const nuovaQui = async collection => {
    try { onOpened(await api('/api/raccolta/canzone', { body: { collection } })) } catch (e) { setErr(e.message) }
  }
  return (
    <div className="projects" role="dialog" aria-label="Projects">
      <div className="pj-top">
        <img className="logo" src="./logo.svg" alt="" /><b className="brand">medit</b><span className="hint">Projects</span>
        <span className="grow" />
        <button className="primary" onClick={onNew}><Icon name="plus" size={14} /> New song</button>
        <button onClick={onOpenFile}><Icon name="folder" size={14} /> Open file…</button>
        <button onClick={() => setWin('trash')}><Icon name="trash" size={14} /> Trash</button>
        {onClose && <button className="icon-btn" title="Back to the song (Esc)" onClick={onClose}>✕</button>}
      </div>
      {coll
        ? <CollectionView path={coll} lists={lists} onBack={() => setColl(null)} onOpen={apri} onNewSong={nuovaQui} onDone={done} setErr={setErr} />
        : <div className="pj-body">
          <div className="pj-col">
            <h3>Recent songs</h3>
            <div className="pj-list big">
              {(lists?.recent || []).map(s => <SongRow key={s.path} s={s} aperta={s.path === lists.open} collections={lists.collections}
                onOpen={apri} onDone={done} setErr={setErr} forget />)}
              {lists && !lists.recent?.length && <p className="hint pad">No songs yet. <b>New song</b> starts one; songs you open or save show up here.</p>}
            </div>
          </div>
          <div className="pj-side">
            <div className="row"><h3 className="grow">Collections</h3>
              <button onClick={() => setWin('collection')} title="A folder for songs that belong together: an album, an EP, an artist, a client. They share a description and a memory">
                <Icon name="plus" size={14} /> New collection</button></div>
            <div className="pj-cards">
              {(lists?.collections || []).map(c => <button key={c.path} className="pj-card" title={c.path} onClick={() => setColl(c.path)}>
                <Icon name="folder" size={18} /><b>{c.name}</b>
                <span className="hint">{c.songs} song{c.songs === 1 ? '' : 's'}{c.description ? ` · ${c.description}` : ''}</span>
              </button>)}
            </div>
            {lists && !lists.collections?.length && <p className="hint">Group songs that belong together (an album, an EP, an artist,
              a client): each gets its own folder, and the assistant remembers the style of the collection in every one.</p>}
          </div>
        </div>}
      {win === 'collection' && <NewCollection home={lists?.home} onClose={() => setWin(null)} setErr={setErr}
        onDone={r => { done(r); if (r?.result?.path) setColl(r.result.path) }} />}
      {win === 'trash' && <Trash onClose={() => setWin(null)} onDone={done} setErr={setErr} />}
    </div>
  )
}
