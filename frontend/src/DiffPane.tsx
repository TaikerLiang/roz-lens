import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { get, query, type Commit, type Diff, type Layout, type Preferences, type Revision, type Row, type Side, type Tab } from './api'
import { createDiffView, languageOf, setTheme, type Anchor, type DiffOptions, type DiffView } from './diffAdapter'
import { Composer, DraftCard, retarget, ThreadCard, useDrafts, useThreads, write, type At, type Target, type Writing } from './Review'
import { Busy, Failure, partial, short, when } from './ui'

const darkMode = matchMedia('(prefers-color-scheme: dark)')
const LAYOUTS: [Layout, string][] = [['split', 'Side by side'], ['unified', 'Unified'], ['file', 'Full file']]
export interface Jump { path: string; at: At; n: number }
interface Common { rev: Revision; tab: Tab; prefs: Preferences; jump: Jump | null; jumped: { current: number }; onTop: (tab: Tab, row: number) => void }

/** Keeps one editor alive for the given content, restores its position and follows jumps. */
function useView({ tab, prefs, jump, jumped, onTop }: Common, options: DiffOptions | null, onMissing?: () => boolean) {
  const host = useRef<HTMLDivElement>(null), view = useRef<DiffView | null>(null), top = useRef(tab.top), [made, setMade] = useState(0), [broken, setBroken] = useState<string | null>(null), latest = useRef(options)
  latest.current = options
  useEffect(() => { const f = () => setTheme(prefs.theme === 'dark' || (prefs.theme === 'system' && darkMode.matches)); f(); darkMode.addEventListener('change', f); return () => darkMode.removeEventListener('change', f) }, [prefs.theme])
  useEffect(() => {
    if (!options || !host.current) return
    let timer = 0, v: DiffView
    const note = () => { top.current = v.top(); onTop(tab, top.current) }
    try { v = createDiffView(host.current, { ...options, canAnchor: a => !!latest.current?.canAnchor?.(a), onAnchor: (a, extend) => latest.current?.onAnchor?.(a, extend), onScroll: () => { clearTimeout(timer); timer = window.setTimeout(note, 400) } }) } catch (e) { setBroken((e as Error).message); return }
    setBroken(null); view.current = v; v.setTop(top.current); setMade(n => n + 1)
    return () => { clearTimeout(timer); note(); v.dispose(); view.current = null }
  }, [options?.oldText, options?.newText, options?.rows, options?.layout, options?.fontSize, options?.gutter])
  useEffect(() => {
    if (!jump || !view.current || jumped.current >= jump.n) return       // each jump happens once, then the reader is free to move
    if (view.current.reveal(jump.at)) view.current.highlight({ start: jump.at, end: jump.at }); else if (onMissing?.()) return
    jumped.current = jump.n
  }, [jump, made])
  return { host, view, made, broken }
}

