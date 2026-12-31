import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { api, ApiError, get, session, type Preferences, type Status } from './api'
import { Home } from './Home'
import { Setup } from './Setup'
import { Brand, Busy, Failure, useHash } from './ui'
import { Workbench } from './Workbench'

export function App() {
  const client = useQueryClient()
  const auth = useQuery({ queryKey: ['session'], queryFn: signIn })
  const { refetch } = auth
  useEffect(() => {
    let renewing = false
    // The server was restarted. The page stays as it is, so nothing that was being written is lost: unsaved text is saved once the session is
    // renewed. The refused request is not repeated, because the restarted server may hold other data, such as the demo's.
    session.whenEnded(async () => {
      if (renewing) return
      renewing = true
      try { if ((await refetch()).isSuccess) { client.invalidateQueries({ predicate: q => q.queryKey[0] !== 'session' }); dispatchEvent(new Event('rw-signed-in')) } } finally { renewing = false }
    })
  }, [client, refetch])
  if (auth.data) return <Main />
  return auth.error ? <main className="gate"><Brand large /><Failure error={auth.error} retry={() => refetch()} /></main> : null
}

/** Starts a session for this page, or finds the one it has. */
async function signIn() {
  let s = await get<{ csrf: string | null }>('/session')
  if (!s.csrf) { await api('POST', '/session'); s = await get('/session') }
  if (!s.csrf) throw new ApiError(0, 'cookies', 'Roz Lens needs a cookie to work. Allow cookies for 127.0.0.1, then try again.')
  session.set(s.csrf)
  return s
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
  const m = hash.match(/^#\/r\/(\d+)(\/ai)?$/)  // /ai: with the AI tab open, as the list of reviews links to it
  return m ? <Workbench key={m[1]} id={+m[1]} prefs={prefs.data} save={save} demo={status.data.demo} ai={!!m[2]} /> : <Home status={status.data} />
}
