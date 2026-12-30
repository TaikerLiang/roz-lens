import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { AiReview } from './Ai'
import { api, get, type Draft, type Note, type Preferences, type Revision, type Side, type Tab, type Thread } from './api'
import { askAbout, Chat } from './Chat'
import { Markdown } from './Markdown'
import { Busy, Failure, short, when } from './ui'

export interface At { side: Side; line: number }
export interface Target { path: string; start: At; end: At }
export const useThreads = (rev: Revision) => useQuery({ queryKey: ['discussions', rev.id], queryFn: () => get<{ threads: Thread[]; complete: boolean; can_reply: boolean }>(`/revisions/${rev.id}/discussions`), refetchInterval: 60_000 })
export const useDrafts = (rev: Revision) => useQuery({ queryKey: ['drafts', rev.id], queryFn: () => get<Draft[]>(`/revisions/${rev.id}/drafts`) })
const lines = (a: number | null | undefined, b: number) => a && a !== b ? `lines ${a}–${b}` : `line ${b}`

const replies = new Map<string, string>()            // unsent text, kept while the page is open
/** Replying is the one thing this application sends to GitLab, and only when the user presses Send. */
/** Reusable comment texts, kept with the preferences on this computer. */
function Templates({ insert }: { insert: (text: string) => void }) {
  const client = useQueryClient(), prefs = useQuery({ queryKey: ['preferences'], queryFn: () => get<Preferences>('/preferences') }).data
  const [editing, setEditing] = useState<Preferences['templates'] | null>(null), [error, setError] = useState<unknown>(null), dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { if (editing) dialog.current?.showModal() }, [!!editing])
  if (!prefs) return null
  const set = (i: number, change: Partial<Preferences['templates'][number]>) => setEditing(list => list!.map((t, j) => j === i ? { ...t, ...change } : t))
  const save = async () => {
    const next = { ...client.getQueryData<Preferences>(['preferences'])!, templates: editing!.map(t => ({ name: t.name.trim(), body: t.body })).filter(t => t.name || t.body.trim()) }
    try { await api('PUT', '/preferences', next); client.setQueryData(['preferences'], next); setEditing(null) } catch (e) { setError(e) }
  }
  return <>
    <select aria-label="Insert a template" value="" onChange={e => { if (e.target.value === 'edit') { setError(null); setEditing(prefs.templates) } else insert(prefs.templates[+e.target.value].body) }}>
      <option value="" disabled>Template…</option>{prefs.templates.map((t, i) => <option key={i} value={i}>{t.name}</option>)}<option value="edit">Edit templates…</option></select>
    {editing && <dialog ref={dialog} className="templates" onClose={() => setEditing(null)} aria-labelledby="templates"><h2 id="templates">Comment templates</h2>
      {!editing.length && <p className="hint">No templates yet. A template is a comment text you use often.</p>}
      {editing.map((t, i) => <fieldset key={i}><div className="inline"><input aria-label="Template name" placeholder="Name" maxLength={60} value={t.name} onChange={e => set(i, { name: e.target.value })} /><button onClick={() => setEditing(editing.filter((_, j) => j !== i))}>Remove</button></div>
        <textarea aria-label="Template text" rows={3} maxLength={5000} placeholder="Text. Markdown works." value={t.body} onChange={e => set(i, { body: e.target.value })} /></fieldset>)}
      {!!error && <Failure error={error} />}
      <div className="buttons"><button disabled={editing.length >= 30} onClick={() => setEditing([...editing, { name: '', body: '' }])}>Add a template</button><span className="grow" /><button className="primary" disabled={editing.some(t => !t.name.trim() !== !t.body.trim())} onClick={save}>Save</button><button onClick={() => setEditing(null)}>Cancel</button></div>
    </dialog>}
  </>
}
const added = (text: string, more: string) => text.trim() ? text.replace(/\n*$/, '\n\n') + more : more

