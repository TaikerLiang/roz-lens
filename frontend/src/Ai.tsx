import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { api, get, type Revision } from './api'
import { Markdown } from './Markdown'
import { Busy, Failure, when } from './ui'

interface Model { name: string; address: string; model: string; key: boolean; default: boolean }
interface Tested { reply: string; model: string | null; ms: number }
const blank = { name: '', address: '', model: '', key: '', remember: true, known: false }

/** The models that can be asked, each an OpenAI-compatible address with its own key. */
export function AiModels() {
  const client = useQueryClient(), list = useQuery({ queryKey: ['ai-models'], queryFn: () => get<{ can_remember: boolean; models: Model[] }>('/ai/models') })
  const [form, setForm] = useState<typeof blank | null>(null), [error, setError] = useState<unknown>(null), [busy, setBusy] = useState(''), [tested, setTested] = useState<Record<string, Tested | { error: unknown }>>({})
  const run = async (what: string, f: () => Promise<unknown>) => { setBusy(what); setError(null); try { await f(); await client.invalidateQueries({ queryKey: ['ai-models'] }) } catch (e) { setError(e) } finally { setBusy('') } }
  const submit = (e: FormEvent) => {
    e.preventDefault(); const f = form!
    run('save', async () => { await api('PUT', `/ai/models/${encodeURIComponent(f.name.trim())}`, { address: f.address.trim(), model: f.model.trim(), key: f.key.trim(), remember: f.remember }); setTested(t => ({ ...t, [f.name.trim()]: undefined! })); setForm(null) })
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
      <div className="inline"><b>{m.name}</b>{m.default && <span className="tag">Default</span>}<span className="grow" /><span className="hint">{m.key ? 'Key saved' : 'No key'}</span></div>
      <div className="hint mono">{m.model} at {m.address}</div>
      <div className="buttons"><button disabled={!!busy || !m.key} onClick={() => test(m.name)}>{busy === 'test' + m.name ? 'Asking…' : 'Test'}</button><button disabled={!!busy} onClick={() => { setError(null); setForm({ ...blank, name: m.name, address: m.address, model: m.model, known: true, remember: list.data.can_remember }) }}>Edit</button>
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
      <label htmlFor="ai-key">API key</label>
      <input id="ai-key" type="password" value={form.key} onChange={e => set({ key: e.target.value })} autoComplete="off" placeholder={form.known ? 'Leave empty to keep the current one' : ''} />
      {form.known && <p className="hint">If you change the address, enter the key again: a saved key is never sent to a new address.</p>}
      {list.data.can_remember
        ? <label className="check"><input type="checkbox" checked={form.remember} onChange={e => set({ remember: e.target.checked })} /> Remember the key in this computer’s secure credential store</label>
        : <p className="hint">No secure credential store is available, so you will enter the key each time Review Workbench starts.</p>}
      <div className="buttons"><button className="primary" disabled={!!busy}>{busy === 'save' ? 'Saving…' : 'Save'}</button><button type="button" onClick={() => { setForm(null); setError(null) }}>Cancel</button></div>
    </form> : <div className="buttons"><button disabled={list.data.models.length >= 20} onClick={() => { setError(null); setForm({ ...blank, remember: list.data.can_remember }) }}>Add a model</button></div>}
    {!!error && <Failure error={error} />}
  </section>
}

interface Finding { id: number; path: string; line: number | null; inline: number; severity: 'high' | 'medium' | 'low'; title: string; body: string; state: 'open' | 'drafted' | 'dismissed' }
interface AiReviewed { name: string; at: string; summary: string; left_out: string[]; findings: Finding[] }

