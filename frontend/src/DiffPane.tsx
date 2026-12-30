import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { get, languageFor, query, type CodeSymbol, type Commit, type Diff, type Navigation, type Place, type Places, type Layout, type Preferences, type Revision, type Row, type Side, type Tab } from './api'
import { createDiffView, languageOf, setTheme, type Anchor, type DiffOptions, type DiffView } from './diffAdapter'
import { askAbout, selected } from './Chat'
import { Composer, DraftCard, retarget, ThreadCard, useDrafts, useThreads, write, type At, type Target, type Writing } from './Review'
import { Busy, Divider, Failure, partial, short, when } from './ui'

const darkMode = matchMedia('(prefers-color-scheme: dark)')
const LAYOUTS: [Layout, string][] = [['split', 'Side by side'], ['unified', 'Unified'], ['file', 'Full file']]
export interface Jump { path: string; at: At; n: number }
interface Common { rev: Revision; tab: Tab; prefs: Preferences; jump: Jump | null; jumped: { current: number }; onTop: (tab: Tab, row: number) => void; navigation?: Navigation; goto: (p: { path: string; line: number }, from?: number) => void }

const TITLES = { definition: 'Definition', references: 'References', callers: 'Callers' }
/** Questions to the language server about the new side of one file, and the list of answers. */
function useNav({ rev, tab, navigation, goto }: Common, on = true) {
  const [found, setFound] = useState<{ title: string; from?: number; busy?: boolean; error?: unknown; places?: Place[]; total?: number; outside?: number } | null>(null), asked = useRef(0), language = on ? languageFor(tab.path, navigation) : null
  const nav = useMemo(() => {
    if (!language) return undefined
    const url = (op: string, line: number, column: number) => `/revisions/${rev.id}/navigate/${op}` + query({ path: tab.path, line: String(line), column: String(column) })
    return {
      hover: (line: number, column: number) => get<string>(url('hover', line, column)).catch(() => ''),
      async ask(kind: keyof typeof TITLES, line: number, column: number) {
        const mine = ++asked.current, title = TITLES[kind]
        setFound({ title, busy: true })
        try {
          const r = await get<Places>(url(kind, line, column)); if (mine !== asked.current) return
          if (kind === 'definition' && r.places.length === 1 && !r.outside) { setFound(null); goto(r.places[0], line) } else setFound({ title, from: line, ...r })
        } catch (error) { if (mine === asked.current) setFound({ title, error }) }
      },
    }
  }, [language, rev.id, tab.path])
  const panel = found && <div className="history" role="region" aria-label={found.title}>
    <div className="inline"><b>{found.title}</b>{found.places && <span className="hint">{found.total! > found.places.length ? `First ${found.places.length} of ${found.total}` : found.places.length} in this project</span>}<span className="grow" /><button onClick={() => { asked.current++; setFound(null) }}>Close</button></div>
    {found.busy && <Busy>Asking the {language} language server. The first question takes longer.</Busy>}{!!found.error && <Failure error={found.error} />}
    {found.places && !found.places.length && !found.outside && <p className="hint">Nothing found.</p>}
    {!!found.outside && <p className="hint">{found.outside} {found.outside === 1 ? 'is' : 'are'} outside this project, in a library, and cannot be opened.</p>}
    {!!found.places?.length && <ul className="cards">{found.places.map((p, i) => <li key={i}><button onClick={() => goto(p, found.from)}><b className="mono">{p.name ? `${p.name}: ` : ''}{p.text}</b><span className="hint">{p.path}:{p.line}</span></button></li>)}</ul>}
  </div>
  return { nav, panel, language }
}

/** Keeps one editor alive for the given content, restores its position and follows jumps. */
function useView({ tab, prefs, jump, jumped, onTop }: Common, options: DiffOptions | null, onMissing?: () => boolean) {
  const host = useRef<HTMLDivElement>(null), view = useRef<DiffView | null>(null), top = useRef(tab.top), [made, setMade] = useState(0), [broken, setBroken] = useState<string | null>(null), latest = useRef(options)
  latest.current = options
  useEffect(() => { const f = () => setTheme(prefs.theme === 'dark' || (prefs.theme === 'system' && darkMode.matches)); f(); darkMode.addEventListener('change', f); return () => darkMode.removeEventListener('change', f) }, [prefs.theme])
  useEffect(() => {
    if (!options || !host.current) return
    let timer = 0, v: DiffView
    const note = () => { top.current = v.top(); onTop(tab, top.current) }
    try { v = createDiffView(host.current, { ...options, nav: options.nav && { ask: (...a) => latest.current?.nav?.ask(...a), hover: async (...a) => await latest.current?.nav?.hover(...a) ?? '' }, canAnchor: a => !!latest.current?.canAnchor?.(a), onAnchor: (a, extend) => latest.current?.onAnchor?.(a, extend), onScroll: () => { clearTimeout(timer); timer = window.setTimeout(note, 400) } }) } catch (e) { setBroken((e as Error).message); return }
    setBroken(null); view.current = v; v.setTop(top.current); setMade(n => n + 1)
    return () => { clearTimeout(timer); note(); v.dispose(); view.current = null }
  }, [options?.oldText, options?.newText, options?.rows, options?.layout, options?.fontSize, options?.gutter, !!options?.nav])
  useEffect(() => {
    if (!jump || !view.current || jumped.current >= jump.n) return       // each jump happens once, then the reader is free to move
    if (view.current.reveal(jump.at)) view.current.highlight({ start: jump.at, end: jump.at }); else if (onMissing?.()) return
    jumped.current = jump.n
  }, [jump, made])
  return { host, view, made, broken }
}

