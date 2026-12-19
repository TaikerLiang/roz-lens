import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, get, session, type Preferences, type Status } from './api'
import { Home } from './Home'
import { Setup } from './Setup'
import { Busy, Failure, useHash } from './ui'
import { Workbench } from './Workbench'

export function App() {
  const client = useQueryClient()
  const auth = useQuery({ queryKey: ['session'], queryFn: async () => { const s = await get<{ csrf: string | null }>('/session'); session.set(s.csrf); return s } })
  useEffect(() => session.whenEnded(() => { session.set(null); client.setQueryData(['session'], { csrf: null }) }), [client])
  const entered = useRef(false)
  if (auth.data?.csrf) entered.current = true
  if (auth.error && !entered.current) return <main className="gate"><Failure error={auth.error} retry={() => auth.refetch()} /></main>
  if (!auth.data) return null
  // After a restart of the server the page stays as it is, so nothing that was being written is lost.
  return <>{entered.current && <Main />}{!auth.data.csrf && <SignIn again={entered.current} done={async () => { await auth.refetch(); client.invalidateQueries(); dispatchEvent(new Event('rw-signed-in')) }} />}</>
}

function SignIn({ done, again }: { done: () => void; again: boolean }) {
  const [code, setCode] = useState(''), [error, setError] = useState<unknown>(null)
  const submit = async (e: FormEvent) => { e.preventDefault(); try { await api('POST', '/session', { code }); done() } catch (x) { setError(x) } }
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => { dialog.current?.showModal() }, [])
  const body = <>
    <h1>{again ? 'Sign in again' : 'Review Workbench'}</h1>
    {again && <p>Review Workbench was restarted. Your page is still here, and unsaved text is saved once you continue.</p>}
    <form onSubmit={submit}>
      <label htmlFor="code">Access code</label>
      <input id="code" className="code" value={code} onChange={e => setCode(e.target.value)} autoFocus autoComplete="off" spellCheck={false} placeholder="XXXX-XXXX" aria-describedby="code-help" />
      <p id="code-help" className="hint">Copy it from the terminal where you started Review Workbench.</p>
      {!!error && <Failure error={error} />}
      <button className="primary" disabled={!code.trim()}>Continue</button>
    </form>
  </>
  return again ? <dialog ref={dialog} className="signin" aria-label="Sign in again" onCancel={e => e.preventDefault()}><div className="gate">{body}</div></dialog> : <main className="gate">{body}</main>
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
  if ((!status.data.demo && (!status.data.url || !status.data.token)) || hash.startsWith('#/settings')) return <Setup status={status.data} hash={hash} changed={() => { client.removeQueries({ type: 'inactive' }); client.invalidateQueries() }} />
  const m = hash.match(/^#\/r\/(\d+)$/)
  return m ? <Workbench key={m[1]} id={+m[1]} prefs={prefs.data} save={save} demo={status.data.demo} /> : <Home status={status.data} />
}
