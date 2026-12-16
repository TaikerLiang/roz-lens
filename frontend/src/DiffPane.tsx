import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { get, query, type Diff, type Layout, type Preferences, type Revision, type Row, type Tab } from './api'
import { createDiffView, languageOf, setTheme, type DiffView } from './diffAdapter'
import { Busy, Failure } from './ui'

const darkMode = matchMedia('(prefers-color-scheme: dark)')
function useEditorTheme(theme: Preferences['theme']) {
  useEffect(() => { const f = () => setTheme(theme === 'dark' || (theme === 'system' && darkMode.matches)); f(); darkMode.addEventListener('change', f); return () => darkMode.removeEventListener('change', f) }, [theme])
}
const LAYOUTS: [Layout, string][] = [['split', 'Side by side'], ['unified', 'Unified'], ['file', 'Full file']]

export function DiffPane({ rev, tab, prefs, save, onTop, openFile }: { rev: Revision; tab: Tab; prefs: Preferences; save: (p: Partial<Preferences>) => void; onTop: (line: number) => void; openFile: (path: string) => void }) {
  const [loose, setLoose] = useState(false), host = useRef<HTMLDivElement>(null), view = useRef<DiffView | null>(null), [broken, setBroken] = useState<string | null>(null)
  const diff = useQuery({ queryKey: ['diff', rev.id, tab.path, tab.commit, loose], queryFn: () => get<Diff>(`/revisions/${rev.id}/diff` + query({ path: tab.path, commit: tab.commit, ignore_whitespace: loose })) })
  useEditorTheme(prefs.theme)
  const d = diff.data, top = useRef(tab.top)
  useEffect(() => {
    if (!d || d.unavailable || !host.current) return
    try { view.current = createDiffView(host.current, { oldText: d.old_text, newText: d.new_text, rows: d.rows, language: languageOf(tab.path), layout: prefs.layout, fontSize: prefs.font_size, label: tab.path, looseContext: loose }); setBroken(null) } catch (e) { setBroken((e as Error).message); return }
    const v = view.current; v.setTop(top.current)
    return () => { top.current = v.top(); onTop(top.current); v.dispose(); view.current = null }
    // onTop is only used on the way out
  }, [d, prefs.layout, prefs.font_size, loose, tab.path])
  const f = d?.file
  return <section className="pane-frame" aria-label={`Changes in ${tab.path}`}>
    <div className="toolbar"><span className="path mono" title={tab.path}>{f?.status === 'renamed' && <span className="hint">{f.old_path} → </span>}{tab.path}</span><span className="grow" />
      <label className="check"><input type="checkbox" checked={loose} onChange={e => setLoose(e.target.checked)} /> Ignore whitespace</label>
      <div className="segmented" role="radiogroup" aria-label="Layout">{LAYOUTS.map(([k, name]) => <button key={k} role="radio" aria-checked={prefs.layout === k} onClick={() => save({ layout: k })}>{name}</button>)}</div>
      {f && f.status !== 'deleted' && <button onClick={() => openFile(tab.path)}>Open file</button>}</div>
    {diff.error && <Failure error={diff.error} retry={() => diff.refetch()} />}
    {diff.isPending && <Busy>Loading the diff…</Busy>}
    {(d?.unavailable ?? broken) && <p className="notice">{d?.unavailable ?? broken}</p>}
    {d?.no_inline && <p className="notice">{d.no_inline} You can still write a general draft.</p>}
    <div ref={host} className="editor" />
  </section>
}

export function FilePane({ rev, tab, prefs, onTop }: { rev: Revision; tab: Tab; prefs: Preferences; onTop: (line: number) => void }) {
  const host = useRef<HTMLDivElement>(null), top = useRef(tab.top)
  const file = useQuery({ queryKey: ['file', rev.id, tab.path], queryFn: () => get<{ text: string; unavailable?: string }>(`/revisions/${rev.id}/file` + query({ path: tab.path })) })
  useEditorTheme(prefs.theme)
  useEffect(() => {
    if (!file.data || file.data.unavailable || !host.current) return
    const text = file.data.text, count = text.split('\n').length - (text.endsWith('\n') || !text ? 1 : 0)
    const v = createDiffView(host.current, { oldText: text, newText: text, rows: Array.from({ length: count }, (_, i): Row => ['ctx', i + 1, i + 1]), language: languageOf(tab.path), layout: 'file', fontSize: prefs.font_size, label: tab.path })
    v.setTop(top.current)
    return () => { top.current = v.top(); onTop(top.current); v.dispose() }
  }, [file.data, prefs.font_size, tab.path])
  return <section className="pane-frame" aria-label={tab.path}>
    <div className="toolbar"><span className="path mono">{tab.path}</span><span className="hint">at this revision</span></div>
    {file.error && <Failure error={file.error} retry={() => file.refetch()} />}{file.isPending && <Busy>Loading the file…</Busy>}{file.data?.unavailable && <p className="notice">{file.data.unavailable}</p>}
    <div ref={host} className="editor" />
  </section>
}