/** Ask AI about the selected lines: the button keeps the focus in the code, so that the editor still knows what is selected; `a` does the same. */
function useAsk(rev: Revision, tab: Tab, view: { current: DiffView | null }) {
  const [unselected, setUnselected] = useState(false)
  const ask = () => { const s = view.current?.selectedLines(); setUnselected(!s); if (s) askAbout(rev, selected(tab.path, tab.commit, s)) }
  useEffect(() => { addEventListener('rw-ask', ask); return () => removeEventListener('rw-ask', ask) })
  const button = <button title="Ask AI about the selected lines (a)" onMouseDown={e => e.preventDefault()} onClick={ask}>Ask AI</button>
  const notice = unselected && <p className="notice" role="alert">Select lines in the code first, then press Ask AI. <button onClick={() => setUnselected(false)}>Dismiss</button></p>
  return { button, notice }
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
  const { nav, panel } = useNav(p, !tab.commit || tab.commit.startsWith('since:'))   // a single commit's new side is not the version the server reads
  const options: DiffOptions | null = d && !d.unavailable ? { oldText: d.old_text, newText: d.new_text, rows: d.rows, language: languageOf(tab.path), layout: prefs.layout, fontSize: prefs.font_size, label: tab.path, looseContext: loose, canAnchor: can, onAnchor, nav } : null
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
  const asking = useAsk(rev, tab, view)

  return <section className="pane-frame" aria-label={`Changes in ${tab.path}`}>
    <div className="toolbar"><span className="path mono" title={tab.path}>{f?.status === 'renamed' && <span className="hint">{f.old_path} → </span>}<bdi>{tab.path}</bdi></span>{tab.commit && <span className="tag">{partial(tab.commit)}</span>}<span className="grow" />
      {!tab.commit && <label className="check"><input type="checkbox" checked={p.viewed} onChange={e => p.setViewed(e.target.checked)} /> Viewed</label>}
      <label className="check"><input type="checkbox" checked={loose} onChange={e => setLoose(e.target.checked)} /> Ignore whitespace</label>
      <div className="segmented" role="radiogroup" aria-label="Layout">{LAYOUTS.map(([k, name]) => <button key={k} role="radio" aria-checked={prefs.layout === k} onClick={() => save({ layout: k })}>{name}</button>)}</div>
      {options && asking.button}{f && !tab.commit && f.status !== 'deleted' && <button onClick={() => p.openFile(tab.path)}>Open file</button>}</div>
    {diff.error && <Failure error={diff.error} retry={() => diff.refetch()} />}
    {diff.isPending && <Busy>Loading the diff…</Busy>}
    {(d?.unavailable ?? broken) && <p className="notice">{d?.unavailable ?? broken}</p>}
    {d?.no_inline && <p className="notice">{d.no_inline}{!tab.commit && <> Comments on lines are off for this file.</>} <button onClick={p.writeGeneral}>Write a general draft</button></p>}
    {asking.notice}
    {refused && !d?.no_inline && <p className="notice" role="alert">{refused} <button onClick={p.writeGeneral}>Write a general draft</button> <button onClick={() => setRefused(null)}>Dismiss</button></p>}
    {!!elsewhere && <p className="notice">{elsewhere} {elsewhere === 1 ? 'comment is' : 'comments are'} on lines that this view shows differently. <button onClick={p.openFull}>Show all changes to this file</button></p>}
    {!!hidden && <p className="notice">{hidden} {hidden === 1 ? 'comment is' : 'comments are'} on removed lines, which this layout does not show.</p>}
    {f && !d?.unavailable && d!.rows.every(r => r[0] === 'ctx') && <p className="notice">{loose ? 'Only whitespace changed.' : f.status === 'renamed' ? 'Renamed without other changes.' : 'No lines changed.'}</p>}
    {panel}
    <div className="compare" style={{ '--split': `${prefs.split}%` } as CSSProperties}><div ref={host} className="editor" />
      {prefs.layout === 'split' && options && !broken && <Divider label="Resize the two sides" value={prefs.split} min={20} max={80} per={el => 100 / el.parentElement!.offsetWidth} reset={50} onChange={split => save({ split })} />}</div>
    {insets.map(i => createPortal(i.el, node(i.id), i.id))}
  </section>
}

