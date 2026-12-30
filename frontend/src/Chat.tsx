import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { api, get, type Revision, type Row, type Side, type Tab } from './api'
import { Markdown } from './Markdown'
import { Busy, Failure, short } from './ui'

/** Something attached to a question, as the server read it: `label` is its chip, `about` and `text` are what the model is sent. */
export interface Attachment { kind: 'selection' | 'file' | 'diff' | 'finding' | 'discussion'; path?: string; side?: Side; start?: number; end?: number; commit?: string | null; text?: string; finding?: number; discussion?: string; sha?: string; label: string; about: string; chars: number }
type Ref = Omit<Attachment, 'label' | 'about' | 'chars'>
type Status = 'DONE' | 'ANSWERING' | 'FAILED' | 'CANCELLED' | 'INTERRUPTED'
/** One tool the model called while answering (AD-29), as the server describes it: a Read or a Definition names the file and line it leads to. */
interface Step { tool: string; text: string; state: 'running' | 'done' | 'error' | 'limit'; path?: string; line?: number }
interface Message { id: number; role: 'user' | 'assistant'; text: string; attachments: Attachment[]; revision_id: number; version: number | null; head_sha: string; status: Status; name: string | null; model: string | null; time_limit: number | null; received: number; thinking: number; finish: string | null; error: string | null; steps: Step[]; note: string | null; started_at: string | null; inline?: { path: string; side: Side; line: number } | null }
type Goto = (at: { path: string; line: number }) => void
interface Conversation { id: number; title: string; created_at: string; messages: Message[] }
interface Model { name: string; address: string; model: string; key: boolean; default: boolean }
const MAX_REQUEST = 2 ** 20  // the largest request the app accepts (api.py)
const SUGGESTIONS = ['Explain this pattern', 'Is there a simpler way?', 'What could break here?', 'How should this be tested?']

/** What is being written for this version of the merge request and not sent yet, kept while the page is open, so that switching tabs loses nothing. Per version, so an attachment is never sent with a version it was not read from. chat: undefined shows the latest conversation, null a new one. */
interface Unsent { text: string; attachments: Attachment[]; chat?: number | null; error: unknown }
const unsent = new Map<string, Unsent>()
/** Two attachments are the same when they name the same thing; labels can repeat, such as two files of one name. */
const same = (a: Ref, b: Ref) => (['kind', 'path', 'side', 'start', 'end', 'commit', 'finding', 'discussion'] as const).every(k => (a[k] ?? null) === (b[k] ?? null))
const unsentFor = (rev: Revision) => { const k = `${rev.project}!${rev.mr.iid}!${rev.id}`; let u = unsent.get(k); if (!u) unsent.set(k, u = { text: '', attachments: [], error: null }); return u }

/** Attaches something to the next question and opens the Chat tab. The server reads it now, so the chip names what will be sent and a problem shows at once. */
export async function askAbout(rev: Revision, ref: Ref) {
  const u = unsentFor(rev)
  dispatchEvent(new Event('rw-open-chat'))
  try { const a = await api<Attachment>('POST', `/revisions/${rev.id}/chat-attachment`, ref); u.attachments = [...u.attachments.filter(x => !same(x, a)), a]; u.error = null } catch (e) { u.error = e }
  dispatchEvent(new Event('rw-chat'))
}

/** Selected lines of a diff or file view. A unified selection of removed and added lines keeps their signs, and is numbered on the side of its last line, so it ends where it was selected to end. */
export function selected(path: string, commit: string | null, s: { rows: Row[]; text: string[] }): Ref {
  const side: Side | null = s.rows.every(r => r[2] !== null) ? 'new' : s.rows.every(r => r[1] !== null) ? 'old' : null, last = s.rows.at(-1)!
  const on: Side = side ?? (last[2] !== null ? 'new' : 'old'), numbers = s.rows.map(r => on === 'old' ? r[1] : r[2]).filter((n): n is number => n !== null), sign = { add: '+', del: '-', ctx: ' ' }
  return { kind: 'selection', path, commit, side: on, start: numbers[0], end: numbers.at(-1), text: s.text.map((t, i) => side ? t : sign[s.rows[i][0]] + t).join('\n') }
}

const seconds = (s: number) => s < 60 ? `${s} s` : `${Math.floor(s / 60)} min`

