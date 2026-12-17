import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { api, get, session, type Preferences, type Status } from './api'
import { Home } from './Home'
import { Setup } from './Setup'
import { Busy, Failure, useHash } from './ui'
import { Workbench } from './Workbench'

export function App() {
  const client = useQueryClient()
  const auth = useQuery({ queryKey: ['session'], queryFn: async () => { const s = await get<{ csrf: string | null }>('/session'); session.set(s.csrf); return s } })
  useEffect(() => session.whenEnded(() => { session.set(null); client.setQueryData(['session'], { csrf: null }) }), [client])
  if (auth.error) return <main className="gate"><Failure error={auth.error} retry={() => auth.refetch()} /></main>
  if (!auth.data) return null
  return auth.data.csrf ? <Main /> : <SignIn done={() => { client.clear(); auth.refetch() }} />
}

function SignIn({ done }: { done: () => void }) {
  const [code, setCode] = useState(''), [error, setError] = useState<unknown>(null)
  const submit = async (e: FormEvent) => { e.preventDefault(); try { await api('POST', '/session', { code }); done() } catch (x) { setError(x) } }
  return <main className="gate">
    <h1>Review Workbench</h1>
    <form onSubmit={submit}>
      <label htmlFor="code">Access code</label>
      <input id="code" className="code" value={code} onChange={e => setCode(e.target.value)} autoFocus autoComplete="off" spellCheck={false} placeholder="XXXX-XXXX" aria-describedby="code-help" />
      <p id="code-help" className="hint">Copy it from the terminal where you started Review Workbench.</p>
      {!!error && <Failure error={error} />}
      <button className="primary" disabled={!code.trim()}>Continue</button>
    </form>
  </main>
}

function Main() {
  const hash = useHash(), client = useQueryClient()
  const status = useQuery({ queryKey: ['status'], queryFn: () => get<Status>('/status') })
  const prefs = useQuery({ queryKey: ['preferences'], queryFn: () => get<Preferences>('/preferences') })
  const theme = prefs.data?.theme
  useEffect(() => { if (theme === 'system') delete document.documentElement.dataset.theme; else if (theme) document.documentElement.dataset.theme = theme }, [theme])
  const save = (p: Partial<Preferences>) => { const next = { ...client.getQueryData<Preferences>(['preferences'])!, ...p }; client.setQueryData(['preferences'], next); api('PUT', '/preferences', next).catch(() => {}) }
  if (status.error || prefs.error) return <main className="gate"><Failure error={status.error ?? prefs.error} retry={() => { status.refetch(); prefs.refetch() }} /></main>
  if (!status.data || !prefs.data) return <Busy>Loading…</Busy>
  if (!status.data.url || !status.data.token || hash === '#/settings') return <Setup status={status.data} done={() => { location.hash = '#/'; status.refetch() }} />
  const m = hash.match(/^#\/r\/(\d+)$/)
  return m ? <Workbench key={m[1]} id={+m[1]} prefs={prefs.data} save={save} demo={status.data.demo} /> : <Home status={status.data} />
}
