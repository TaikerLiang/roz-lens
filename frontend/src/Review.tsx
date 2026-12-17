import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, get, type Draft, type Revision, type Side, type Thread } from './api'
import { Markdown } from './Markdown'
import { Busy, Failure, short, when } from './ui'

export interface At { side: Side; line: number }
export interface Target { path: string; start: At; end: At }
export const useThreads = (rev: Revision) => useQuery({ queryKey: ['discussions', rev.id], queryFn: () => get<{ threads: Thread[]; complete: boolean }>(`/revisions/${rev.id}/discussions`) })
export const useDrafts = (rev: Revision) => useQuery({ queryKey: ['drafts', rev.id], queryFn: () => get<Draft[]>(`/revisions/${rev.id}/drafts`) })
const lines = (a: number | null | undefined, b: number) => a && a !== b ? `lines ${a}–${b}` : `line ${b}`

export function ThreadCard({ thread, rev }: { thread: Thread; rev: Revision }) {
  const [open, setOpen] = useState(!thread.resolved), first = thread.notes[0]
  return <article className={'card thread' + (thread.resolved ? ' resolved' : '')} aria-label={`Discussion started by ${first.author.name}`}>
    {thread.resolved && <button className="fold" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? '▾' : '▸'} Resolved discussion by {first.author.name} ({thread.notes.length})</button>}
    {open && <>{thread.notes.map(n => <div className="note" key={n.id}><header><b>{n.author.name}</b> <span className="hint">{when(n.created_at)}{n.edited && ', edited'}</span></header><Markdown text={n.body} /></div>)}
      <footer><a href={`${rev.mr.web_url}#note_${first.id}`} target="_blank" rel="noopener noreferrer">Reply in GitLab</a></footer></>}
  </article>
}