/** What the model read by itself, between the question and the answer. A read or a definition on this version opens that file at that line. */
const Steps = ({ m, rev, goto }: { m: Message; rev: Revision; goto: Goto }) => <ol className="steps" aria-label="Steps">{m.steps.map((s, i) => {
  const text = s.state === 'running' && m.status !== 'ANSWERING' ? `${s.text.replace(/…$/, '')} — stopped` : s.text
  return <li key={i} className={s.state}>{s.path && s.line && m.revision_id === rev.id ? <button className="step-link" title={`Open ${s.path} at line ${s.line}`} onClick={() => goto({ path: s.path!, line: s.line! })}>{text}</button> : <span>{text}</span>}</li>
})}</ol>

function Answer({ m, rev, now, done, goto }: { m: Message; rev: Revision; now: number; done: (error: unknown) => void; goto: Goto }) {
  const client = useQueryClient(), [copied, setCopied] = useState(false)
  const waited = m.started_at ? Math.max(0, Math.floor((now - Date.parse(m.started_at)) / 1000)) : 0
  const doing = m.received ? `answering… ${m.received.toLocaleString()} characters` : m.thinking ? `thinking… ${m.thinking.toLocaleString()} characters` : 'waiting for the model…'
  const draft = async (inline: boolean) => { try { await api('POST', `/chat/answers/${m.id}/draft`, { inline }); client.invalidateQueries({ queryKey: ['drafts'] }); done(null) } catch (e) { done(e) } }
  const copy = () => navigator.clipboard.writeText(m.text).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) }, () => {})
  return <article className="answer" aria-label="Answer">
    {m.note && <p className="notice">{m.note}</p>}
    {!!m.steps.length && <Steps m={m} rev={rev} goto={goto} />}
    {m.text && <Markdown text={m.text} />}
    {m.status === 'ANSWERING' && <p className="hint working" role="status">{doing} · {seconds(waited)}{m.time_limit ? ` of ${m.time_limit} min` : ''} · {m.name}</p>}
    {m.error && <p className="notice bad">{m.error}</p>}
    {m.status === 'CANCELLED' && <p className="hint">Stopped.</p>}
    {m.status === 'INTERRUPTED' && <p className="hint">Roz Lens stopped before this answer was complete.</p>}
    {m.finish === 'length' && <p className="hint">The answer reached the model's length limit and was cut off.</p>}
    {m.text && m.status !== 'ANSWERING' && <div className="answer-acts"><button className="quiet" onClick={copy}>{copied ? 'Copied' : 'Copy'}</button><button className="quiet" onClick={() => draft(false)}>Make a draft comment</button>
      {m.inline && <button className="quiet" title={`An inline draft on ${m.inline.path}:${m.inline.line}`} onClick={() => draft(true)}>Draft on {m.inline.path.split('/').pop()}:{m.inline.line}</button>}
      {m.revision_id !== rev.id && <span className="hint">on {m.version ? `version ${m.version}` : short(m.head_sha)}</span>}</div>}
  </article>
}

const Question = ({ m, rev }: { m: Message; rev: Revision }) => <div className="ask">
  {!!m.attachments.length && <div className="sent">{m.attachments.map((a, i) => <details key={i} className="chip"><summary title={`${a.chars.toLocaleString()} characters`}>{a.label}</summary><p className="hint">Sent as {a.about}.</p><pre>{a.text}</pre></details>)}</div>}
  <div className="bubble">{m.text}</div>
  {m.revision_id !== rev.id && <p className="hint">Asked on {m.version ? `version ${m.version}` : short(m.head_sha)}</p>}
</div>

/** The attachments the composer offers: the open file's changes, the whole open file and the diff of this version. */
function Attach({ rev, tab }: { rev: Revision; tab?: Tab }) {
  const [open, setOpen] = useState(false), name = tab?.path.split('/').pop(), changed = rev.files.find(f => f.path === tab?.path)
  const items: [string, Ref][] = [...(tab?.kind === 'diff' && changed && !tab.commit ? [[`Changes to ${name}`, { kind: 'diff', path: tab.path }] as [string, Ref]] : []),
    ...(tab && tab.kind !== 'overview' && changed?.status !== 'deleted' ? [[`${name} (whole file)`, { kind: 'file', path: tab.path }] as [string, Ref]] : []), ['Diff of this version', { kind: 'diff' }]]
  return <div className="attach" onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false) }} onKeyDown={e => { if (e.key === 'Escape') setOpen(false) }}>
    <button className="round" aria-label="Attach" title="Attach" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>+</button>
    {open && <div className="menu" role="menu">{items.map(([label, ref]) => <button key={label} role="menuitem" onClick={() => { setOpen(false); askAbout(rev, ref) }}>{label}</button>)}</div>}
  </div>
}

