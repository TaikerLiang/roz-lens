import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { api, get, type Revision } from './api'
import { askAbout } from './Chat'
import { Markdown } from './Markdown'
import { inTreeOrder } from './Tree'
import { Busy, Failure, isCode, short, when } from './ui'

interface Model { name: string; address: string; model: string; key: boolean; default: boolean; time_limit: number; thinking_off: boolean; reviews_at_once: number }
interface Tested { reply: string; model: string | null; ms: number }
const blank = { name: '', address: '', model: '', key: '', remember: true, known: false, time_limit: '10', thinking_off: false, reviews_at_once: '2' }

/** The models that can be asked, each an OpenAI-compatible address with its own key. */
export function AiModels() {
  const client = useQueryClient(), list = useQuery({ queryKey: ['ai-models'], queryFn: () => get<{ models: Model[] }>('/ai/models') })
  const [form, setForm] = useState<typeof blank | null>(null), [error, setError] = useState<unknown>(null), [busy, setBusy] = useState(''), [tested, setTested] = useState<Record<string, Tested | { error: unknown }>>({})
  const run = async (what: string, f: () => Promise<unknown>) => { setBusy(what); setError(null); try { await f(); await client.invalidateQueries({ queryKey: ['ai-models'] }) } catch (e) { setError(e) } finally { setBusy('') } }
  const submit = (e: FormEvent) => {
    e.preventDefault(); const f = form!
    run('save', async () => { await api('PUT', `/ai/models/${encodeURIComponent(f.name.trim())}`, { address: f.address.trim(), model: f.model.trim(), key: f.key.trim(), remember: f.remember, time_limit: +f.time_limit, thinking_off: f.thinking_off, reviews_at_once: +f.reviews_at_once }); setTested(t => ({ ...t, [f.name.trim()]: undefined! })); setForm(null) })
  }
  const test = async (name: string) => {
    setBusy('test' + name); setTested(t => ({ ...t, [name]: undefined! }))
    try { const r = await api<Tested>('POST', `/ai/models/${encodeURIComponent(name)}/test`); setTested(t => ({ ...t, [name]: r })) } catch (error) { setTested(t => ({ ...t, [name]: { error } })) } finally { setBusy('') }
  }
  const set = (change: Partial<typeof blank>) => setForm(f => ({ ...f!, ...change }))
  if (!list.data) return list.error ? <Failure error={list.error} /> : null
  return <section className="models" aria-label="AI models">
    <p className="hint">Each model is reached through an OpenAI-compatible address with its own API key. Whatever you later ask a model to review is sent to that address, so add only services you are allowed to use. Testing sends one fixed sentence and no code.</p>
    <ul>{list.data.models.map(m => { const t = tested[m.name]; return <li key={m.name}>
      <div className="inline"><b>{m.name}</b>{m.default && <span className="tag">Default</span>}{m.thinking_off && <span className="tag">Thinking off</span>}<span className="grow" /><span className="hint">{m.key ? 'Key saved' : 'No key'}</span></div>
      <div className="hint mono">{m.model} at {m.address}</div>
      <div className="hint">Time limit: {m.time_limit} {m.time_limit === 1 ? 'minute' : 'minutes'} per request · {m.reviews_at_once === 1 ? '1 review' : `${m.reviews_at_once} reviews`} at once</div>
      <div className="buttons"><button disabled={!!busy || !m.key} onClick={() => test(m.name)}>{busy === 'test' + m.name ? 'Asking…' : 'Test'}</button><button disabled={!!busy} onClick={() => { setError(null); setForm({ ...blank, name: m.name, address: m.address, model: m.model, known: true, time_limit: String(m.time_limit), thinking_off: m.thinking_off, reviews_at_once: String(m.reviews_at_once) }) }}>Edit</button>
        {!m.default && <button disabled={!!busy} onClick={() => run('default', () => api('PUT', '/ai/default', { name: m.name }))}>Make default</button>}
        <button disabled={!!busy} onClick={() => { if (confirm(`Remove ${m.name} and its key?`)) run('remove', () => api('DELETE', `/ai/models/${encodeURIComponent(m.name)}`)) }}>Remove</button></div>
      {t && ('error' in t ? <Failure error={t.error} /> : <p className="hint" role="status">It answered in {(t.ms / 1000).toFixed(1)} s{t.model ? ` as ${t.model}` : ''}: “{t.reply}”</p>)}
    </li> })}</ul>
    {!form && !list.data.models.length && <p className="hint">No models yet.</p>}
    {form ? <form onSubmit={submit} aria-label={form.known ? `Edit ${form.name}` : 'Add a model'}>
      <label htmlFor="ai-name">Name</label>
      <input id="ai-name" value={form.name} disabled={form.known} onChange={e => set({ name: e.target.value })} required maxLength={40} pattern="[A-Za-z0-9][A-Za-z0-9 ._\-]*" placeholder="Your own name for it, such as Fast" />
      <label htmlFor="ai-address">Address</label>
      <input id="ai-address" value={form.address} onChange={e => set({ address: e.target.value })} required placeholder="https://host/v1" spellCheck={false} />
      <label htmlFor="ai-model">Model</label>
      <input id="ai-model" value={form.model} onChange={e => set({ model: e.target.value })} required maxLength={200} placeholder="The model's name at that service" spellCheck={false} />
      <label htmlFor="ai-limit">Time limit in minutes</label>
      <input id="ai-limit" type="number" min={1} max={60} step={1} required value={form.time_limit} onChange={e => set({ time_limit: e.target.value })} />
      <p className="hint">The longest one request may take, from sending it until the answer ends, from 1 to 60. A slow model that thinks before it answers may need more than 10.</p>
      <label htmlFor="ai-at-once">Reviews at once</label>
      <input id="ai-at-once" type="number" min={1} max={8} step={1} required value={form.reviews_at_once} onChange={e => set({ reviews_at_once: e.target.value })} />
      <p className="hint">How many reviews using this model run at the same time, from 1 to 8; the others wait in the order asked. Too many may slow the model service down or make it refuse requests.</p>
      <label className="check"><input type="checkbox" checked={form.thinking_off} onChange={e => set({ thinking_off: e.target.checked })} /> Turn off thinking</label>
      <p className="hint">For models such as Qwen3 that think before they answer: asks for the answer straight away, which can be much faster. If the service does not accept it, untick it.</p>
      <label htmlFor="ai-key">API key</label>
      <input id="ai-key" type="password" value={form.key} onChange={e => set({ key: e.target.value })} autoComplete="off" placeholder={form.known ? 'Leave empty to keep the current one' : ''} />
      {form.known && <p className="hint">If you change the address, enter the key again: a saved key is never sent to a new address.</p>}
      <label className="check"><input type="checkbox" checked={form.remember} onChange={e => set({ remember: e.target.checked })} /> Remember the key after Roz Lens stops, in secrets.json in the data folder (only your user account can read it)</label>
      <div className="buttons"><button className="primary" disabled={!!busy}>{busy === 'save' ? 'Saving…' : 'Save'}</button><button type="button" onClick={() => { setForm(null); setError(null) }}>Cancel</button></div>
    </form> : <div className="buttons"><button disabled={list.data.models.length >= 20} onClick={() => { setError(null); setForm(blank) }}>Add a model</button></div>}
    {!!error && <Failure error={error} />}
  </section>
}

