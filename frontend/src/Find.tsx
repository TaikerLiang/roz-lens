import { useQuery } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { get, query, type ChangedFile, type CodeSymbol, type Hit } from './api'
import { Busy, Failure, moveFocus } from './ui'

export interface Search { q: string; regex: boolean; case: boolean; glob: string }
export function SearchPanel({ id, value, onChange, open, languages }: { id: number; value: Search; onChange: (s: Search) => void; open: (h: { path: string; line: number }) => void; languages: string[] }) {
  const [form, setForm] = useState(value), input = useRef<HTMLInputElement>(null), [kind, setKind] = useState(''), [name, setName] = useState('')
  const symbols = useQuery({ queryKey: ['symbols', id, kind, name], enabled: !!kind && !!name, queryFn: () => get<CodeSymbol[]>(`/revisions/${id}/symbols` + query({ q: name, language: kind })) })
  useEffect(() => { input.current?.select() }, [])
  const found = useQuery({ queryKey: ['search', id, value], enabled: !!value.q, queryFn: () => get<{ hits: Hit[]; truncated: boolean }>(`/revisions/${id}/search` + query({ ...value })) })
  const files = useMemo(() => { const m = new Map<string, Hit[]>(); found.data?.hits.forEach(h => m.set(h.path, [...(m.get(h.path) ?? []), h])); return [...m] }, [found.data])
  if (kind) return <div className="search">
    <form onSubmit={e => { e.preventDefault(); setName(form.q) }}>
      <select aria-label="Search for" value={kind} onChange={e => setKind(e.target.value)}><option value="">Text</option>{languages.map(l => <option key={l} value={l}>{l[0].toUpperCase() + l.slice(1)} symbols</option>)}</select>
      <input aria-label="Symbol name" placeholder="Class, function or method name" value={form.q} onChange={e => setForm({ ...form, q: e.target.value })} autoFocus spellCheck={false} />
      <div className="inline"><span className="grow" /><button disabled={!form.q}>Search</button></div>
    </form>
    {symbols.error && <Failure error={symbols.error} />}{symbols.isLoading && <Busy>Asking the {kind} language server. The first question takes longer.</Busy>}
    {symbols.data && <p className="hint summary" role="status">{symbols.data.length ? `${symbols.data.length >= 500 ? 'First ' : ''}${symbols.data.length} ${symbols.data.length === 1 ? 'symbol' : 'symbols'}` : 'No symbols found.'}</p>}
    <div onKeyDown={moveFocus}>{symbols.data?.map((s, i) => <button data-row className="hit" key={i} onClick={() => open(s)} title={`${s.path}:${s.line}`}><b>{s.name}</b> <span className="hint">{s.kind}{s.container ? ` in ${s.container}` : ''}, {s.path.split('/').pop()}:{s.line}</span></button>)}</div>
  </div>
  return <div className="search">
    <form onSubmit={e => { e.preventDefault(); onChange(form) }}>
      {!!languages.length && <select aria-label="Search for" value={kind} onChange={e => setKind(e.target.value)}><option value="">Text</option>{languages.map(l => <option key={l} value={l}>{l[0].toUpperCase() + l.slice(1)} symbols</option>)}</select>}
      <input ref={input} aria-label="Search all files" placeholder="Search all files" value={form.q} onChange={e => setForm({ ...form, q: e.target.value })} autoFocus spellCheck={false} />
      <input aria-label="Only in paths" placeholder="Only in paths, such as *.java or src/**" value={form.glob} onChange={e => setForm({ ...form, glob: e.target.value })} spellCheck={false} />
      <div className="inline"><label className="check"><input type="checkbox" checked={form.case} onChange={e => setForm({ ...form, case: e.target.checked })} /> Match case</label><label className="check"><input type="checkbox" checked={form.regex} onChange={e => setForm({ ...form, regex: e.target.checked })} /> Regex</label><span className="grow" /><button disabled={!form.q}>Search</button></div>
    </form>
    {found.error && <Failure error={found.error} />}{found.isLoading && <Busy>Searching…</Busy>}
    {found.data && <p className="hint summary" role="status">{found.data.hits.length ? `${found.data.truncated ? 'First ' : ''}${found.data.hits.length} ${found.data.hits.length === 1 ? 'match' : 'matches'} in ${files.length} ${files.length === 1 ? 'file' : 'files'}` : 'No matches.'}</p>}
    <div onKeyDown={moveFocus}>{files.map(([path, hits]) => <section key={path}><h3 title={path}>{path.split('/').pop()} <span className="hint">{path.split('/').slice(0, -1).join('/')}</span></h3>
      {hits.map(h => <button data-row className="hit" key={h.line} onClick={() => open(h)}><span className="hint">{h.line}</span> {h.text.trim().slice(0, 200)}</button>)}</section>)}</div>
  </div>
}