/** A conversation with a model about this merge request (AD-28). What is sent is what is shown: the question, the chips above it and the conversation so far. */
export function Chat({ rev, tab, showDrafts, goto }: { rev: Revision; tab?: Tab; showDrafts: () => void; goto: Goto }) {
  const client = useQueryClient(), u = unsentFor(rev), [, redraw] = useState(0), [busy, setBusy] = useState(false), [chosen, setChosen] = useState(''), box = useRef<HTMLTextAreaElement>(null), log = useRef<HTMLDivElement>(null), stick = useRef(true)
  const set = (change: Partial<Unsent>) => { Object.assign(u, change); redraw(n => n + 1) }
  useEffect(() => { const f = () => { redraw(n => n + 1); box.current?.focus() }; addEventListener('rw-chat', f); return () => removeEventListener('rw-chat', f) }, [])
  const models = useQuery({ queryKey: ['ai-models'], queryFn: () => get<{ models: Model[] }>('/ai/models') })
  const list = useQuery({ queryKey: ['chats', rev.id], queryFn: () => get<{ chats: { id: number; title: string; created_at: string }[] }>(`/revisions/${rev.id}/chats`) })
  const id = u.chat === undefined ? list.data?.chats[0]?.id ?? null : u.chat
  const conversation = useQuery({ queryKey: ['chat', id], enabled: id !== null, queryFn: () => get<Conversation>(`/chats/${id}`), refetchInterval: q => q.state.data?.messages.at(-1)?.status === 'ANSWERING' ? 500 : false })
  const messages = id === null ? [] : conversation.data?.messages ?? [], last = messages.at(-1), answering = last?.status === 'ANSWERING'
  const [now, setNow] = useState(Date.now)
  useEffect(() => { if (!answering) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t) }, [answering])  // the time waited goes on while nothing arrives
  useEffect(() => { if (stick.current) log.current?.scrollTo({ top: log.current.scrollHeight }) }, [id, messages.length, last?.text, last?.status, last?.thinking, last?.steps?.length])
  useEffect(() => { const b = box.current; if (b) { b.style.height = 'auto'; b.style.height = `${Math.min(b.scrollHeight, 200)}px` } }, [u.text])
  const usable = (models.data?.models ?? []).filter(m => m.key), model = usable.find(m => m.name === chosen) ?? usable.find(m => m.default) ?? usable[0]
  const send = async () => {
    if (!u.text.trim() || busy || answering || !model) return
    setBusy(true); set({ error: null }); stick.current = true
    const sending = { text: u.text, attachments: u.attachments }, from = u.chat
    try {
      const body = { question: u.text, attachments: u.attachments.map(({ label: _l, about: _a, chars: _c, ...ref }) => ref.kind === 'selection' ? ref : { ...ref, text: undefined }), name: model.name }
      // selected lines travel with the question, and the app takes requests of at most 1 MB: say so here rather than send what would be refused
      const size = new Blob([JSON.stringify(body)]).size
      if (size > MAX_REQUEST) throw new Error(`The selected lines attached are too large to send together: ${(size / 2 ** 20).toFixed(1)} MB, and at most 1 MB can be sent in one question. Remove a selection, or attach the whole file or its changes instead.`)
      const c = await api<Conversation>('POST', id === null ? `/revisions/${rev.id}/chats` : `/revisions/${rev.id}/chats/${id}/messages`, body)
      // only what was sent is cleared: what was written, attached or chosen while it was being sent stays
      client.setQueryData(['chat', c.id], c); set({ chat: u.chat === from ? c.id : u.chat, text: u.text === sending.text ? '' : u.text, attachments: u.attachments.filter(a => !sending.attachments.includes(a)) }); client.invalidateQueries({ queryKey: ['chats', rev.id] })
    } catch (e) { set({ error: e }) } finally { setBusy(false) }
  }
  const stop = async () => { try { await api('POST', `/chats/${id}/stop`) } catch (e) { set({ error: e }) } client.invalidateQueries({ queryKey: ['chat', id] }) }
  const remove = async () => {
    if (!confirm('Delete this chat? It is removed from this computer.')) return
    try { await api('DELETE', `/chats/${id}`); set({ chat: list.data?.chats.find(c => c.id !== id)?.id ?? null }); client.removeQueries({ queryKey: ['chat', id] }); await client.invalidateQueries({ queryKey: ['chats', rev.id] }) } catch (e) { set({ error: e }) }
  }
  const keys = (e: KeyboardEvent<HTMLTextAreaElement>) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send() } }
  const chats = list.data?.chats ?? []
  if (models.error || list.error) return <div className="scroll list"><Failure error={models.error ?? list.error} /></div>
  if (!models.data || !list.data) return <div className="scroll list"><Busy>Loading…</Busy></div>

  return <div className="chat">
    {!!chats.length && <div className="chat-head">
      <select aria-label="Conversation" value={id ?? ''} onChange={e => { stick.current = true; set({ chat: e.target.value ? +e.target.value : null }) }}>{id === null && <option value="">New chat</option>}{chats.map(c => <option key={c.id} value={c.id}>{c.title}</option>)}</select>
      <button className="quiet" disabled={id === null} onClick={() => { set({ chat: null }); box.current?.focus() }}>New chat</button>{id !== null && <button className="quiet" aria-label="Delete this chat" title="Delete this chat" onClick={remove}>Delete</button>}</div>}
    <div className="chat-log" ref={log} onScroll={e => { const l = e.currentTarget; stick.current = l.scrollHeight - l.scrollTop - l.clientHeight < 60 }}>
      {conversation.error && id !== null && <Failure error={conversation.error} />}
      {id !== null && conversation.isPending && <Busy>Loading the chat…</Busy>}
      {!messages.length && !(id !== null && conversation.isPending) && <div className="chat-empty">
        <h2>What would you like to know?</h2>
        <p className="hint">Ask about the code in this merge request. Select lines and press <kbd>a</kbd> or Ask AI to attach them.</p>
        <div className="suggest">{SUGGESTIONS.map(s => <button key={s} onClick={() => { set({ text: s }); box.current?.focus() }}>{s}</button>)}</div>
      </div>}
      {messages.map(m => m.role === 'user' ? <Question key={m.id} m={m} rev={rev} /> : <Answer key={m.id} m={m} rev={rev} now={now} goto={goto} done={e => e ? set({ error: e }) : showDrafts()} />)}
    </div>
    <div className="composer">
      {!!u.error && <Failure error={u.error} retry={() => set({ error: null })} />}
      {!model ? <p className="hint">Add a model and its key in <a href="#/settings/ai">Settings</a> first.</p> : <>
        {!!u.attachments.length && <ul className="chips" aria-label="Attached">{u.attachments.map((a, i) => <li key={i} className="chip" title={`${a.about}, ${a.chars.toLocaleString()} characters`}><span>{a.label}</span><button aria-label={`Remove ${a.label}`} onClick={() => set({ attachments: u.attachments.filter(x => x !== a) })}>✕</button></li>)}</ul>}
        <div className="pill">
          <textarea ref={box} aria-label="Ask about this merge request" placeholder={messages.length ? 'Ask a follow-up question' : 'Ask about this merge request'} rows={1} value={u.text} onChange={e => set({ text: e.target.value })} onKeyDown={keys} />
          <div className="pill-row"><Attach rev={rev} tab={tab} />
            {usable.length > 1 ? <select aria-label="Model" className="model" value={model.name} onChange={e => setChosen(e.target.value)}>{usable.map(m => <option key={m.name}>{m.name}</option>)}</select> : <span className="hint model">{model.name}</span>}
            <span className="grow" />
            {answering ? <button className="round send" aria-label="Stop" title="Stop" onClick={stop}><span className="square" /></button>
              : <button className="round send" aria-label="Send" title="Send (Enter)" disabled={!u.text.trim() || busy} onClick={send}>↑</button>}</div>
        </div>
        <p className="hint fine">Sends the question, its attachments and this chat to <b>{model.model}</b> at {model.address}, and what the model reads of this version by itself. Kept on this computer only.</p></>}
    </div>
  </div>
}
