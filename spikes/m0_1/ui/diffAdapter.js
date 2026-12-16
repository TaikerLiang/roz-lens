// The ONLY module allowed to import Monaco. Public, typed API only (monaco.d.ts); no vs/** internals, no service overrides.
// Alignment comes from `rows`, computed by the server from git: [kind, old, new] with kind ctx|add|del. Monaco's differ is never used.
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js'
import 'monaco-editor/esm/vs/editor/editor.all.js'
import 'monaco-editor/esm/vs/basic-languages/java/java.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution.js'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker.js?worker'
self.MonacoEnvironment = { getWorker: () => new EditorWorker() }

const BASE = { readOnly: true, domReadOnly: true, automaticLayout: true, scrollBeyondLastLine: false, wordWrap: 'off', folding: false, minimap: { enabled: false }, lineNumbersMinChars: 6 }
const mark = kind => ({ isWholeLine: true, className: `row-${kind}`, marginClassName: `row-${kind}` })
const splitLines = t => { const l = t.split('\n'); if (l.at(-1) === '') l.pop(); return l }
const NUMS = new Set([monaco.editor.MouseTargetType.GUTTER_LINE_NUMBERS, monaco.editor.MouseTargetType.GUTTER_GLYPH_MARGIN, monaco.editor.MouseTargetType.GUTTER_LINE_DECORATIONS])

/** Throws if the rows do not describe the two texts exactly: the caller must then disable inline comments. */
export function checkRows(oldText, newText, rows) {
  const o = splitLines(oldText), n = splitLines(newText); let i = 0, j = 0
  for (const [k, a, b] of rows) {
    if (k !== 'add' && a !== ++i || k === 'add' && a !== null) throw new Error('canonical map mismatch (old)')
    if (k !== 'del' && b !== ++j || k === 'del' && b !== null) throw new Error('canonical map mismatch (new)')
    if (k === 'ctx' && o[i - 1] !== n[j - 1]) throw new Error('canonical map mismatch (context text)')
  }
  if (i !== o.length || j !== n.length) throw new Error('canonical map mismatch (length)')
  return [o, n]
}

export function createDiffView(host, { oldText, newText, rows, language, layout, onAnchor }) {
  const [o, n] = checkRows(oldText, newText, rows)
  const own = [], at = (ed, rowOf) => own.push(ed.onMouseDown(e => {
    if (!NUMS.has(e.target.type)) return                      // padding zones and text never produce an anchor
    const r = rowOf(e.target.position.lineNumber); if (r) onAnchor({ kind: r[0], old: r[1], new: r[2] })
  }))
  const make = (el, lines, opts, kinds) => {
    const m = monaco.editor.createModel(lines.map(l => l.replace(/\r$/, '')).join('\n'), language) // CRLF: \r is part of git's line, not a line break
    if (m.getLineCount() !== Math.max(lines.length, 1)) { m.dispose(); throw new Error('editor splits lines differently from git') }
    const ed = monaco.editor.create(el, { ...BASE, ...opts, model: m }); own.push(ed, m)
    ed.createDecorationsCollection(kinds.flatMap((k, i) => k === 'ctx' ? [] : [{ range: new monaco.Range(i + 1, 1, i + 1, 1), options: mark(k) }]))
    return ed
  }
  const dispose = () => { own.splice(0).forEach(d => d.dispose()); host.replaceChildren() }
  host.replaceChildren()
  try {
    if (layout === 'unified') {
      const text = rows.map(([k, a, b]) => k === 'del' ? o[a - 1] : n[b - 1]), w = String(Math.max(o.length, n.length)).length
      const pad = v => String(v ?? '').padStart(w, ' ')
      const ed = make(host, text, { lineNumbersMinChars: 2 * w + 3, lineNumbers: i => { const r = rows[i - 1]; return r ? `${pad(r[1])} ${pad(r[2])}` : '' } }, rows.map(r => r[0]))
      at(ed, i => rows[i - 1])
      return { layout, editors: { unified: ed }, dispose }
    }
    const els = ['old', 'new'].map((s, i) => { const d = document.createElement('div'); d.dataset.side = s; d.style.cssText = `position:absolute;top:0;bottom:0;width:50%;left:${i * 50}%`; return d })
    host.style.position = 'relative'; host.append(...els)
    const oldRows = rows.filter(r => r[1] !== null), newRows = rows.filter(r => r[2] !== null)
    const eo = make(els[0], o, {}, oldRows.map(r => r[0])), en = make(els[1], n, {}, newRows.map(r => r[0]))
    const zones = [[], []]; let dels = 0, adds = 0, lo = 0, ln = 0
    const flush = () => { if (dels !== adds) zones[+(dels > adds)].push({ afterLineNumber: dels > adds ? ln : lo, heightInLines: Math.abs(dels - adds) }); dels = adds = 0 }
    for (const [k, a, b] of rows) { if (k === 'ctx') flush(); else k === 'del' ? dels++ : adds++; lo = a ?? lo; ln = b ?? ln }
    flush()
    ;[eo, en].forEach((ed, i) => ed.changeViewZones(acc => zones[i].forEach(z => { const domNode = document.createElement('div'); domNode.className = 'pad'; acc.addZone({ ...z, domNode }) })))
    let busy = false
    const sync = (a, b) => own.push(a.onDidScrollChange(e => { if (busy) return; busy = true; b.setScrollPosition({ scrollTop: e.scrollTop, scrollLeft: e.scrollLeft }); busy = false }))
    sync(eo, en); sync(en, eo)
    at(eo, i => oldRows[i - 1]); at(en, i => newRows[i - 1])
    return { layout, editors: { old: eo, new: en }, dispose }
  } catch (e) { dispose(); throw e }
}