export function FilePane(p: Common & { openCommit: (sha: string) => void }) {
  const { rev, tab, prefs } = p, [blame, setBlame] = useState(false), [history, setHistory] = useState(false), [outline, setOutline] = useState(false), { nav, panel, language } = useNav(p), file = useQuery({ queryKey: ['file', rev.id, tab.path], queryFn: () => get<{ text: string; unavailable?: string }>(`/revisions/${rev.id}/file` + query({ path: tab.path })) })
  const text = file.data?.text, rows = useRef<{ text: string; rows: Row[] } | null>(null)
  if (text !== undefined && rows.current?.text !== text) rows.current = { text, rows: Array.from({ length: text.split('\n').length - (text.endsWith('\n') || !text ? 1 : 0) }, (_, i): Row => ['ctx', i + 1, i + 1]) }
  const blamed = useQuery({ queryKey: ['blame', rev.id, tab.path], enabled: blame, queryFn: () => get<{ lines: string[]; commits: Record<string, { author: string; time: number; title: string }> }>(`/revisions/${rev.id}/blame` + query({ path: tab.path })) })
  const symbols = useQuery({ queryKey: ['outline', rev.id, tab.path], enabled: outline, queryFn: () => get<CodeSymbol[]>(`/revisions/${rev.id}/outline` + query({ path: tab.path })) })
  const log = useQuery({ queryKey: ['history', rev.id, tab.path], enabled: history, queryFn: () => get<{ commits: Commit[]; complete: boolean }>(`/revisions/${rev.id}/history` + query({ path: tab.path })) })
  // Blame is shown beside the line numbers: commit and author on the first line of each run.
  const gutter = useMemo(() => {
    const b = blame && blamed.data; if (!b) return undefined
    const width = String(b.lines.length).length
    return b.lines.map((sha, i) => ((sha === b.lines[i - 1] ? '' : `${short(sha)} ${b.commits[sha]?.author.slice(0, 14) ?? ''}`).padEnd(24) + String(i + 1).padStart(width)).replace(/ /g, '\u00a0'))
  }, [blame, blamed.data])
  const { host, view, broken } = useView(p, text !== undefined ? { oldText: text, newText: text, rows: rows.current!.rows, language: languageOf(tab.path), layout: 'file', fontSize: prefs.font_size, label: tab.path, gutter, nav } : null)
  const asking = useAsk(rev, tab, view)
  return <section className="pane-frame" aria-label={tab.path}>
    <div className="toolbar"><span className="path mono"><bdi>{tab.path}</bdi></span><span className="hint">Whole file at this version</span><span className="grow" />
      {text !== undefined && asking.button}{language && <button aria-pressed={outline} onClick={() => setOutline(!outline)}>Outline</button>}<button aria-pressed={blame} onClick={() => setBlame(!blame)}>Blame</button><button aria-pressed={history} onClick={() => setHistory(!history)}>History</button></div>
    {blame && blamed.error && <Failure error={blamed.error} />}{blame && blamed.isLoading && <Busy>Loading blame…</Busy>}
    {history && <div className="history">{log.error && <Failure error={log.error} />}{log.isLoading && <Busy>Loading history…</Busy>}
      {log.data && <><ul className="cards">{log.data.commits.map(c => <li key={c.sha}><button onClick={() => p.openCommit(c.sha)}><b>{c.title}</b><span className="hint"><span className="mono">{short(c.sha)}</span> {c.author}, {when(c.date)}</span></button></li>)}</ul>{!log.data.complete && <p className="hint">Only the latest 200 commits are listed.</p>}</>}</div>}
    {outline && <div className="history" role="region" aria-label="Outline">{symbols.error && <Failure error={symbols.error} />}{symbols.isLoading && <Busy>Asking the {language} language server. The first question takes longer.</Busy>}
      {symbols.data && (symbols.data.length ? <ul className="cards outline">{symbols.data.map((s, i) => <li key={i}><button style={{ paddingLeft: 8 + 16 * (s.depth ?? 0) }} onClick={() => p.goto({ path: tab.path, line: s.line })}><span><b className="mono">{s.name}</b> <span className="hint">{s.kind}, line {s.line}</span></span></button></li>)}</ul> : <p className="hint">Nothing to list.</p>)}</div>}
    {asking.notice}{panel}
    {file.error && <Failure error={file.error} retry={() => file.refetch()} />}{file.isPending && <Busy>Loading the file…</Busy>}{(file.data?.unavailable ?? broken) && <p className="notice">{file.data?.unavailable ?? broken}</p>}
    <div ref={host} className="editor" />
  </section>
}