/** A review of this version by a model. It is asked only when the button is pressed, and what it says stays here until you make a draft of it. */
export function AiReview({ rev, jump }: { rev: Revision; jump: (path: string, at: { side: 'new'; line: number }) => void }) {
  const client = useQueryClient(), key = ['ai-review', rev.id]
  const models = useQuery({ queryKey: ['ai-models'], queryFn: () => get<{ models: Model[] }>('/ai/models') }), review = useQuery({ queryKey: key, queryFn: () => get<{ review: AiReviewed | null }>(`/revisions/${rev.id}/ai/review`) })
  const [chosen, setChosen] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState<unknown>(null), [closed, setClosed] = useState(false)
  const usable = (models.data?.models ?? []).filter(m => m.key), model = usable.find(m => m.name === chosen) ?? usable.find(m => m.default) ?? usable[0], r = review.data?.review
  const ask = async () => { setBusy(true); setError(null); try { client.setQueryData(key, await api('POST', `/revisions/${rev.id}/ai/review`, { name: model!.name })) } catch (e) { setError(e) } finally { setBusy(false) } }
  const act = async (f: Finding, what: 'draft' | 'dismiss') => {
    setError(null)
    try { await api('POST', `/ai/findings/${f.id}/${what}`) } catch (e) { setError(e) }
    client.invalidateQueries({ queryKey: key }); client.invalidateQueries({ queryKey: ['drafts'] })
  }
  if (models.error || review.error) return <div className="scroll list"><Failure error={models.error ?? review.error} /></div>
  if (!models.data || !review.data) return <div className="scroll list"><Busy>Loading…</Busy></div>
  const open = r?.findings.filter(f => f.state === 'open') ?? [], done = r?.findings.filter(f => f.state !== 'open') ?? []
  return <div className="scroll list">
    {!model ? <p className="hint">Add a model and its key in <a href="#/settings/ai">Settings</a> first.</p> : <>
      <div className="listbar">{usable.length > 1 && <select aria-label="Model" value={model.name} onChange={e => setChosen(e.target.value)} disabled={busy}>{usable.map(m => <option key={m.name}>{m.name}</option>)}</select>}
        <button className={r ? '' : 'primary'} onClick={ask} disabled={busy}>{busy ? 'Reviewing…' : r ? 'Review again' : 'Review this version'}</button></div>
      <p className="hint">{busy ? 'Waiting for the model. This can take a minute or two.' : <>Sends the changed lines of this version to <b>{model.model}</b> at {model.address}. Nothing is posted to GitLab.</>}</p></>}
    {!!error && <Failure error={error} />}
    {r && <>
      <p className="hint">Reviewed by {r.name}, {when(r.at)}</p>
      {r.summary && <article className="card"><Markdown text={r.summary} /></article>}
      {!!r.left_out.length && <p className="notice">Not sent, because they are too large or not text: {r.left_out.join(', ')}</p>}
      {!r.findings.length && <p className="hint">It reported no problems.</p>}
      {open.map(f => <div key={f.id}>
        {f.inline ? <button className="where mono" title={f.path} onClick={() => jump(f.path, { side: 'new', line: f.line! })}>{f.path.split('/').pop()}:{f.line}</button>
          : <p className="where hint"><span className="mono" title={f.path}>{f.path.split('/').pop()}{f.line ? ':' + f.line : ''}</span> cannot be matched to a line here</p>}
        <article className="card finding" aria-label={f.title || 'Finding'}><header><span className={'tag ' + f.severity}>{f.severity}</span> <b>{f.title}</b></header><Markdown text={f.body} />
          <div className="buttons"><button onClick={() => act(f, 'draft')}>{f.inline ? 'Make a draft' : 'Make a general draft'}</button><button onClick={() => act(f, 'dismiss')}>Dismiss</button></div></article></div>)}
      {!!done.length && <><button className="link" aria-expanded={closed} onClick={() => setClosed(!closed)}>{closed ? 'Hide' : 'Show'} {done.length} handled</button>
        {closed && done.map(f => <p key={f.id} className="hint"><span className="mono">{f.path.split('/').pop()}{f.line ? ':' + f.line : ''}</span> {f.title || f.body.slice(0, 80)} — {f.state === 'drafted' ? 'made a draft' : 'dismissed'}</p>)}</>}
    </>}
  </div>
}