interface Finding { id: number; path: string; line: number | null; inline: number; shown: number | null; category: string | null; severity: 'high' | 'medium' | 'low'; title: string; body: string; state: 'open' | 'drafted' | 'dismissed' }
interface Cover { path: string; state: 'reviewed' | 'partly' | 'not_covered' | 'skipped'; reason: string | null; parts: number[] }
interface Task { seq: number; status: string; started_at: string | null; received: number; thinking: number; ms: number | null; error: string | null; files: string[] }
type Status = 'QUEUED' | 'PLANNING' | 'COLLECTING_CONTEXT' | 'REVIEWING' | 'VERIFYING' | 'COMPLETED' | 'PARTIAL' | 'FAILED' | 'CANCELLED' | 'INTERRUPTED'
interface RunBrief { id: number; status: Status; name: string; model: string; profile: string; created_at: string; findings: number; open: number }
interface FullRun extends Omit<RunBrief, 'findings'> { address: string; head_sha: string; prompt_version: string; summary: string; coverage: Cover[]; budget: { time_limit?: number }; error: string | null; tasks: Task[]; findings: Finding[]; usage: { input: number | null; output: number | null } }
const ACTIVE: Status[] = ['QUEUED', 'PLANNING', 'COLLECTING_CONTEXT', 'REVIEWING', 'VERIFYING']
const SEVERITY = { high: 'High', medium: 'Medium', low: 'Low' }, RANK = { high: 0, medium: 1, low: 2 }
const LABEL: Record<Status, string> = { QUEUED: 'Waiting', PLANNING: 'Preparing', COLLECTING_CONTEXT: 'Collecting context', REVIEWING: 'Reviewing', VERIFYING: 'Checking findings', COMPLETED: 'Completed', PARTIAL: 'Partly completed', FAILED: 'Failed', CANCELLED: 'Cancelled', INTERRUPTED: 'Interrupted' }

