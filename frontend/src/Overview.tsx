import { useQuery } from '@tanstack/react-query'
import { get, type Pipelines, type Revision } from './api'
import { Markdown } from './Markdown'
import { Busy, Failure, short, when } from './ui'

const STATUS: Record<string, string> = { success: 'Passed', failed: 'Failed', running: 'Running', pending: 'Waiting', canceled: 'Cancelled', skipped: 'Skipped', manual: 'Manual', created: 'Not started' }
const Badge = ({ status }: { status: string }) => <span className={'badge ' + status}>{STATUS[status] ?? status}</span>

export function Overview({ rev, showCommit }: { rev: Revision; showCommit: (sha: string) => void }) {
  const p = useQuery({ queryKey: ['pipelines', rev.id], queryFn: () => get<Pipelines>(`/revisions/${rev.id}/pipelines`), staleTime: 30_000 }), { mr } = rev, stages = [...new Set(p.data?.jobs?.map(j => j.stage))]
  return <div className="overview">
    <h1>{mr.title}</h1>
    <p>{mr.draft && <span className="tag">Draft</span>} <span className="hint">!{mr.iid}, {mr.state}, by {mr.author.name}{mr.fork && ', from a fork'}. Updated {when(mr.updated_at)}.</span> <a href={mr.web_url} target="_blank" rel="noopener noreferrer">Open in GitLab</a></p>
    <p className="mono">{mr.source_branch} → {mr.target_branch}</p>
    {!!mr.labels.length && <p className="labels">{mr.labels.map(l => <span key={l}>{l}</span>)}</p>}
    {rev.listed_by_gitlab !== rev.files.length && <p className="notice">GitLab lists {rev.listed_by_gitlab} changed files, but Git finds {rev.files.length}. The file list here comes from Git.</p>}
    {mr.description ? <Markdown text={mr.description} /> : <p className="hint">No description.</p>}
    <h2>Pipeline</h2>
    {p.error && <Failure error={p.error} retry={() => p.refetch()} />}{p.isPending && <Busy>Loading the pipeline…</Busy>}
    {p.data && !p.data.pipeline && <p className="hint">This merge request has no pipeline.</p>}
    {p.data?.pipeline && <><p><Badge status={p.data.pipeline.status} /> <a href={p.data.pipeline.web_url} target="_blank" rel="noopener noreferrer">Pipeline {p.data.pipeline.id}</a> <span className="hint">{p.data.for_this_revision ? 'for this version' : p.data.merge_result ? 'for a test merge into the target branch' : `for a different commit, ${short(p.data.pipeline.sha)}`}</span> <button onClick={() => p.refetch()} disabled={p.isFetching}>Refresh</button></p>
      <table><tbody>{stages.map(s => <tr key={s}><th scope="row">{s}</th><td>{p.data.jobs.filter(j => j.stage === s).map(j => <a key={j.id} className="job" href={j.web_url} target="_blank" rel="noopener noreferrer"><Badge status={j.status} /> {j.name}{j.allow_failure && <span className="hint"> may fail</span>}</a>)}</td></tr>)}</tbody></table>
      {p.data.jobs_problem && <p className="hint">The jobs could not be loaded. {p.data.jobs_problem}</p>}
      {!p.data.jobs_complete && <p className="hint">Only the first jobs are listed.</p>}</>}
    <h2>Commits ({rev.commits.length})</h2>
    <ul className="cards">{rev.commits.map(c => <li key={c.sha}><button onClick={() => showCommit(c.sha)}><b>{c.title}</b><span className="hint"><span className="mono">{short(c.sha)}</span> {c.author}, {when(c.date)}</span>{c.body && <span className="hint body">{c.body}</span>}</button></li>)}</ul>
  </div>
}