function Reply({ thread, rev }: { thread: Thread; rev: Revision }) {
  const key = rev.id + thread.id, client = useQueryClient(), [text, setText] = useState(replies.get(key)), [busy, setBusy] = useState(false), [error, setError] = useState<unknown>(null)
  const change = (t?: string) => { if (t === undefined) replies.delete(key); else replies.set(key, t); setText(t) }
  const send = async () => {
    setBusy(true); setError(null)
    try { await api('POST', `/revisions/${rev.id}/discussions/${thread.id}/reply`, { body: text }); change(undefined) } catch (e) { setError(e) }
    setBusy(false); client.invalidateQueries({ queryKey: ['discussions', rev.id] })
  }
  if (text === undefined) return <button onClick={() => change('')}>Reply</button>
  return <div className="editing">
    <textarea aria-label="Reply" rows={3} value={text} autoFocus disabled={busy} onChange={e => change(e.target.value)} placeholder="Write a reply. Markdown works." onKeyDown={e => { if (e.key === 'Escape' && !text.trim()) change(undefined) }} />
    {!!error && <Failure error={error} />}
    <div className="buttons"><button className="primary" disabled={busy || !text.trim()} onClick={send}>{busy ? 'Sending…' : 'Send to GitLab'}</button><button disabled={busy} onClick={() => change(undefined)}>Cancel</button><Templates insert={t => change(added(text, t))} /></div>
  </div>
}

/** One comment. Your own can be edited or deleted in GitLab. */
function NoteView({ note: n, thread, rev }: { note: Note; thread: Thread; rev: Revision }) {
  const client = useQueryClient(), [text, setText] = useState<string>(), [busy, setBusy] = useState(false), [error, setError] = useState<unknown>(null), url = `/revisions/${rev.id}/discussions/${thread.id}/notes/${n.id}`
  const run = async (f: () => Promise<unknown>) => { setBusy(true); setError(null); try { await f(); setText(undefined) } catch (e) { setError(e) } setBusy(false); client.invalidateQueries({ queryKey: ['discussions', rev.id] }) }
  return <div className="note">
    <header><b>{n.author.name}</b> <span className="hint">{when(n.created_at)}{n.edited && ', edited'}</span>
      {n.mine && text === undefined && <span className="acts"><button className="quiet" onClick={() => setText(n.body)}>Edit</button><button className="quiet" disabled={busy} onClick={() => confirm('Delete this comment from GitLab? This cannot be undone.') && run(() => api('DELETE', url))}>Delete</button></span>}</header>
    {text === undefined ? <Markdown text={n.body} /> : <div className="editing">
      <textarea aria-label="Edit comment" rows={3} value={text} autoFocus disabled={busy} onChange={e => setText(e.target.value)} />
      <div className="buttons"><button className="primary" disabled={busy || !text.trim()} onClick={() => run(() => api('PATCH', url, { body: text }))}>{busy ? 'Saving…' : 'Save to GitLab'}</button><button disabled={busy} onClick={() => setText(undefined)}>Cancel</button></div></div>}
    {!!error && <Failure error={error} />}
  </div>
}

export function ThreadCard({ thread, rev, canReply }: { thread: Thread; rev: Revision; canReply?: boolean }) {
  const [open, setOpen] = useState(!thread.resolved), first = thread.notes[0], client = useQueryClient(), [busy, setBusy] = useState(false), [error, setError] = useState<unknown>(null)
  const resolve = async () => {
    setBusy(true); setError(null)
    try { await api('PUT', `/revisions/${rev.id}/discussions/${thread.id}/resolved`, { resolved: !thread.resolved }) } catch (e) { setError(e) }
    setBusy(false); client.invalidateQueries({ queryKey: ['discussions', rev.id] })
  }
  return <article className={'card thread' + (thread.resolved ? ' resolved' : '')} aria-label={`Discussion started by ${first.author.name}`}>
    {thread.resolved && <button className="fold" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? '▾' : '▸'} Resolved discussion by {first.author.name} ({thread.notes.length})</button>}
    {open && <>{thread.notes.map(n => <NoteView key={n.id} note={n} thread={thread} rev={rev} />)}
      {!!error && <Failure error={error} />}
      <footer>{canReply ? <><Reply thread={thread} rev={rev} />{thread.resolvable && <button disabled={busy} onClick={resolve}>{thread.resolved ? 'Reopen' : 'Resolve'}</button>}</>
        : <a href={`${rev.mr.web_url}#note_${first.id}`} target="_blank" rel="noopener noreferrer" title="Commenting from here needs a token with the api scope">Reply in GitLab</a>}
        <button className="quiet" title="Attach this discussion to a question in the Chat tab" onClick={() => askAbout(rev, { kind: 'discussion', discussion: thread.id })}>Ask about this</button></footer></>}
  </article>
}

