import { useState, type FormEvent } from 'react'
import { AiModels } from './Ai'
import { api, type Status } from './api'
import { Brand, Failure } from './ui'

/** The GitLab connection. `first` is the first run, before anything else can be used. */
function GitLab({ status, first, saved }: { status: Status; first: boolean; saved: () => void }) {
  const [url, setUrl] = useState(status.url ?? ''), [ssh, setSsh] = useState(status.url && status.ssh_host !== new URL(status.url).hostname ? status.ssh_host ?? '' : ''), [token, setToken] = useState(''), [remember, setRemember] = useState(status.can_remember)
  const [error, setError] = useState<unknown>(null), [busy, setBusy] = useState(false), [done, setDone] = useState('')
  const run = async (f: () => Promise<unknown>, then: string) => { setBusy(true); setError(null); setDone(''); try { await f(); setToken(''); setDone(then); saved() } catch (x) { setError(x) } finally { setBusy(false) } }
  const submit = (e: FormEvent) => { e.preventDefault(); run(async () => { await api('PUT', '/gitlab', { url, ssh_host: ssh }); if (token) await api('PUT', '/token', { token: token.trim(), remember }) }, 'Saved.') }
  if (status.demo) return <p>You are using demo data, so there is no GitLab connection to set up.</p>
  return <form onSubmit={submit}>
    <label htmlFor="url">GitLab address</label>
    <input id="url" value={url} onChange={e => setUrl(e.target.value)} placeholder="https://gitlab.example.com" required />
    <label htmlFor="ssh">SSH host <span className="hint">only if different</span></label>
    <input id="ssh" value={ssh} onChange={e => setSsh(e.target.value)} />
    <label htmlFor="token">Access token</label>
    <input id="token" type="password" value={token} onChange={e => setToken(e.target.value)} autoComplete="off" required={!status.token} placeholder={status.token ? 'Leave empty to keep the current one' : ''} />
    <p className="hint">It needs the <code>read_api</code> scope. To comment, reply and resolve from here it needs <code>api</code> instead. Nothing is sent to GitLab until you press a button for it.</p>
    {status.can_remember
      ? <label className="check"><input type="checkbox" checked={remember} onChange={e => setRemember(e.target.checked)} /> Remember it in this computer’s secure credential store</label>
      : <p className="hint">No secure credential store is available, so you will enter the token each time Roz Lens starts.</p>}
    {!!error && <Failure error={error} />}
    <div className="buttons"><button className="primary" disabled={busy}>{busy ? 'Checking…' : first ? 'Connect' : 'Save'}</button>
      {status.token && <button type="button" disabled={busy} onClick={() => run(() => api('DELETE', '/token'), '')}>Forget token</button>}{done && <span className="hint" role="status">{done}</span>}</div>
  </form>
}

export function Setup({ status, hash, changed }: { status: Status; hash: string; changed: () => void }) {
  if (!status.demo && !(status.url && status.token)) return <main className="gate"><Brand large /><h1>Connect to GitLab</h1><GitLab status={status} first saved={changed} /></main>
  const ai = hash === '#/settings/ai'
  return <main className="gate settings">
    <Brand />
    <a href="#/">← Back to merge requests</a>
    <h1>Settings</h1>
    <div className="tabs" role="tablist" aria-label="Settings"><a role="tab" aria-selected={!ai} href="#/settings">GitLab</a><a role="tab" aria-selected={ai} href="#/settings/ai">AI models</a></div>
    {ai ? <AiModels /> : <GitLab status={status} first={false} saved={changed} />}
  </main>
}
