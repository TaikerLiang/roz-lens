import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { ReviewQueue } from './Ai'
import { type Navigation, api, get, query, type ChangedFile, type Preferences, type Revision, type Tab } from './api'
import { DiffPane, FilePane, type Jump } from './DiffPane'
import { Help, Palette, QuickOpen, SearchPanel, type Command, type Search } from './Find'
import { Overview } from './Overview'
import { ReviewPanel, useThreads, type At, type PanelTab } from './Review'
import { inTreeOrder, Tree } from './Tree'
import { Busy, Divider, Failure, partial, short } from './ui'

const same = (a: Tab, b: Tab) => a.kind === b.kind && a.path === b.path && a.commit === b.commit
const MARK = { added: 'A', deleted: 'D', renamed: 'R', modified: 'M' }
export interface Props { id: number; prefs: Preferences; save: (p: Partial<Preferences>) => void; demo: boolean; ai?: boolean }

export function Workbench(props: Props) {
  const rev = useQuery({ queryKey: ['revision', props.id], queryFn: () => get<Revision>(`/revisions/${props.id}`) })
  if (rev.error) return <main className="gate"><Failure error={rev.error} retry={() => rev.refetch()} /><a href="#/">Back to merge requests</a></main>
  return rev.data ? <Loaded {...props} rev={rev.data} /> : <Busy>Loading the merge request…</Busy>
}

const typing = (t: EventTarget | null) => t instanceof HTMLElement && (!!t.closest('.inset, dialog') || (t.matches('input:not([type=checkbox]), textarea, select') && !t.closest('.monaco-editor')))