/** Saves while you type, so a crash or a closed tab loses at most a moment of work. */
export function DraftEditor({ rev, target, draft, onCreated, onClose }: { rev: Revision; target?: Target; draft?: Draft; onCreated?: (id: number) => void; onClose: () => void }) {
  const client = useQueryClient(), [body, setBody] = useState(draft?.body ?? ''), [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle'), [error, setError] = useState<unknown>(null)
  const live = useRef({ id: draft?.id, body, saved: draft?.body ?? '', chain: Promise.resolve(true), dropped: false })
  live.current.body = body
  const flush = () => live.current.chain = live.current.chain.then(async () => {
    const l = live.current, text = l.body
    if (l.dropped || text === l.saved || !text.trim()) return true
    setState('saving')
    try {
      if (l.id) await api('PATCH', `/drafts/${l.id}`, { body: text })
      else { l.id = (await api<{ id: number }>('POST', `/revisions/${rev.id}/drafts`, { body: text, ...target })).id; onCreated?.(l.id) }
      l.saved = text; setError(null); setState('saved'); client.invalidateQueries({ queryKey: ['drafts'] }); return true
    } catch (e) { setError(e); setState('idle'); return false }
  })
  useEffect(() => { const t = setTimeout(flush, 600); return () => clearTimeout(t) }, [body])
  useEffect(() => () => { flush() }, [])
  const finish = async () => { if (await flush()) onClose() }
  const discard = async () => {
    const l = live.current; l.dropped = true; await l.chain
    try { if (l.id) { await api('DELETE', `/drafts/${l.id}`); client.invalidateQueries({ queryKey: ['drafts'] }) } onClose() } catch (e) { l.dropped = false; setError(e) }
  }
  return <div className="editing">
    <textarea aria-label="Draft comment" rows={4} value={body} onChange={e => setBody(e.target.value)} placeholder="Write a draft. Markdown works."
      onKeyDown={e => { if (e.key === 'Escape' || (e.key === 'Enter' && (e.metaKey || e.ctrlKey))) { e.preventDefault(); body.trim() || !live.current.id ? finish() : discard() } }} />
    {!!error && <Failure error={error} retry={flush} />}
    <div className="buttons"><button className="primary" disabled={!body.trim()} onClick={finish}>Done</button><button onClick={discard}>{live.current.id ? 'Delete draft' : 'Cancel'}</button>
      <span className="hint" role="status">{state === 'saving' ? 'Saving…' : state === 'saved' && body === live.current.saved ? 'Saved on this computer' : ''}</span></div>
  </div>
}

const place = (d: Draft) => d.path === null ? 'General draft' : `Draft on ${lines(d.start_side === d.end_side ? d.start_line : null, d.end_line)}${d.end_side === 'old' ? ' (old version)' : ''}`
export function DraftCard({ draft, rev, inPanel }: { draft: Draft; rev: Revision; inPanel?: boolean }) {
  const [editing, setEditing] = useState(false), client = useQueryClient(), [error, setError] = useState<unknown>(null)
  const remove = async () => { if (!confirm('Delete this draft?')) return; try { await api('DELETE', `/drafts/${draft.id}`); client.invalidateQueries({ queryKey: ['drafts'] }) } catch (e) { setError(e) } }
  return <article className="card draft" aria-label={place(draft)}>
    <header><b>{place(draft)}</b> <span className="hint">only on this computer</span></header>
    {inPanel && draft.path && <><p className="mono where">{draft.path}</p><pre className="excerpt">{draft.excerpt}</pre></>}
    {editing ? <DraftEditor rev={rev} draft={draft} onClose={() => setEditing(false)} /> : <><Markdown text={draft.body} /><div className="buttons"><button onClick={() => setEditing(true)}>Edit</button><button onClick={remove}>Delete</button></div></>}
    {!!error && <Failure error={error} />}
  </article>
}
export const Composer = ({ rev, target, onCreated, onClose }: { rev: Revision; target: Target; onCreated: (id: number) => void; onClose: () => void }) => (
  <article className="card draft" aria-label="New draft"><header><b>New draft on {lines(target.start.side === target.end.side ? target.start.line : null, target.end.line)}</b> <span className="hint">only on this computer. Shift-click a line number to cover more lines.</span></header>
    <DraftEditor rev={rev} target={target} onCreated={onCreated} onClose={onClose} /></article>
)

export function ReviewPanel({ rev, show, setShow, jump }: { rev: Revision; show: 'discussions' | 'drafts'; setShow: (s: 'discussions' | 'drafts') => void; jump: (path: string, at: At) => void }) {
  const threads = useThreads(rev), drafts = useDrafts(rev), [writing, setWriting] = useState(false), [created, setCreated] = useState<number | null>(null), [hide, setHide] = useState(false)
  const all = threads.data?.threads ?? [], open = all.filter(t => t.resolvable && !t.resolved).length
  const mine = (drafts.data ?? []).filter(d => d.revision_id === rev.id && d.id !== created), older = (drafts.data ?? []).filter(d => d.revision_id !== rev.id)
  return <aside className="side" aria-label="Review">
    <div className="switch" role="tablist"><button role="tab" aria-selected={show === 'discussions'} onClick={() => setShow('discussions')}>Discussions{threads.data && ` (${open} open)`}</button><button role="tab" aria-selected={show === 'drafts'} onClick={() => setShow('drafts')}>My drafts{drafts.data && ` (${drafts.data.length})`}</button></div>
    {show === 'discussions' ? <div className="scroll list">
      <div className="listbar"><label className="check"><input type="checkbox" checked={hide} onChange={e => setHide(e.target.checked)} /> Hide resolved</label><button onClick={() => threads.refetch()} disabled={threads.isFetching}>Refresh</button></div>
      {threads.error && <Failure error={threads.error} retry={() => threads.refetch()} />}{threads.isPending && <Busy>Loading discussions…</Busy>}
      {threads.isSuccess && !all.length && <p className="hint">No discussions yet.</p>}
      {threads.data?.complete === false && <p className="notice">There are too many discussions to load them all. Some are missing here.</p>}
      {all.filter(t => !hide || !t.resolved).map(t => <div key={t.id}>
        {t.path && (t.kind === 'inline' ? <button className="where mono" title={t.path} onClick={() => jump(t.path!, { side: t.side!, line: t.line! })}>{t.path.split('/').pop()}:{t.line}</button>
          : <p className="where hint"><span className="mono" title={t.path}>{t.path.split('/').pop()}{t.line ? ':' + t.line : ''}</span> {t.kind === 'outdated' ? 'on a different version' : 'cannot be matched to a line here'}</p>)}
        <ThreadCard thread={t} rev={rev} /></div>)}
    </div> : <div className="scroll list">
      {drafts.error && <Failure error={drafts.error} retry={() => drafts.refetch()} />}
      <p className="hint">Drafts stay on this computer. This version cannot send them to GitLab.</p>
      {writing ? <article className="card draft" aria-label="New general draft"><header><b>New general draft</b></header><DraftEditor rev={rev} onCreated={setCreated} onClose={() => { setWriting(false); setCreated(null) }} /></article> : <button onClick={() => setWriting(true)}>Write a general draft</button>}
      {mine.map(d => d.path === null ? <DraftCard key={d.id} draft={d} rev={rev} inPanel /> : <div key={d.id}><button className="where mono" title={d.path} onClick={() => jump(d.path!, { side: d.end_side, line: d.end_line })}>{d.path.split('/').pop()}:{d.end_line}</button><div className="card draft brief"><Markdown text={d.body} /></div></div>)}
      {!!older.length && <><h2>Written on other versions</h2><p className="hint">These stay with the version they were written on, because the code may have moved since.</p>{older.map(d => <div key={d.id}><p className="where hint">{d.version ? `Version ${d.version}` : short(d.head_sha)}</p><DraftCard draft={d} rev={rev} inPanel /></div>)}</>}
    </div>}
  </aside>
}