export function DiffPane(p: Common & { save: (p: Partial<Preferences>) => void; openFile: (path: string) => void; openFull: () => void; viewed: boolean; setViewed: (v: boolean) => void; writeGeneral: () => void }) {
  const { rev, tab, prefs, save } = p, [loose, setLoose] = useState(false)
  const diff = useQuery({ queryKey: ['diff', rev.id, tab.path, tab.commit, loose], queryFn: () => get<Diff>(`/revisions/${rev.id}/diff` + query({ path: tab.path, commit: tab.commit, ignore_whitespace: loose })) })
  const threads = useThreads(rev), drafts = useDrafts(rev), d = diff.data, f = d?.file
  const [composer, setComposer] = useState<(Target & { writing: Writing; n: number }) | null>(null), marked = useRef(false), [refused, setRefused] = useState<string | null>(null), nodes = useRef(new Map<string, HTMLElement>()), focus = useRef<string | null>(null), count = useRef(0)

  const can = (a: Anchor) => !!d && d.anchors[a.side].some(([from, to]) => a.line >= from && a.line <= to)
  const order = (a: At) => d!.rows.findIndex(r => r[a.side === 'old' ? 1 : 2] === a.line)
  const compose = async (start: At, end: At, extending?: typeof composer) => {
    if (!d) return
    const from = order(start), to = order(end), picked = d.rows.slice(from, to + 1).map((r): Anchor => r[2] !== null ? { side: 'new', line: r[2] } : { side: 'old', line: r[1]! })
    if (d.no_inline || !picked.every(can)) { setRefused(d.no_inline ?? 'GitLab only accepts comments on changed lines and the few lines around them.'); return }
    setRefused(null); const target = { path: tab.path, start, end }, n = extending?.n ?? ++count.current
    if (extending && !await retarget(extending.writing, target)) return
    focus.current = 'composer' + n; setComposer({ ...target, n, writing: extending?.writing ?? write({ target }) })
  }
  const onAnchor = (a: Anchor, extend: boolean) => {
    if (!extend || !composer) return compose(a, a)
    const all = [composer.start, composer.end, a].sort((x, y) => order(x) - order(y))
    compose(all[0], all[2], composer)
  }
  const options: DiffOptions | null = d && !d.unavailable ? { oldText: d.old_text, newText: d.new_text, rows: d.rows, language: languageOf(tab.path), layout: prefs.layout, fontSize: prefs.font_size, label: tab.path, looseContext: loose, canAnchor: can, onAnchor } : null
  const { host, view, made, broken } = useView(p, options, () => { if (prefs.layout !== 'file') return false; save({ layout: 'split' }); return true })

  const insets: (Anchor & { id: string; el: ReactNode })[] = []
  let elsewhere = 0
  const here = (side: Side) => { if (d!.same[side]) return true; elsewhere++; return false }
  if (options) {
    for (const t of threads.data?.threads ?? []) if (t.kind === 'inline' && t.path === tab.path && here(t.side!)) insets.push({ id: 't' + t.id, side: t.side!, line: t.line!, el: <ThreadCard thread={t} rev={rev} canReply={threads.data?.can_reply} /> })
    for (const x of drafts.data ?? []) if (x.revision_id === rev.id && x.path === tab.path && x.id !== composer?.writing.id && here(x.end_side)) insets.push({ id: 'd' + x.id, side: x.end_side, line: x.end_line, el: <DraftCard draft={x} rev={rev} /> })
    if (composer) insets.push({ id: 'composer' + composer.n, ...composer.end, el: <Composer rev={rev} target={{ path: composer.path, start: composer.start, end: composer.end }} writing={composer.writing} onCreated={() => setComposer(c => c && { ...c })} onClose={() => { setComposer(null); view.current?.focus() }} /> })
  }
  const node = (id: string) => { let n = nodes.current.get(id); if (!n) { n = document.createElement('div'); n.className = 'inset'; nodes.current.set(id, n) } return n }
  useEffect(() => {
    const v = view.current; if (!v) return
    const active = document.activeElement as HTMLElement | null, inside = active?.closest('.inset')
    v.setInsets(insets.map(i => ({ id: i.id, side: i.side, line: i.line, node: node(i.id) })))
    if (inside) active!.focus()
    if (focus.current) { node(focus.current).querySelector('textarea')?.focus({ preventScroll: true }); focus.current = null }
  }, [made, insets.map(i => i.id + i.side + i.line).join(), composer?.start])
  useEffect(() => { if (composer || marked.current) view.current?.highlight(composer); marked.current = !!composer }, [made, composer])
  useEffect(() => {
    const draft = () => { const s = view.current?.selection(); if (s) compose(s.start, s.end) }
    addEventListener('rw-draft', draft); return () => removeEventListener('rw-draft', draft)
  })
  const hidden = prefs.layout === 'file' && f?.status !== 'deleted' ? insets.filter(i => i.side === 'old').length : 0

  return <section className="pane-frame" aria-label={`Changes in ${tab.path}`}>
    <div className="toolbar"><span className="path mono" title={tab.path}>{f?.status === 'renamed' && <span className="hint">{f.old_path} → </span>}<bdi>{tab.path}</bdi></span>{tab.commit && <span className="tag">{partial(tab.commit)}</span>}<span className="grow" />
      {!tab.commit && <label className="check"><input type="checkbox" checked={p.viewed} onChange={e => p.setViewed(e.target.checked)} /> Viewed</label>}
      <label className="check"><input type="checkbox" checked={loose} onChange={e => setLoose(e.target.checked)} /> Ignore whitespace</label>
      <div className="segmented" role="radiogroup" aria-label="Layout">{LAYOUTS.map(([k, name]) => <button key={k} role="radio" aria-checked={prefs.layout === k} onClick={() => save({ layout: k })}>{name}</button>)}</div>
      {f && !tab.commit && f.status !== 'deleted' && <button onClick={() => p.openFile(tab.path)}>Open file</button>}</div>
    {diff.error && <Failure error={diff.error} retry={() => diff.refetch()} />}
    {diff.isPending && <Busy>Loading the diff…</Busy>}
    {(d?.unavailable ?? broken) && <p className="notice">{d?.unavailable ?? broken}</p>}
    {d?.no_inline && <p className="notice">{d.no_inline}{!tab.commit && <> Comments on lines are off for this file.</>} <button onClick={p.writeGeneral}>Write a general draft</button></p>}
    {refused && !d?.no_inline && <p className="notice" role="alert">{refused} <button onClick={p.writeGeneral}>Write a general draft</button> <button onClick={() => setRefused(null)}>Dismiss</button></p>}
    {!!elsewhere && <p className="notice">{elsewhere} {elsewhere === 1 ? 'comment is' : 'comments are'} on lines that this view shows differently. <button onClick={p.openFull}>Show all changes to this file</button></p>}
    {!!hidden && <p className="notice">{hidden} {hidden === 1 ? 'comment is' : 'comments are'} on removed lines, which this layout does not show.</p>}
    {f && !d?.unavailable && d!.rows.every(r => r[0] === 'ctx') && <p className="notice">{loose ? 'Only whitespace changed.' : f.status === 'renamed' ? 'Renamed without other changes.' : 'No lines changed.'}</p>}
    <div ref={host} className="editor" />
    {insets.map(i => createPortal(i.el, node(i.id), i.id))}
  </section>
}

