import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, get, type ChangedFile, type Preferences, type Revision, type Tab } from './api'
import { DiffPane, FilePane } from './DiffPane'
import { Tree } from './Tree'
import { Busy, Failure, short } from './ui'

const same = (a: Tab, b: Tab) => a.kind === b.kind && a.path === b.path && a.commit === b.commit
const MARK = { added: 'A', deleted: 'D', renamed: 'R', modified: 'M' }
export interface Props { id: number; prefs: Preferences; save: (p: Partial<Preferences>) => void; demo: boolean }

export function Workbench(props: Props) {
  const rev = useQuery({ queryKey: ['revision', props.id], queryFn: () => get<Revision>(`/revisions/${props.id}`) })
  if (rev.error) return <main className="gate"><Failure error={rev.error} retry={() => rev.refetch()} /><a href="#/">Back to merge requests</a></main>
  return rev.data ? <Loaded {...props} rev={rev.data} /> : <Busy>Loading the merge request…</Busy>
}

function Loaded({ id, prefs, save, demo, rev }: Props & { rev: Revision }) {
  const [{ tabs, active }, setTabs] = useState<{ tabs: Tab[]; active: number }>(() => rev.tabs ?? { tabs: rev.files[0] ? [{ kind: 'diff', path: rev.files[0].path, commit: null, top: 1 }] : [], active: 0 })
  const [left, setLeft] = useState<'changes' | 'files'>('changes')
  const tree = useQuery({ queryKey: ['tree', id], queryFn: () => get<{ path: string; kind: string }[]>(`/revisions/${id}/tree`), enabled: left === 'files' })
  const tab = tabs[active] as Tab | undefined
  useEffect(() => { document.title = `!${rev.mr.iid} ${rev.mr.title}` }, [rev])

  const timer = useRef(0)
  useEffect(() => { clearTimeout(timer.current); timer.current = window.setTimeout(() => { api('PUT', `/revisions/${id}/tabs`, { tabs, active }).catch(() => {}) }, 400) }, [id, tabs, active])
  const open = (t: Omit<Tab, 'top'>) => setTabs(s => { const next = { ...t, top: 1 }, i = s.tabs.findIndex(x => same(x, next)); return i >= 0 ? { ...s, active: i } : { tabs: [...s.tabs, next].slice(-100), active: Math.min(s.tabs.length, 99) } })
  const close = (i: number) => setTabs(s => ({ tabs: s.tabs.filter((_, j) => j !== i), active: Math.max(0, i < s.active || s.active === s.tabs.length - 1 ? s.active - 1 : s.active) }))
  const remember = (top: number) => setTabs(s => s.tabs[active]?.top === top ? s : { ...s, tabs: s.tabs.map((t, i) => i === active ? { ...t, top } : t) })

  return <div className="workbench" style={{ gridTemplateColumns: `${prefs.left_open ? prefs.left : 0}px 5px minmax(0, 1fr)` }}>
    <header className="bar">
      <a href="#/" aria-label="Back to merge requests">←</a><strong className="title" title={rev.mr.title}>{rev.mr.title}</strong><span className="hint">{rev.project} !{rev.mr.iid}</span>
      <span className="grow" />{demo && <span className="tag">Demo data</span>}<span className="hint mono" title={rev.head_sha}>{rev.version ? `Version ${rev.version}, ` : ''}{short(rev.head_sha)}</span>
      <select aria-label="Theme" value={prefs.theme} onChange={e => save({ theme: e.target.value as Preferences['theme'] })}><option value="system">System theme</option><option value="light">Light</option><option value="dark">Dark</option></select>
    </header>
    <nav className="side" aria-label="Files" hidden={!prefs.left_open}>
      <div className="switch" role="tablist">{(['changes', 'files'] as const).map(k => <button key={k} role="tab" aria-selected={left === k} onClick={() => setLeft(k)}>{k === 'changes' ? `Changes (${rev.files.length})` : 'All files'}</button>)}</div>
      <div className="scroll">
        {left === 'changes' && <Tree items={rev.files} label="Changed files" startOpen selected={tab?.path} onOpen={f => open({ kind: 'diff', path: f.path, commit: null })} extra={f => <Stats f={f} />} />}
        {left === 'files' && (tree.error ? <Failure error={tree.error} retry={() => tree.refetch()} /> : tree.data ? <Tree items={tree.data} label="All files" startOpen={false} selected={tab?.path} onOpen={f => open({ kind: 'file', path: f.path, commit: null })} /> : <Busy>Loading files…</Busy>)}
      </div>
    </nav>
    <Divider label="Resize file list" value={prefs.left} min={180} max={700} onChange={left => save({ left })} />
    <main className="centre">
      <div className="tabs" role="tablist" aria-label="Open files">{tabs.map((t, i) => <div key={t.kind + t.path + t.commit} className={'tab' + (i === active ? ' selected' : '')}>
        <button role="tab" aria-selected={i === active} title={t.path} onClick={() => setTabs(s => ({ ...s, active: i }))} onAuxClick={e => e.button === 1 && close(i)}>{t.path.split('/').pop()}{t.kind === 'file' && <span className="hint"> file</span>}</button>
        <button className="quiet" aria-label={`Close ${t.path}`} onClick={() => close(i)}>×</button></div>)}</div>
      {!tab && <p className="empty hint">Choose a file on the left.</p>}
      {tab?.kind === 'diff' && <DiffPane key={tab.path} rev={rev} tab={tab} prefs={prefs} save={save} onTop={remember} openFile={path => open({ kind: 'file', path, commit: null })} />}
      {tab?.kind === 'file' && <FilePane key={tab.path} rev={rev} tab={tab} prefs={prefs} onTop={remember} />}
    </main>
  </div>
}

const Stats = ({ f }: { f: ChangedFile }) => <span className="stats">{!f.binary && !f.special && <><i className="plus">+{f.additions}</i> <i className="minus">−{f.deletions}</i></>} <abbr className={f.status} title={f.status + (f.status === 'renamed' ? ` from ${f.old_path}` : '')}>{MARK[f.status]}</abbr></span>

function Divider({ label, value, min, max, onChange, flip }: { label: string; value: number; min: number; max: number; onChange: (v: number) => void; flip?: boolean }) {
  const clamp = (v: number) => Math.round(Math.max(min, Math.min(max, v))), sign = flip ? -1 : 1
  return <div className="divider" role="separator" aria-orientation="vertical" aria-label={label} aria-valuenow={value} aria-valuemin={min} aria-valuemax={max} tabIndex={0}
    onKeyDown={e => { const d = { ArrowLeft: -20, ArrowRight: 20 }[e.key]; if (d) onChange(clamp(value + d * sign)) }}
    onPointerDown={e => { const x = e.clientX, el = e.currentTarget; el.setPointerCapture(e.pointerId); el.onpointermove = m => onChange(clamp(value + (m.clientX - x) * sign)); el.onpointerup = () => { el.onpointermove = null } }} />
}