const PART: Record<string, string> = { DONE: 'Done', FAILED: 'Failed', SKIPPED: 'Skipped', CANCELLED: 'Cancelled', INTERRUPTED: 'Interrupted', RUNNING: 'Running', QUEUED: 'Waiting' }
const span = (s: number) => s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`

/** Every part of a review: its files, its state and its time (issue #38). Open while the review runs, folded afterwards so the findings stay on top. */
function Parts({ tasks, active, now, limit, doing }: { tasks: Task[]; active: boolean; now: number; limit?: number; doing: string }) {
  const [open, setOpen] = useState<boolean | null>(null), box = useRef<HTMLOListElement>(null), running = tasks.find(t => t.status === 'RUNNING')?.seq, shown = open ?? active
  useEffect(() => { const b = box.current, row = b?.querySelector<HTMLElement>('[aria-current]'); if (b && row) b.scrollTop = row.offsetTop - b.clientHeight / 2 }, [running, shown])  // among dozens of parts, the running one stays in sight
  const counts = Object.keys(PART).map(s => [tasks.filter(t => t.status === s).length, PART[s].toLowerCase()] as const).filter(([n]) => n)
  return <details className="parts" open={shown}>
    <summary onClick={e => { e.preventDefault(); setOpen(!shown) }}>{tasks.length} {tasks.length === 1 ? 'part' : 'parts'}: {counts.map(([n, s]) => `${n} ${s}`).join(', ')}</summary>
    <ol ref={box} aria-label="Parts">{tasks.map(t => {
      const going = t.status === 'RUNNING', s = going && t.started_at ? Math.max(0, Math.floor((now - Date.parse(t.started_at)) / 1000)) : t.ms !== null ? Math.round(t.ms / 1000) : null
      return <li key={t.seq} className={t.status.toLowerCase()} aria-current={going || undefined}>
        <details><summary><span className="n">{t.seq}</span><span className="files" title={t.files.join('\n')}>{t.files.length} {t.files.length === 1 ? 'file' : 'files'}</span><span className="state">{PART[t.status] ?? t.status}</span>
          <span className="took">{s === null ? '' : !going && t.ms! < 1000 ? '<1 s' : span(s)}</span></summary>
          <ul>{t.files.map(f => <li key={f} className="mono">{f}</li>)}</ul></details>
        {going && <p className="hint">{doing}{limit ? ` · ${limit} min limit` : ''}</p>}
        {t.error && <p className="error">{t.error}</p>}
      </li> })}</ol>
  </details>
}

interface Queued { id: number; revision: number; project: string; iid: number; title: string; version: number | null; head_sha: string; name: string; model: string; status: 'running' | 'waiting'; part: number; parts: number; place: number | null; created_at: string }
const ordinal = (n: number) => n + (n % 100 >= 11 && n % 100 <= 13 ? 'th' : ['th', 'st', 'nd', 'rd'][n % 10] ?? 'th')
const ago = (iso: string, now: number) => { const m = Math.floor((now - Date.parse(iso)) / 60000); return m < 1 ? 'just now' : m < 60 ? `${m} min ago` : `${Math.floor(m / 60)} h ago` }

/** In the top bar: how many reviews are running and waiting, over all merge requests; it opens the list of them (issue #38, AD-30). Hidden when there are none. */
export function ReviewQueue() {
  const client = useQueryClient(), [open, setOpen] = useState(false), [error, setError] = useState<unknown>(null), dialog = useRef<HTMLDialogElement>(null)
  // asked every 2 s while the list is open and every 5 s while a review is going on; otherwise once a minute, since one may be asked for in another window
  const list = useQuery({ queryKey: ['ai-queue'], queryFn: () => get<{ reviews: Queued[] }>('/ai/queue'), staleTime: 0, refetchInterval: q => open ? 2000 : q.state.data?.reviews.length ? 5000 : 60_000 })
  useEffect(() => { const f = () => setOpen(true); addEventListener('rw-reviews', f); return () => removeEventListener('rw-reviews', f) }, [])
  useEffect(() => { if (open) dialog.current?.showModal() }, [open])
  const all = list.data?.reviews ?? [], running = all.filter(r => r.status === 'running').length, waiting = all.length - running, now = list.dataUpdatedAt
  const cancel = async (id: number) => {
    setError(null)
    try { await api('POST', `/ai/runs/${id}/cancel`) } catch (e) { if (!isCode(e, 'not_running')) setError(e) }  // it ended by itself in the meantime
    client.invalidateQueries({ queryKey: ['ai-queue'] }); client.invalidateQueries({ queryKey: ['ai-run', id] })
  }
  return <>
    {!!all.length && <button className="queue working" aria-label={`Reviews: ${running} running, ${waiting} waiting`} title="Reviews running and waiting, over all merge requests" onClick={() => setOpen(true)}>{[running && `${running} running`, waiting && `${waiting} waiting`].filter(Boolean).join(' · ')}</button>}
    {open && <dialog ref={dialog} className="reviews" onClose={() => { setOpen(false); setError(null) }} aria-labelledby="reviews"><h2 id="reviews">Reviews running and waiting</h2>
      {list.error ? <Failure error={list.error} /> : !all.length && <p className="hint">No review is running or waiting.</p>}
      <ul>{all.map(r => <li key={r.id}>
        <a href={`#/r/${r.revision}/ai`} title="Open this review" onClick={() => { dialog.current?.close(); client.invalidateQueries({ queryKey: ['ai-runs', r.revision] }); dispatchEvent(new Event('rw-open-ai')) }}>{r.title}</a>
        <button onClick={() => cancel(r.id)} aria-label={`Cancel the review of ${r.title}`}>Cancel</button>
        <span className="hint">{r.project} !{r.iid} · {r.version ? `Version ${r.version}` : 'Version'} ({short(r.head_sha)}) · {r.name}</span>
        <span className={r.status}>{r.status === 'waiting' ? `Waiting · ${ordinal(r.place!)} in line for ${r.name}` : r.parts ? `Running · part ${Math.max(1, r.part)} of ${r.parts}` : 'Running · preparing…'}<span className="hint"> · asked {ago(r.created_at, now)}</span></span>
      </li>)}</ul>
      {!!error && <Failure error={error} />}
      <button onClick={() => dialog.current?.close()}>Close</button></dialog>}
  </>
}