export function FilePane(p: Common & { openCommit: (sha: string) => void }) {
  const { rev, tab, prefs } = p, [blame, setBlame] = useState(false), [history, setHistory] = useState(false), file = useQuery({ queryKey: ['file', rev.id, tab.path], queryFn: () => get<{ text: string; unavailable?: string }>(`/revisions/${rev.id}/file` + query({ path: tab.path })) })
  const text = file.data?.text, rows = useRef<{ text: string; rows: Row[] } | null>(null)
  if (text !== undefined && rows.current?.text !== text) rows.current = { text, rows: Array.from({ length: text.split('\n').length - (text.endsWith('\n') || !text ? 1 : 0) }, (_, i): Row => ['ctx', i + 1, i + 1]) }
  const blamed = useQuery({ queryKey: ['blame', rev.id, tab.path], enabled: blame, queryFn: () => get<{ lines: string[]; commits: Record<string, { author: string; time: number; title: string }> }>(`/revisions/${rev.id}/blame` + query({ path: tab.path })) })
  const log = useQuery({ queryKey: ['history', rev.id, tab.path], enabled: history, queryFn: () => get<{ commits: Commit[]; complete: boolean }>(`/revisions/${rev.id}/history` + query({ path: tab.path })) })
  // Blame is shown beside the line numbers: commit and author on the first line of each run.
  const gutter = useMemo(() => {
    const b = blame && blamed.data; if (!b) return undefined
    const width = String(b.lines.length).length
    return b.lines.map((sha, i) => ((sha === b.lines[i - 1] ? '' : `${short(sha)} ${b.commits[sha]?.author.slice(0, 14) ?? ''}`).padEnd(24) + String(i + 1).padStart(width)).replace(/ /g, '\u00a0'))
  }, [blame, blamed.data])
  const { host, broken } = useView(p, text !== undefined ? { oldText: text, newText: text, rows: rows.current!.rows, language: languageOf(tab.path), layout: 'file', fontSize: prefs.font_size, label: tab.path, gutter } : null)
  return <section className="pane-frame" aria-label={tab.path}>
    <div className="toolbar"><span className="path mono"><bdi>{tab.path}</bdi></span><span className="hint">Whole file at this version</span><span className="grow" />
      <button aria-pressed={blame} onClick={() => setBlame(!blame)}>Blame</button><button aria-pressed={history} onClick={() => setHistory(!history)}>History</button></div>
    {blame && blamed.error && <Failure error={blamed.error} />}{blame && blamed.isLoading && <Busy>Loading blame…</Busy>}
    {history && <div className="history">{log.error && <Failure error={log.error} />}{log.isLoading && <Busy>Loading history…</Busy>}
      {log.data && <><ul className="cards">{log.data.commits.map(c => <li key={c.sha}><button onClick={() => p.openCommit(c.sha)}><b>{c.title}</b><span className="hint"><span className="mono">{short(c.sha)}</span> {c.author}, {when(c.date)}</span></button></li>)}</ul>{!log.data.complete && <p className="hint">Only the latest 200 commits are listed.</p>}</>}</div>}
    {file.error && <Failure error={file.error} retry={() => file.refetch()} />}{file.isPending && <Busy>Loading the file…</Busy>}{(file.data?.unavailable ?? broken) && <p className="notice">{file.data?.unavailable ?? broken}</p>}
    <div ref={host} className="editor" />
  </section>
}
