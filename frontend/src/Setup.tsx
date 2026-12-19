import { useState, type FormEvent } from 'react'
import { AiModels } from './Ai'
import { api, type Status } from './api'
import { Failure } from './ui'

export function Setup({ status, done }: { status: Status; done: () => void }) {
  const [url, setUrl] = useState(status.url ?? ''), [ssh, setSsh] = useState(status.url && status.ssh_host !== new URL(status.url).hostname ? status.ssh_host ?? '' : ''), [token, setToken] = useState(''), [remember, setRemember] = useState(status.can_remember)
  const [error, setError] = useState<unknown>(null), [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setError(null)
    try { await api('PUT', '/gitlab', { url, ssh_host: ssh }); if (token) await api('PUT', '/token', { token: token.trim(), remember }); setToken(''); done() } catch (x) { setError(x) } finally { setBusy(false) }
  }
  if (status.demo) return <main className="gate"><h1>Settings</h1><p>You are using demo data, so there is no GitLab connection to set up.</p><button className="primary" onClick={done}>Back</button><AiModels /></main>
  return <main className="gate">
    <h1>Connect to GitLab</h1>
    <form onSubmit={submit}>
      <label htmlFor="url">GitLab address</label>
      <input id="url" value={url} onChange={e => setUrl(e.target.value)} placeholder="https://gitlab.example.com" required />
      <label htmlFor="ssh">SSH host <span className="hint">only if different</span></label>
      <input id="ssh" value={ssh} onChange={e => setSsh(e.target.value)} />
      <label htmlFor="token">Access token</label>
      <input id="token" type="password" value={token} onChange={e => setToken(e.target.value)} autoComplete="off" required={!status.token} placeholder={status.token ? 'Leave empty to keep the current one' : ''} />
      <p className="hint">It needs the <code>read_api</code> scope. To comment, reply and resolve from here it needs <code>api</code> instead. Nothing is sent to GitLab until you press a button for it.</p>
      {status.can_remember
        ? <label className="check"><input type="checkbox" checked={remember} onChange={e => setRemember(e.target.checked)} /> Remember it in this computer’s secure credential store</label>
        : <p className="hint">No secure credential store is available, so you will enter the token each time Review Workbench starts.</p>}
      {!!error && <Failure error={error} />}
      <div className="buttons"><button className="primary" disabled={busy}>{busy ? 'Checking…' : 'Connect'}</button>{status.token && <><button type="button" onClick={done}>Cancel</button><button type="button" onClick={async () => { await api('DELETE', '/token'); done() }}>Forget token</button></>}</div>
    </form>
    {status.token && <AiModels />}
  </main>
}