/** Letters must appear in order. Matches in the file name, and in a run, rank higher. */
export function score(path: string, want: string) {
  const p = path.toLowerCase(), name = p.lastIndexOf('/') + 1; let at = -1, total = 0
  for (const c of want) { const next = p.indexOf(c, at + 1); if (next < 0) return -1; total += next === at + 1 ? 3 : 1; at = next }
  const inName = p.indexOf(want, name)
  return total + (inName >= 0 ? 100 + (inName === name ? 50 : 0) : p.includes(want) ? 40 : 0) - path.length / 200
}
export function QuickOpen({ id, changed, open, close }: { id: number; changed: ChangedFile[]; open: (path: string, full: boolean) => void; close: () => void }) {
  const [text, setText] = useState(''), [at, setAt] = useState(0), dialog = useRef<HTMLDialogElement>(null)
  const tree = useQuery({ queryKey: ['tree', id], queryFn: () => get<{ path: string }[]>(`/revisions/${id}/tree`) })
  useEffect(() => dialog.current?.showModal(), [])
  const isChanged = useMemo(() => new Set(changed.map(f => f.path)), [changed])
  const found = useMemo(() => {
    const want = text.toLowerCase().replace(/\s/g, ''), all = [...new Set([...isChanged, ...(tree.data ?? []).map(f => f.path)])]
    return want ? all.map(p => [score(p, want) + (isChanged.has(p) ? 5 : 0), p] as const).filter(([s, p]) => score(p, want) >= 0 && s > -1).sort((a, b) => b[0] - a[0]).slice(0, 50).map(x => x[1]) : all.slice(0, 50)
  }, [text, tree.data, isChanged])
  const pick = (path: string, full: boolean) => { close(); open(path, full || !isChanged.has(path)) }
  return <dialog ref={dialog} className="quick" onClose={close} aria-label="Open a file">
    <input role="combobox" aria-expanded aria-controls="quick-list" aria-activedescendant={found[at] && 'quick-' + at} aria-label="File name" placeholder="File name" value={text} spellCheck={false} onChange={e => { setText(e.target.value); setAt(0) }}
      onKeyDown={e => { const d = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (d) { e.preventDefault(); setAt(Math.max(0, Math.min(found.length - 1, at + d))) } if (e.key === 'Enter' && found[at]) { e.preventDefault(); pick(found[at], e.metaKey || e.ctrlKey) } }} />
    {tree.error && <Failure error={tree.error} />}
    <ul id="quick-list" role="listbox">{found.map((p, i) => <li key={p} id={'quick-' + i} role="option" aria-selected={i === at} ref={el => { if (i === at) el?.scrollIntoView({ block: 'nearest' }) }} onClick={e => pick(p, e.metaKey || e.ctrlKey)}><b>{p.split('/').pop()}</b> <span className="hint">{p.split('/').slice(0, -1).join('/')}</span>{isChanged.has(p) && <span className="tag">Changed</span>}</li>)}</ul>
    <p className="hint">Changed files open as a diff. Hold Ctrl or Cmd to open the whole file.</p>
  </dialog>
}

export type Command = [name: string, keys: string, run: () => void]
/** Every action by name, for the keyboard. */
export function Palette({ commands, close }: { commands: Command[]; close: () => void }) {
  const [text, setText] = useState(''), [at, setAt] = useState(0), dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => dialog.current?.showModal(), [])
  const found = useMemo(() => { const want = text.toLowerCase().replace(/\s/g, ''); return want ? commands.map(c => [score(c[0], want), c] as const).filter(x => x[0] >= 0).sort((a, b) => b[0] - a[0]).map(x => x[1]) : commands }, [text, commands])
  const pick = (c: Command) => { close(); c[2]() }
  return <dialog ref={dialog} className="quick" onClose={close} aria-label="Commands">
    <input role="combobox" aria-expanded aria-controls="palette-list" aria-activedescendant={found[at] && 'palette-' + at} aria-label="Command" placeholder="What do you want to do?" value={text} spellCheck={false} onChange={e => { setText(e.target.value); setAt(0) }}
      onKeyDown={e => { const d = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (d) { e.preventDefault(); setAt(Math.max(0, Math.min(found.length - 1, at + d))) } if (e.key === 'Enter' && found[at]) { e.preventDefault(); pick(found[at]) } }} />
    <ul id="palette-list" role="listbox">{found.map((c, i) => <li key={c[0]} id={'palette-' + i} role="option" aria-selected={i === at} ref={el => { if (i === at) el?.scrollIntoView({ block: 'nearest' }) }} onClick={() => pick(c)}><b>{c[0]}</b><span className="hint" />{c[1] && <kbd>{c[1]}</kbd>}</li>)}</ul>
  </dialog>
}

const KEYS = [['Ctrl/Cmd + P', 'Open a file by name'], ['Ctrl/Cmd + Shift + P, or F1', 'Run any command by name'], ['Ctrl/Cmd + Shift + F', 'Search all files'], ['[ and ]', 'Previous and next changed file'], ['Alt + ← and Alt + →', 'Go back to where you were before a jump, and forward again'], ['u and Shift + U', 'Next and previous file not yet viewed'], ['d and Shift + D', 'Next and previous open discussion'], ['v', 'Mark the file viewed or not viewed'], ['c', 'Draft a comment on the selected lines'], ['a', 'Ask AI about the selected lines, in the Chat tab'], ['?', 'Show this list']]
const NAV_KEYS = [['F12, or Ctrl/Cmd + click', 'Go to definition'], ['Shift + F12', 'Find references'], ['Shift + Alt + H', 'Find callers'], ['Hold the pointer over a name', 'Show its type and documentation']]
export function Help({ close, navigation }: { close: () => void; navigation: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => dialog.current?.showModal(), [])
  return <dialog ref={dialog} onClose={close} aria-labelledby="keys"><h2 id="keys">Keyboard shortcuts</h2><table><tbody>{[...KEYS, ...(navigation ? NAV_KEYS : [])].map(([k, what]) => <tr key={k}><th scope="row"><kbd>{k}</kbd></th><td>{what}</td></tr>)}</tbody></table><button onClick={close}>Close</button></dialog>
}