/** Sends one draft to GitLab as a comment. The draft disappears once GitLab confirms it. */
function SendDraft({ id, rev, before, after, primary }: { id?: number; rev: Revision; before?: () => Promise<number | undefined>; after?: () => void; primary?: boolean }) {
  const client = useQueryClient(), can = useThreads(rev).data?.can_reply, [busy, setBusy] = useState(false), [error, setError] = useState<unknown>(null)
  const send = async () => {
    setBusy(true); setError(null)
    try {
      const draft = before ? await before() : id
      if (draft) { const r = await api<{ warning: string | null }>('POST', `/drafts/${draft}/send`); if (r.warning) alert(r.warning); after?.() }
    } catch (e) { setError(e) }
    setBusy(false); client.invalidateQueries({ queryKey: ['drafts'] }); client.invalidateQueries({ queryKey: ['discussions'] })
  }
  if (!can) return null
  return <><button className={primary ? 'primary' : ''} disabled={busy} onClick={send}>{busy ? 'Sending…' : 'Send to GitLab'}</button>{!!error && <div className="wide"><Failure error={error} /></div>}</>
}
const Unknown = ({ draft }: { draft: Draft }) => draft.state === 'unknown' ? <p className="notice">GitLab did not confirm this comment. Look for it in Discussions: if it is there, delete this draft. If not, send it again.</p> : null

/** A draft being written. It lives outside the editor component, so redrawing the screen cannot lose it. */
export interface Writing { id?: number; body: string; saved: string; target?: Target; chain: Promise<boolean>; dropped: boolean }
export const write = (from: { draft?: Draft; target?: Target } = {}): Writing => ({ id: from.draft?.id, body: from.draft?.body ?? '', saved: from.draft?.body ?? '', target: from.target, chain: Promise.resolve(true), dropped: false })
const dirty = (w: Writing) => !w.dropped && w.body !== w.saved && !!w.body.trim()
const unsaved = new Set<Writing>()
addEventListener('beforeunload', e => { if ([...unsaved].some(dirty)) e.preventDefault() })

/** Moves a draft to other lines. Positions are fixed when a draft is stored, so a stored one is replaced. */
export const retarget = (w: Writing, target: Target) => w.chain = w.chain.then(async () => {
  if (w.id) { try { await api('DELETE', `/drafts/${w.id}`) } catch { return false } w.id = undefined; w.saved = '' }
  w.target = target; return true
})