/** A finding's text, cut to its first lines when long. Measured, since how many lines it takes depends on the panel's width. */
function Body({ text }: { text: string }) {
  const box = useRef<HTMLDivElement>(null), [long, setLong] = useState(false), [open, setOpen] = useState(false)
  useLayoutEffect(() => {
    const b = box.current!, measure = () => { if (!open) setLong(b.scrollHeight > b.clientHeight + 1) }, watch = new ResizeObserver(measure)
    measure(); watch.observe(b); return () => watch.disconnect()
  }, [text, open])
  return <>
    <div ref={box} className={'finding-body' + (open ? '' : ' cut') + (long && !open ? ' faded' : '')}><Markdown text={text} /></div>
    {long && <button className="link more" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Show less' : 'Show more'}</button>}
  </>
}

/** Reviews of this version by a model. Each is kept. One is asked only when the button is pressed, and what it says stays here until you make a draft of it. */
export function AiReview({ rev, jump }: { rev: Revision; jump: (path: string, at: { side: 'new'; line: number }) => void }) {
  const client = useQueryClient(), [chosen, setChosen] = useState(''), [picked, setPicked] = useState<number | null>(null), [error, setError] = useState<unknown>(null), [handled, setHandled] = useState(false)
  const models = useQuery({ queryKey: ['ai-models'], queryFn: () => get<{ models: Model[] }>('/ai/models') })
  const runs = useQuery({ queryKey: ['ai-runs', rev.id], queryFn: () => get<{ runs: RunBrief[] }>(`/revisions/${rev.id}/ai/runs`) })
  const shown = picked ?? runs.data?.runs[0]?.id ?? null
  const run = useQuery({ queryKey: ['ai-run', shown], enabled: shown !== null, queryFn: () => get<FullRun>(`/ai/runs/${shown}`),
    refetchInterval: q => q.state.data && ACTIVE.includes(q.state.data.status) ? 1000 : false })
  const r = run.data, active = !!r && ACTIVE.includes(r.status)
  const [wasActive, setWasActive] = useState(false)
  if (active !== wasActive) { setWasActive(active); if (!active) client.invalidateQueries({ queryKey: ['ai-runs', rev.id] }); client.invalidateQueries({ queryKey: ['ai-queue'] }) }
  useEffect(() => { const f = () => setPicked(null); addEventListener('rw-open-ai', f); return () => removeEventListener('rw-open-ai', f) }, [])  // from the list of reviews: show the one going on
  const [now, setNow] = useState(Date.now)
  useEffect(() => { if (!active) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t) }, [active])  // the time waited goes on while nothing arrives
  const usable = (models.data?.models ?? []).filter(m => m.key), model = usable.find(m => m.name === chosen) ?? usable.find(m => m.default) ?? usable[0]
  const ask = async () => {
    setError(null)
    try { const started = await api<FullRun>('POST', `/revisions/${rev.id}/ai/runs`, { name: model!.name }); client.setQueryData(['ai-run', started.id], started); setPicked(started.id); client.invalidateQueries({ queryKey: ['ai-runs', rev.id] }) } catch (e) { setError(e) }
  }
  const cancel = async () => { setError(null); try { await api('POST', `/ai/runs/${r!.id}/cancel`) } catch (e) { setError(e) } client.invalidateQueries({ queryKey: ['ai-run', r!.id] }) }
  const act = async (f: Finding, what: 'draft' | 'dismiss') => {
    setError(null)
    try { await api('POST', `/ai/findings/${f.id}/${what}`) } catch (e) { setError(e) }
    client.invalidateQueries({ queryKey: ['ai-run', shown] }); client.invalidateQueries({ queryKey: ['ai-runs', rev.id] }); client.invalidateQueries({ queryKey: ['drafts'] })
  }
  if (models.error || runs.error) return <div className="scroll list"><Failure error={models.error ?? runs.error} /></div>
  if (!models.data || !runs.data) return <div className="scroll list"><Busy>Loading…</Busy></div>
  const all = runs.data.runs, open = r?.findings.filter(f => f.state === 'open') ?? [], done = r?.findings.filter(f => f.state !== 'open') ?? []
  // grouped by file in the order of the Changes tab, then High first and by line; a file not among the changes, or none, comes last
  const order = new Map(inTreeOrder(rev.files).map((f, i) => [f.path, i])), at = (p: string) => p ? order.get(p) ?? order.size : order.size + 1, groups: [string, Finding[]][] = []
  for (const f of [...open].sort((a, b) => at(a.path) - at(b.path) || a.path.localeCompare(b.path) || RANK[a.severity] - RANK[b.severity] || (a.line ?? 1e9) - (b.line ?? 1e9) || a.id - b.id)) {
    const g = groups.at(-1); if (g?.[0] === f.path) g[1].push(f); else groups.push([f.path, [f]])
  }
  const missing = r?.coverage.filter(c => c.state !== 'reviewed') ?? [], reviewed = r ? r.coverage.length - missing.length : 0
  const part = r?.tasks.find(t => t.status === 'RUNNING'), waited = part?.started_at ? Math.max(0, Math.floor((now - Date.parse(part.started_at)) / 1000)) : 0
  const doing = !part ? '' : part.received ? `receiving the answer… ${part.received.toLocaleString()} characters` : part.thinking ? `thinking… ${part.thinking.toLocaleString()} characters` : 'waiting for the model…'
  return <div className="scroll list">
    {!model ? <p className="hint">Add a model and its key in <a href="#/settings/ai">Settings</a> first.</p> : <>
      <div className="listbar">{usable.length > 1 && <select aria-label="Model" value={model.name} onChange={e => setChosen(e.target.value)}>{usable.map(m => <option key={m.name}>{m.name}</option>)}</select>}
        <button className={all.length ? '' : 'primary'} onClick={ask} disabled={active}>{all.length ? 'Review again' : 'Review this version'}</button></div>
      <p className="hint">Sends the changed lines of this version to <b>{model.model}</b> at {model.address}. Nothing is posted to GitLab.</p></>}
    {!!error && <Failure error={error} />}
    {all.length > 1 && <label className="runs">Review <select aria-label="Which review" value={shown ?? ''} onChange={e => setPicked(+e.target.value)}>
      {all.map((x, i) => <option key={x.id} value={x.id}>{i === 0 ? 'Latest' : `#${all.length - i}`} · {LABEL[x.status]} · {x.name} · {when(x.created_at)}</option>)}</select></label>}
    {run.error && <Failure error={run.error} />}
    {r && <>
      <p className="hint" role="status">{LABEL[r.status]}{active && part ? ` part ${part.seq} of ${r.tasks.length}, ${doing} · ${waited < 60 ? `${waited} s` : `${Math.floor(waited / 60)} min`}${r.budget.time_limit ? ` of ${r.budget.time_limit} min` : ''}` : active ? '…' : ''}
        {' '}· {r.name} ({r.model}) · {when(r.created_at)}{r.usage.input !== null && !active ? ` · ${r.usage.input.toLocaleString()} + ${(r.usage.output ?? 0).toLocaleString()} tokens` : ''}</p>
      {active && <div className="buttons"><button onClick={cancel}>Cancel</button></div>}
      {r.error && <p className={r.status === 'PARTIAL' ? 'notice' : 'notice bad'}>{r.error}</p>}
      {!active && r.summary && <article className="card"><Markdown text={r.summary} /></article>}
      {!!r.tasks.length && <Parts key={r.id} tasks={r.tasks} active={active} now={now} limit={r.budget.time_limit} doing={doing} />}
      {!!r.coverage.length && <details className="coverage"><summary>{active ? `${reviewed} of ${r.coverage.length} changed files are in this review.` : reviewed === r.coverage.length ? `All ${reviewed} changed files were reviewed.` : `${reviewed} of ${r.coverage.length} changed files were reviewed.`}</summary>
        <ul>{missing.map(c => <li key={c.path}><span className="mono">{c.path}</span>: {c.state === 'partly' ? 'partly reviewed. ' : 'not reviewed. '}{c.reason}</li>)}</ul></details>}
      {!active && ['COMPLETED', 'PARTIAL'].includes(r.status) && !r.findings.length && <p className="hint">It reported no problems.</p>}
      {groups.map(([path, fs]) => <section key={path} className="file-group" aria-label={path || 'No file'}>
        <h3><span className="path mono" title={path}>{path || 'No file'}</span><span className="hint">{fs.length}</span></h3>
        {fs.map(f => <article key={f.id} className="card finding" aria-label={f.title || 'Finding'}>
          <header><span className={'sev ' + f.severity}>{SEVERITY[f.severity]}</span>{f.category && <span className="hint">{f.category}</span>}
            {!!f.inline && <span className="place"><button className="spot mono" title={`${f.path}:${f.line}`} aria-label={`${f.path.split('/').pop()}:${f.line}`} onClick={() => jump(f.path, { side: 'new', line: f.line! })}><span>{f.path.split('/').pop()}</span>:{f.line}</button></span>}</header>
          {f.title && <p className="finding-title">{f.title}</p>}
          {!f.inline && <p className="hint"><span className="mono" title={f.path}>{f.path.split('/').pop()}{f.line ? ':' + f.line : ''}</span> {f.shown === 0 ? 'is not a line it was shown' : 'cannot be matched to a line here'}</p>}
          <Body text={f.body} />
          <div className="buttons"><button className="quiet strong" onClick={() => act(f, 'draft')}>{f.inline ? 'Make a draft' : 'Make a general draft'}</button><button className="quiet" onClick={() => act(f, 'dismiss')}>Dismiss</button><button className="quiet" title="Attach this finding to a question in the Chat tab" onClick={() => askAbout(rev, { kind: 'finding', finding: f.id })}>Ask about this</button></div></article>)}
      </section>)}
      {!!done.length && <><button className="link" aria-expanded={handled} onClick={() => setHandled(!handled)}>{handled ? 'Hide' : 'Show'} {done.length} handled</button>
        {handled && done.map(f => <p key={f.id} className="hint"><span className="mono">{f.path.split('/').pop()}{f.line ? ':' + f.line : ''}</span> {f.title || f.body.slice(0, 80)} — {f.state === 'drafted' ? 'made a draft' : 'dismissed'}</p>)}</>}
    </>}
  </div>
}