function Loaded({ id, prefs, save, demo, ai, rev }: Props & { rev: Revision }) {
  const client = useQueryClient()
  const [{ tabs, active }, setTabs] = useState<{ tabs: Tab[]; active: number }>(() => rev.tabs ?? { tabs: [{ kind: 'overview', path: '', commit: null, top: 1 }], active: 0 })
  const [left, setLeft] = useState<'changes' | 'files' | 'search'>('changes'), [right, setRight] = useState<PanelTab>(ai ? 'ai' : 'discussions'), [commit, setCommit] = useState<string | null>(null)
  const [search, setSearch] = useState<Search>({ q: '', regex: false, case: false, glob: '' }), [dialog, setDialog] = useState<'quick' | 'help' | 'palette' | null>(null), [jump, setJump] = useState<Jump | null>(null), jumped = useRef(0), [error, setError] = useState<unknown>(null), [refreshing, setRefreshing] = useState(false)
  // Looks for a newer version once a minute while the page is visible. It never changes what is on screen.
  const remote = useQuery({ queryKey: ['remote', id], queryFn: () => get<{ newer: boolean }>(`/revisions/${id}/remote`), refetchInterval: 60_000, staleTime: 0 })
  const navigation = useQuery({ queryKey: ['navigation'], queryFn: () => get<Navigation>('/navigation'), staleTime: Infinity }).data
  const tree = useQuery({ queryKey: ['tree', id], queryFn: () => get<{ path: string; kind: string }[]>(`/revisions/${id}/tree`), enabled: left === 'files' })
  const inCommit = useQuery({ queryKey: ['commit-files', id, commit], queryFn: () => get<ChangedFile[]>(`/revisions/${id}/commit-files` + query({ commit })), enabled: !!commit })
  const earlier = rev.revisions.filter(r => r.id < id && r.head_sha !== rev.head_sha)
  const files = commit ? inCommit.data : rev.files, tab = tabs[active] as Tab | undefined, viewed = new Set(rev.viewed), newest = rev.revisions.find(r => r.id === rev.latest)
  useEffect(() => { document.title = `!${rev.mr.iid} ${rev.mr.title} · Roz Lens`; return () => { document.title = 'Roz Lens' } }, [rev])

  const timer = useRef(0)
  useEffect(() => { clearTimeout(timer.current); timer.current = window.setTimeout(() => { client.setQueryData<Revision>(['revision', id], r => r && { ...r, tabs: { tabs, active } }); api('PUT', `/revisions/${id}/tabs`, { tabs, active }).catch(() => {}) }, 400) }, [id, tabs, active])
  const open = (t: Omit<Tab, 'top'>) => setTabs(s => { const next = { ...t, top: 1 }, i = s.tabs.findIndex(x => same(x, next)); return i >= 0 ? { ...s, active: i } : { tabs: [...s.tabs, next].slice(-100), active: Math.min(s.tabs.length, 99) } })
  const close = (i: number) => setTabs(s => ({ tabs: s.tabs.filter((_, j) => j !== i), active: Math.max(0, i < s.active || s.active === s.tabs.length - 1 ? s.active - 1 : s.active) }))
  const remember = (tab: Tab, top: number) => setTabs(s => s.tabs.some(t => same(t, tab) && t.top !== top) ? { ...s, tabs: s.tabs.map(t => same(t, tab) ? { ...t, top } : t) } : s)
  const openDiff = (path: string, at = commit) => open({ kind: 'diff', path, commit: at }), openFile = (path: string) => open({ kind: 'file', path, commit: null })
  const jumpTo = (path: string, at: At) => setJump(j => ({ path, at, n: (j?.n ?? 0) + 1 }))
  const setViewed = (path: string, on: boolean) => {
    const put = (on: boolean) => client.setQueryData<Revision>(['revision', id], r => r && { ...r, viewed: on ? [...new Set([...r.viewed, path])] : r.viewed.filter(p => p !== path) })
    put(on); api('PUT', `/revisions/${id}/viewed`, { path, viewed: on }).catch(e => { put(!on); setError(e) })
  }
  const showRevision = async (to: number) => { try { await api('PUT', `/revisions/${to}/current`); client.removeQueries({ queryKey: ['revision', to] }); location.hash = `#/r/${to}` } catch (e) { setError(e) } }
  const refresh = async () => {
    setRefreshing(true); setError(null)
    try { await api('POST', '/open', { project: rev.project, iid: rev.mr.iid }); await client.invalidateQueries({ predicate: q => ['revision', 'discussions', 'pipelines', 'remote'].includes(q.queryKey[0] as string) }) } catch (e) { setError(e) } finally { setRefreshing(false) }
  }
  const writeGeneral = () => { setRight('drafts'); save({ right_open: true }) }
  const openChat = () => { setRight('chat'); if (!prefs.right_open) save({ right_open: true }) }
  const chatOpener = useRef(openChat)
  chatOpener.current = openChat
  useEffect(() => { const f = () => chatOpener.current(); addEventListener('rw-open-chat', f); return () => removeEventListener('rw-open-chat', f) }, [])
  // The list of reviews links to a merge request's AI tab: by the address when this page opens with it, by an event when it is already open.
  const aiOpener = useRef(() => {})
  aiOpener.current = () => { setRight('ai'); if (!prefs.right_open) save({ right_open: true }) }
  useEffect(() => { const f = () => aiOpener.current(); if (ai) f(); addEventListener('rw-open-ai', f); return () => removeEventListener('rw-open-ai', f) }, [ai])
  const step = (by: number) => { if (!files?.length) return; const list = inTreeOrder(files), i = list.findIndex(f => f.path === tab?.path); openDiff(list[Math.max(0, Math.min(list.length - 1, i < 0 ? 0 : i + by))].path) }
  const threads = useThreads(rev).data?.threads
  /** The next file that is not viewed yet, after the one on screen, going round at the end. */
  const unviewed = (by: number) => { const list = inTreeOrder(rev.files), n = list.length, from = list.findIndex(f => f.path === tab?.path); for (let k = 1; k <= n; k++) { const f = list[(((from < 0 && by < 0 ? 0 : from) + by * k) % n + n) % n]; if (!viewed.has(f.path)) { setCommit(null); openDiff(f.path, null); return } } }
  const talk = useRef(-1)
  const discussion = (by: number) => {
    const order = new Map(inTreeOrder(rev.files).map((f, i) => [f.path, i])), open = (threads ?? []).filter(t => t.kind === 'inline' && !t.resolved).sort((a, b) => (order.get(a.path!) ?? 1e9) - (order.get(b.path!) ?? 1e9) || a.line! - b.line!)
    if (!open.length) return
    const t = open[talk.current = ((talk.current + by) % open.length + open.length) % open.length]
    openDiff(t.path!, null); jumpTo(t.path!, { side: t.side!, line: t.line! })
  }
  const commands: Command[] = [
    ['Open a file by name', 'Ctrl/Cmd + P', () => setDialog('quick')], ['Search all files', 'Ctrl/Cmd + Shift + F', () => { setLeft('search'); save({ left_open: true }) }],
    ['Next file not yet viewed', 'u', () => unviewed(1)], ['Previous file not yet viewed', 'Shift + U', () => unviewed(-1)], ['Next open discussion', 'd', () => discussion(1)], ['Previous open discussion', 'Shift + D', () => discussion(-1)],
    ['Go back to where you were', 'Alt + ←', () => travel('back')], ['Go forward again', 'Alt + →', () => travel('forward')],
    ['Next changed file', ']', () => step(1)], ['Previous changed file', '[', () => step(-1)],
    ...(tab?.kind === 'diff' && !tab.commit ? [[viewed.has(tab.path) ? 'Mark this file not viewed' : 'Mark this file viewed', 'v', () => setViewed(tab.path, !viewed.has(tab.path))] as Command] : []),
    ['Draft a comment on the selected lines', 'c', () => dispatchEvent(new Event('rw-draft'))], ['Ask AI about the selected lines', 'a', () => dispatchEvent(new Event('rw-ask'))], ['Chat with the model', '', openChat], ['Reviews running and waiting', '', () => dispatchEvent(new Event('rw-reviews'))], ['Write a general draft', '', writeGeneral], ['Show the overview', '', () => open({ kind: 'overview', path: '', commit: null })],
    ['Check GitLab for changes', '', refresh], ['Layout: side by side', '', () => save({ layout: 'split' })], ['Layout: unified', '', () => save({ layout: 'unified' })], ['Layout: full file', '', () => save({ layout: 'file' })],
    ['Theme: follow the system', '', () => save({ theme: 'system' })], ['Theme: light', '', () => save({ theme: 'light' })], ['Theme: dark', '', () => save({ theme: 'dark' })],
    ['Larger code', '', () => save({ font_size: Math.min(22, prefs.font_size + 1) })], ['Smaller code', '', () => save({ font_size: Math.max(10, prefs.font_size - 1) })],
    [prefs.left_open ? 'Hide the files panel' : 'Show the files panel', '', () => save({ left_open: !prefs.left_open })], [prefs.right_open ? 'Hide the review panel' : 'Show the review panel', '', () => save({ right_open: !prefs.right_open })],
    ['Keyboard shortcuts', '?', () => setDialog('help')], ['Back to merge requests', '', () => { location.hash = '#/' }],
  ]
  const keys = useRef<(e: KeyboardEvent) => void>(() => {})
  keys.current = e => {
    const mod = e.metaKey || e.ctrlKey, key = e.key.toLowerCase()
    if (mod && !e.shiftKey && key === 'p') { e.preventDefault(); e.stopPropagation(); setDialog('quick'); return }
    if ((mod && e.shiftKey && key === 'p') || (key === 'f1' && !dialog)) { e.preventDefault(); e.stopPropagation(); setDialog('palette'); return }
    if (mod && e.shiftKey && key === 'f') { e.preventDefault(); e.stopPropagation(); setLeft('search'); save({ left_open: true }); return }
    const way = e.altKey && !mod && !e.shiftKey ? { arrowleft: 'back', arrowright: 'forward' }[key] : e.ctrlKey && !e.metaKey && !e.altKey && e.code === 'Minus' ? (e.shiftKey ? 'forward' : 'back') : undefined
    if (way && !dialog && !typing(e.target)) { e.preventDefault(); e.stopPropagation(); travel(way as 'back' | 'forward'); return }
    if (mod || e.altKey || dialog || typing(e.target)) return
    const run: Record<string, () => void> = { '[': () => step(-1), ']': () => step(1), '?': () => setDialog('help'), c: () => dispatchEvent(new Event('rw-draft')), a: () => dispatchEvent(new Event('rw-ask')), u: () => unviewed(e.shiftKey ? -1 : 1), d: () => discussion(e.shiftKey ? -1 : 1), v: () => { if (tab?.kind === 'diff' && !tab.commit) setViewed(tab.path, !viewed.has(tab.path)) } }
    if (run[key]) { e.preventDefault(); run[key]() }
  }
  useEffect(() => { const f = (e: KeyboardEvent) => keys.current(e); addEventListener('keydown', f, true); return () => removeEventListener('keydown', f, true) }, [])
  // Where the reader was before each jump, so that they can go back and forth like in an editor.
  type Spot = { tab: Omit<Tab, 'top'>; line?: number }
  const trail = useRef<{ back: Spot[]; forward: Spot[]; last: { path: string; line: number } | null }>({ back: [], forward: [], last: null }), [, moved] = useState(0)
  const here = (line?: number): Spot | null => tab ? { tab: { kind: tab.kind, path: tab.path, commit: tab.commit }, line: line ?? (trail.current.last?.path === tab.path ? trail.current.last.line : undefined) } : null
  const goto = (h: { path: string; line: number }, from?: number) => {
    const t = trail.current, now = here(from)
    if (now) { t.back = [...t.back, now].slice(-50); t.forward = [] }
    t.last = h; openFile(h.path); jumpTo(h.path, { side: 'new', line: h.line }); moved(n => n + 1)
  }
  const travel = (to: 'back' | 'forward') => {
    const t = trail.current, spot = t[to].pop(), now = here()
    if (!spot) return
    if (now) t[to === 'back' ? 'forward' : 'back'].push(now)
    t.last = spot.line ? { path: spot.tab.path, line: spot.line } : null
    open(spot.tab); if (spot.line) jumpTo(spot.tab.path, { side: 'new', line: spot.line }); moved(n => n + 1)
  }
  const pane = tab && { rev, tab, prefs, jump: jump?.path === tab.path ? jump : null, jumped, onTop: remember, navigation, goto }, key = tab && tab.kind + tab.path + tab.commit

  return <div className="workbench" style={{ gridTemplateColumns: `${prefs.left_open ? `${prefs.left}px 5px` : '0 0'} minmax(0, 1fr) ${prefs.right_open ? `5px ${prefs.right}px` : '0 28px'}` }}>
    <header className="bar">
      <a href="#/" aria-label="Back to merge requests">←</a><strong className="title" title={rev.mr.title}>{rev.mr.title}</strong><span className="hint">{rev.project} !{rev.mr.iid}</span>
      <span className="grow" />{demo && <span className="tag">Demo data</span>}<ReviewQueue />
      <select aria-label="Version" value={id} onChange={e => showRevision(+e.target.value)}>{rev.revisions.map(r => <option key={r.id} value={r.id}>{r.version ? `Version ${r.version}` : 'Version'} ({short(r.head_sha)}){r.drafts ? `, ${r.drafts} drafts` : ''}</option>)}</select>
      <button onClick={refresh} disabled={refreshing}>{refreshing ? 'Refreshing…' : 'Refresh'}</button>
      <button aria-pressed={prefs.left_open} onClick={() => save({ left_open: !prefs.left_open })}>Files</button><button aria-pressed={prefs.right_open} onClick={() => save({ right_open: !prefs.right_open })}>Review</button>
      <span className="segmented"><button aria-label="Smaller code" disabled={prefs.font_size <= 10} onClick={() => save({ font_size: prefs.font_size - 1 })}>A−</button><button aria-label="Larger code" disabled={prefs.font_size >= 22} onClick={() => save({ font_size: prefs.font_size + 1 })}>A+</button></span>
      <select aria-label="Theme" value={prefs.theme} onChange={e => save({ theme: e.target.value as Preferences['theme'] })}><option value="system">System theme</option><option value="light">Light</option><option value="dark">Dark</option></select>
      <button aria-label="Keyboard shortcuts" onClick={() => setDialog('help')}>?</button>
    </header>
    <nav className="side" aria-label="Files">{prefs.left_open && <>
      <div className="switch" role="tablist">{([['changes', `Changes (${rev.files.length})`], ['files', 'All files'], ['search', 'Search']] as const).map(([k, name]) => <button key={k} role="tab" aria-selected={left === k} onClick={() => setLeft(k)}>{name}</button>)}</div>
      {left === 'changes' && <div className="filter"><select aria-label="Show changes from" value={commit ?? ''} onChange={e => setCommit(e.target.value || null)}><option value="">All commits</option>{!!earlier.length && <optgroup label="Only what changed">{earlier.map(r => <option key={r.id} value={'since:' + r.head_sha}>Since {r.version ? `version ${r.version}` : short(r.head_sha)}</option>)}</optgroup>}<optgroup label="One commit">{rev.commits.map(c => <option key={c.sha} value={c.sha}>{short(c.sha)} {c.title}</option>)}</optgroup></select>
        {earlier.some(r => 'since:' + r.head_sha === commit && r.base_sha !== rev.base_sha) && <p className="hint">The branch was rebased in between, so this also shows changes that came from the target branch.</p>}
        {!commit && <div className="progress"><progress aria-label="Files viewed" max={rev.files.length || 1} value={viewed.size} /><span className="hint">{viewed.size} of {rev.files.length} viewed</span></div>}</div>}
      <div className="scroll">
        {left === 'changes' && (inCommit.error && commit ? <Failure error={inCommit.error} /> : files ? <Tree items={files} label="Changed files" startOpen selected={tab?.kind === 'diff' && tab.commit === commit ? tab.path : undefined} onOpen={f => openDiff(f.path)} extra={f => <><Stats f={f} />{!commit && <input type="checkbox" aria-label={`Viewed ${f.path}`} title="Viewed" checked={viewed.has(f.path)} onChange={e => setViewed(f.path, e.target.checked)} />}</>} /> : <Busy>Loading files…</Busy>)}
        {left === 'files' && (tree.error ? <Failure error={tree.error} retry={() => tree.refetch()} /> : tree.data ? <Tree items={tree.data} label="All files" startOpen={false} selected={tab?.kind === 'file' ? tab.path : undefined} onOpen={f => openFile(f.path)} /> : <Busy>Loading files…</Busy>)}
        {left === 'search' && <SearchPanel id={id} value={search} onChange={setSearch} open={goto} languages={navigation?.languages ?? []} />}
      </div></>}
    </nav>
    {prefs.left_open ? <Divider label="Resize file list" value={prefs.left} min={180} max={700} onChange={left => save({ left })} /> : <span />}
    <main className="centre">
      {remote.data?.newer && <p className="notice" role="status">The merge request has changed in GitLab. <button onClick={refresh} disabled={refreshing}>{refreshing ? 'Fetching…' : 'Fetch the new version'}</button></p>}
      {newest && rev.latest !== id && <p className="notice">A different version is now the latest. Drafts stay with the version they were written on; files that did not change keep their viewed mark. <button onClick={() => showRevision(rev.latest)}>Open {newest.version ? `version ${newest.version}` : short(newest.head_sha)}</button></p>}
      {!!error && <Failure error={error} retry={() => setError(null)} />}
      <div className="tabs" role="tablist" aria-label="Open files">{tabs.map((t, i) => <div key={t.kind + t.path + t.commit} className={'tab' + (i === active ? ' selected' : '')}>
        <button role="tab" aria-selected={i === active} title={t.path || 'Overview'} onClick={() => setTabs(s => ({ ...s, active: i }))} onAuxClick={e => e.button === 1 && close(i)}>{t.kind === 'overview' ? 'Overview' : t.path.split('/').pop()}{t.kind === 'file' && <span className="hint"> file</span>}{t.commit && <span className="hint"> {partial(t.commit).toLowerCase().replace('commit ', '')}</span>}</button>
        <button className="quiet" aria-label={`Close ${t.path || 'overview'}`} onClick={() => close(i)}>×</button></div>)}
        {!tabs.some(t => t.kind === 'overview') && <button className="quiet" onClick={() => open({ kind: 'overview', path: '', commit: null })}>Overview</button>}
        <span className="grow" /><button className="quiet" aria-label="Go back" title="Go back to where you were (Alt + ←)" disabled={!trail.current.back.length} onClick={() => travel('back')}>←</button><button className="quiet" aria-label="Go forward" title="Go forward again (Alt + →)" disabled={!trail.current.forward.length} onClick={() => travel('forward')}>→</button></div>
      {!tab && <p className="empty hint">Choose a file on the left.</p>}
      {tab?.kind === 'overview' && <Overview rev={rev} showCommit={sha => { setCommit(sha); setLeft('changes'); save({ left_open: true }) }} />}
      {tab?.kind === 'diff' && <DiffPane key={key} {...pane!} save={save} openFile={openFile} openFull={() => openDiff(tab.path, null)} viewed={viewed.has(tab.path)} setViewed={on => setViewed(tab.path, on)} writeGeneral={writeGeneral} />}
      {tab?.kind === 'file' && <FilePane key={key} {...pane!} openCommit={sha => open({ kind: 'diff', path: tab.path, commit: sha })} />}
    </main>
    {prefs.right_open ? <Divider flip label="Resize review panel" value={prefs.right} min={240} max={800} onChange={right => save({ right })} /> : <span />}
    <ReviewPanel rev={rev} expanded={prefs.right_open} setExpanded={right_open => save({ right_open })} show={right} setShow={setRight} jump={(path, at) => { openDiff(path, null); jumpTo(path, at) }} goto={h => goto(h)} tab={tab} />
    {dialog === 'quick' && <QuickOpen id={id} changed={rev.files} close={() => setDialog(null)} open={(path, full) => full ? openFile(path) : openDiff(path, null)} />}
    {dialog === 'palette' && <Palette commands={commands} close={() => setDialog(null)} />}
    {dialog === 'help' && <Help close={() => setDialog(null)} navigation={!!navigation?.enabled} />}
  </div>
}

const Stats = ({ f }: { f: ChangedFile }) => <span className="stats">{!f.binary && !f.special && <><i className="plus">+{f.additions}</i> <i className="minus">−{f.deletions}</i></>} <abbr className={f.status} title={f.status + (f.status === 'renamed' ? ` from ${f.old_path}` : '')}>{MARK[f.status]}</abbr></span>