/** Saves while you type, so a crash or a closed tab loses at most a moment of work. */
export function DraftEditor({ rev, writing: w, onCreated, onClose }: { rev: Revision; writing: Writing; onCreated?: () => void; onClose: () => void }) {
  const client = useQueryClient(), [body, setBody] = useState(w.body), [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle'), [error, setError] = useState<unknown>(null), timer = useRef(0)
  const flush = () => w.chain = w.chain.then(async () => {
    const text = w.body
    if (!dirty(w)) return true
    setState('saving')
    try {
      if (w.id) await api('PATCH', `/drafts/${w.id}`, { body: text })
      else { w.id = (await api<{ id: number }>('POST', `/revisions/${rev.id}/drafts`, { body: text, ...w.target })).id; onCreated?.() }
      w.saved = text; setError(null); setState('saved'); client.invalidateQueries({ queryKey: ['drafts'] }); return true
    } catch (e) { setError(e); setState('idle'); return false }
  })
  useEffect(() => { w.body = body; if (dirty(w) && !timer.current) timer.current = window.setTimeout(() => { timer.current = 0; flush() }, 600) }, [body, w.target])
  useEffect(() => {
    let gone = false
    const again = () => { flush() }
    unsaved.add(w); addEventListener('rw-signed-in', again)
    // Keep trying after the editor is gone: the server may be restarting.
    const leave = async () => { if (await flush()) { unsaved.delete(w); removeEventListener('rw-signed-in', again) } else if (gone) setTimeout(leave, 3000) }
    return () => { gone = true; clearTimeout(timer.current); timer.current = 0; leave() }
  }, [])
  const finish = async () => { if (await flush()) onClose() }, canSend = useThreads(rev).data?.can_reply
  const discard = async () => {
    w.dropped = true; await w.chain
    try { if (w.id) { await api('DELETE', `/drafts/${w.id}`); client.invalidateQueries({ queryKey: ['drafts'] }) } onClose() } catch (e) { w.dropped = false; setError(e) }
  }
  return <div className="editing">
    <textarea aria-label="Draft comment" rows={4} value={body} onChange={e => { w.body = e.target.value; setBody(e.target.value) }} placeholder="Write a draft. Markdown works."
      onKeyDown={e => { if (e.key === 'Escape' || (e.key === 'Enter' && (e.metaKey || e.ctrlKey))) { e.preventDefault(); body.trim() || !w.id ? finish() : discard() } }} />
    {!!error && <Failure error={error} retry={flush} />}
    <div className="buttons"><SendDraft rev={rev} primary before={async () => (await flush()) ? w.id : undefined} after={() => { w.dropped = true; onClose() }} /><button className={canSend ? '' : 'primary'} disabled={!body.trim()} onClick={finish}>Done</button><button onClick={discard}>{w.id ? 'Delete draft' : 'Cancel'}</button><Templates insert={t => { w.body = added(body, t); setBody(w.body) }} />
      <span className="hint" role="status">{state === 'saving' ? 'Saving…' : state === 'saved' && body === w.saved ? 'Saved on this computer' : ''}</span></div>
  </div>
}

const place = (d: Draft) => d.path === null ? 'General draft' : `Draft on ${lines(d.start_side === d.end_side ? d.start_line : null, d.end_line)}${d.end_side === 'old' ? ' (old version)' : ''}`
export function DraftCard({ draft, rev, inPanel }: { draft: Draft; rev: Revision; inPanel?: boolean }) {
  const [editing, setEditing] = useState<Writing | null>(null), client = useQueryClient(), [error, setError] = useState<unknown>(null)
  const remove = async () => { if (!confirm('Delete this draft?')) return; try { await api('DELETE', `/drafts/${draft.id}`); client.invalidateQueries({ queryKey: ['drafts'] }) } catch (e) { setError(e) } }
  return <article className="card draft" aria-label={place(draft)}>
    <header><b>{place(draft)}</b> <span className="hint">only on this computer</span></header>
    {inPanel && draft.path && <><p className="mono where">{draft.path}</p><pre className="excerpt">{draft.excerpt}</pre></>}
    {editing ? <DraftEditor rev={rev} writing={editing} onClose={() => setEditing(null)} /> : <><Markdown text={draft.body} /><Unknown draft={draft} /><div className="buttons"><SendDraft id={draft.id} rev={rev} primary /><button onClick={() => setEditing(write({ draft }))}>Edit</button><button onClick={remove}>Delete</button></div></>}
    {!!error && <Failure error={error} />}
  </article>
}
export const Composer = ({ rev, target, writing, onCreated, onClose }: { rev: Revision; target: Target; writing: Writing; onCreated: () => void; onClose: () => void }) => (
  <article className="card draft" aria-label="New draft"><header><b>New draft on {lines(target.start.side === target.end.side ? target.start.line : null, target.end.line)}</b> <span className="hint">Shift-click a line number to cover more lines.</span></header>
    <DraftEditor rev={rev} writing={writing} onCreated={onCreated} onClose={onClose} /></article>
)

/** Collapsed, it is a narrow strip with the button that opens it. What is inside stays, so a reply or an edit in progress is not lost. */
export type PanelTab = 'discussions' | 'drafts' | 'ai' | 'chat'
export function ReviewPanel({ rev, expanded, setExpanded, show, setShow, jump, goto, tab }: { rev: Revision; expanded: boolean; setExpanded: (on: boolean) => void; show: PanelTab; setShow: (s: PanelTab) => void; jump: (path: string, at: At) => void; goto: (at: { path: string; line: number }) => void; tab?: Tab }) {
  const threads = useThreads(rev), drafts = useDrafts(rev), [writing, setWriting] = useState<Writing | null>(null), [, created] = useState(0), [hide, setHide] = useState(false)
  const all = threads.data?.threads ?? [], open = all.filter(t => t.resolvable && !t.resolved).length
  const mine = (drafts.data ?? []).filter(d => d.revision_id === rev.id && d.id !== writing?.id), older = (drafts.data ?? []).filter(d => d.revision_id !== rev.id)
  return <aside className="side" aria-label="Review">
    <div className="panel-head"><button className="quiet" aria-expanded={expanded} aria-label={expanded ? 'Collapse the review panel' : 'Expand the review panel'} title={expanded ? 'Collapse the review panel' : 'Expand the review panel'} onClick={() => setExpanded(!expanded)}>{expanded ? '»' : '«'}</button>
      <div className="switch" role="tablist" hidden={!expanded}><button role="tab" aria-selected={show === 'discussions'} onClick={() => setShow('discussions')}>Discussions{threads.data && ` (${open} open)`}</button><button role="tab" aria-selected={show === 'drafts'} onClick={() => setShow('drafts')}>My drafts{drafts.data && ` (${drafts.data.length})`}</button><button role="tab" aria-selected={show === 'ai'} onClick={() => setShow('ai')}>AI</button><button role="tab" aria-selected={show === 'chat'} onClick={() => setShow('chat')}>Chat</button></div></div>
    <div className="panel-body" hidden={!expanded}>{show === 'chat' ? <Chat key={rev.id} rev={rev} tab={tab} showDrafts={() => setShow('drafts')} goto={goto} /> : show === 'ai' ? <AiReview key={rev.id} rev={rev} jump={jump} /> : show === 'discussions' ? <div className="scroll list">
      <div className="listbar"><label className="check"><input type="checkbox" checked={hide} onChange={e => setHide(e.target.checked)} /> Hide resolved</label><button onClick={() => threads.refetch()} disabled={threads.isFetching}>Refresh</button></div>
      {threads.error && <Failure error={threads.error} retry={() => threads.refetch()} />}{threads.isPending && <Busy>Loading discussions…</Busy>}
      {threads.isSuccess && !all.length && <p className="hint">No discussions yet.</p>}
      {threads.data?.complete === false && <p className="notice">There are too many discussions to load them all. Some are missing here.</p>}
      {all.filter(t => !hide || !t.resolved).map(t => <div key={t.id}>
        {t.path && (t.kind === 'inline' ? <button className="where mono" title={t.path} onClick={() => jump(t.path!, { side: t.side!, line: t.line! })}>{t.path.split('/').pop()}:{t.line}</button>
          : <p className="where hint"><span className="mono" title={t.path}>{t.path.split('/').pop()}{t.line ? ':' + t.line : ''}</span> {t.kind === 'outdated' ? 'on a different version' : 'cannot be matched to a line here'}</p>)}
        <ThreadCard thread={t} rev={rev} canReply={threads.data?.can_reply} /></div>)}
    </div> : <div className="scroll list">
      {drafts.error && <Failure error={drafts.error} retry={() => drafts.refetch()} />}
      <p className="hint">Drafts stay on this computer until you send them. Each one is sent separately.</p>
      {writing ? <article className="card draft" aria-label="New general draft"><header><b>New general draft</b></header><DraftEditor rev={rev} writing={writing} onCreated={() => created(n => n + 1)} onClose={() => setWriting(null)} /></article> : <button onClick={() => setWriting(write())}>Write a general draft</button>}
      {mine.map(d => d.path === null ? <DraftCard key={d.id} draft={d} rev={rev} inPanel /> : <div key={d.id}><button className="where mono" title={d.path} onClick={() => jump(d.path!, { side: d.end_side, line: d.end_line })}>{d.path.split('/').pop()}:{d.end_line}</button><div className="card draft"><div className="brief"><Markdown text={d.body} /></div><Unknown draft={d} /><div className="buttons"><SendDraft id={d.id} rev={rev} /></div></div></div>)}
      {!!older.length && <><h2>Written on other versions</h2><p className="hint">These stay with the version they were written on, because the code may have moved since.</p>{older.map(d => <div key={d.id}><p className="where hint">{d.version ? `Version ${d.version}` : short(d.head_sha)}</p><DraftCard draft={d} rev={rev} inPanel /></div>)}</>}
    </div>}</div>
  </aside>
}
