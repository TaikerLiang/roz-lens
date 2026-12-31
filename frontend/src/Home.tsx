import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, get, type MrItem, type Status } from './api'
import { ReviewQueue } from './Ai'
import { Brand, Busy, Failure, moveFocus, when } from './ui'

type Repo = { id: number; project: string }
export function Home({ status }: { status: Status }) {
  const client = useQueryClient(), [url, setUrl] = useState(''), [picked, setPicked] = useState<number | null>(null), [adding, setAdding] = useState('')
  const repos = useQuery({ queryKey: ['repositories'], queryFn: () => get<Repo[]>('/repositories') })
  const recent = useQuery({ queryKey: ['recent'], queryFn: () => get<{ project: string; iid: number; revision: number; title: string }[]>('/recent'), staleTime: 0 })
  const open = useMutation({ mutationFn: (what: { url: string } | { project: string; iid: number }) => api<{ revision: number }>('POST', '/open', what), onSuccess: r => { client.removeQueries({ queryKey: ['revision', r.revision] }); location.hash = `#/r/${r.revision}` } })
  const add = useMutation({ mutationFn: () => api<Repo[]>('POST', '/repositories', { project: adding }), onSuccess: list => { client.setQueryData(['repositories'], list); setPicked(list.find(r => r.project === adding.trim())?.id ?? null); setAdding('') } })
  const remove = useMutation({ mutationFn: (id: number) => api('DELETE', `/repositories/${id}`), onSuccess: () => { setPicked(null); repos.refetch() } })
  const current = repos.data?.find(r => r.id === picked) ?? repos.data?.[0]
  return <div className="home">
    <header className="bar"><Brand />{status.demo && <span className="tag">Demo data</span>}<span className="grow" /><ReviewQueue /><span className="hint">{status.url}</span><a href="#/settings">Settings</a></header>
    <main>
      <form className="opener" onSubmit={e => { e.preventDefault(); open.mutate({ url }) }}>
        <label htmlFor="mr-url">Open a merge request</label>
        <div><input id="mr-url" value={url} onChange={e => setUrl(e.target.value)} autoFocus placeholder={`${status.url}/group/project/-/merge_requests/123`} /><button className="primary" disabled={!url.trim() || open.isPending}>Open</button></div>
        {open.isPending && <Busy>Opening. The first time, this downloads the repository over SSH and can take a while.</Busy>}
        {open.error && <Failure error={open.error} />}
      </form>
      {!!recent.data?.length && <section><h2>Recent</h2><ul className="cards" onKeyDown={moveFocus}>{recent.data.map(r => <li key={r.project + r.iid}><button data-row onClick={() => open.mutate(r)} disabled={open.isPending}><b>{r.title}</b><span className="hint">{r.project} !{r.iid}</span></button></li>)}</ul></section>}
      <div className="browse">
        <section><h2>Repositories</h2>
          <ul className="repos">{repos.data?.map(r => <li key={r.id} className={r.id === current?.id ? 'selected' : ''}><button aria-current={r.id === current?.id} onClick={() => setPicked(r.id)}>{r.project}</button><button className="quiet" aria-label={`Remove ${r.project} from this list`} title="Remove from this list" onClick={() => remove.mutate(r.id)}>×</button></li>)}</ul>
          <form onSubmit={e => { e.preventDefault(); add.mutate() }}><label htmlFor="add-repo" className="hint">Add by path</label><div className="inline"><input id="add-repo" value={adding} onChange={e => setAdding(e.target.value)} placeholder="group/project" /><button disabled={!adding.trim() || add.isPending}>Add</button></div></form>
          {(add.error ?? repos.error) && <Failure error={add.error ?? repos.error} />}
        </section>
        <section>{current ? <MergeRequests key={current.id} repo={current} open={iid => open.mutate({ project: current.project, iid })} busy={open.isPending} /> : <p className="hint">Add a repository to see its merge requests.</p>}</section>
      </div>
    </main>
  </div>
}

function MergeRequests({ repo, open, busy }: { repo: Repo; open: (iid: number) => void; busy: boolean }) {
  const [state, setState] = useState('opened')
  const list = useInfiniteQuery({ queryKey: ['mrs', repo.id, state], initialPageParam: 1, queryFn: ({ pageParam }) => get<{ items: MrItem[]; next: number | null }>(`/repositories/${repo.id}/merge-requests?state=${state}&page=${pageParam}`), getNextPageParam: p => p.next ?? undefined, staleTime: 0 })
  const items = list.data?.pages.flatMap(p => p.items) ?? []
  return <>
    <div className="heading"><h2>Merge requests</h2><select aria-label="Show" value={state} onChange={e => setState(e.target.value)}><option value="opened">Open</option><option value="merged">Merged</option><option value="closed">Closed</option><option value="all">All</option></select></div>
    {list.error && <Failure error={list.error} retry={() => list.refetch()} />}
    {list.isPending && <Busy>Loading merge requests…</Busy>}
    {list.isSuccess && !items.length && <p className="hint">No merge requests here.</p>}
    <ul className="cards" onKeyDown={moveFocus}>{items.map(m => <li key={m.iid}><button data-row onClick={() => open(m.iid)} disabled={busy}><b>{m.draft && <span className="tag">Draft</span>} {m.title}</b><span className="hint">!{m.iid} by {m.author.name}, updated {when(m.updated_at)}</span><span className="hint mono">{m.source_branch} → {m.target_branch}</span></button></li>)}</ul>
    {list.hasNextPage && <button onClick={() => list.fetchNextPage()} disabled={list.isFetchingNextPage}>Show more</button>}
  </>
}
