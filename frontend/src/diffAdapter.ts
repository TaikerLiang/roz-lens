// The only module that imports Monaco, through its public API (AD-2). Rows computed from Git decide alignment and line identity;
// Monaco's own differ is never used (AD-1).
import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js'
import 'monaco-editor/esm/vs/editor/editor.all.js'
import 'monaco-editor/esm/vs/basic-languages/bat/bat.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/cpp/cpp.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/css/css.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/dockerfile/dockerfile.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/go/go.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/html/html.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/ini/ini.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/java/java.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/javascript/javascript.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/kotlin/kotlin.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/markdown/markdown.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/shell/shell.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/sql/sql.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/typescript/typescript.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/xml/xml.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/yaml/yaml.contribution.js'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker.js?worker'
import type { Layout, Row, Side } from './api'

self.MonacoEnvironment = { getWorker: () => new EditorWorker() }

const colors = (dark: boolean) => dark
  ? { 'editor.background': '#15191e', 'editorGutter.background': '#15191e', 'editorLineNumber.foreground': '#66717d', 'editorLineNumber.activeForeground': '#a9b4bf', 'editor.lineHighlightBorder': '#00000000' }
  : { 'editor.background': '#fdfcfa', 'editorGutter.background': '#fdfcfa', 'editorLineNumber.foreground': '#8d8a82', 'editorLineNumber.activeForeground': '#4a4842', 'editor.lineHighlightBorder': '#00000000' }
for (const dark of [false, true]) monaco.editor.defineTheme(dark ? 'rw-dark' : 'rw-light', { base: dark ? 'vs-dark' : 'vs', inherit: true, rules: [], colors: colors(dark) })
export const setTheme = (dark: boolean) => monaco.editor.setTheme(dark ? 'rw-dark' : 'rw-light')

const BY_EXTENSION: Record<string, string> = { json: 'javascript', yml: 'yaml', properties: 'ini', toml: 'ini', gradle: 'kotlin', pom: 'xml', mjs: 'javascript', jsx: 'javascript', tsx: 'typescript', pyi: 'python' }
export function languageOf(path: string) {
  const name = path.split('/').pop()!.toLowerCase(), ext = name.includes('.') ? name.split('.').pop()! : ''
  if (name.startsWith('dockerfile')) return 'dockerfile'
  return BY_EXTENSION[ext] ?? monaco.languages.getLanguages().find(l => l.extensions?.includes('.' + ext))?.id ?? 'plaintext'
}

type Editor = monaco.editor.IStandaloneCodeEditor
type LineOf = (row: Row) => number | null
export interface Anchor { side: Side; line: number }
export interface Inset extends Anchor { id: string; node: HTMLElement }
export interface DiffView {
  setInsets(insets: Inset[]): void
  highlight(range: { start: Anchor; end: Anchor } | null): void
  reveal(at: Anchor): boolean
  /** The row at the top, numbered the same way in every layout. */
  top(): number
  setTop(row: number): void
  /** The selected lines of the focused side. */
  selection(): { start: Anchor; end: Anchor } | null
  /** The same lines with their rows and text, for asking about them. */
  selectedLines(): { rows: Row[]; text: string[] } | null
  focus(): void
  dispose(): void
}
export interface DiffOptions {
  oldText: string; newText: string; rows: Row[]; language: string; layout: Layout; fontSize: number; label: string
  /** With whitespace ignored, unchanged rows may differ in whitespace. */
  looseContext?: boolean
  canAnchor?: (a: Anchor) => boolean
  onAnchor?: (a: Anchor, extend: boolean) => void
  onScroll?: () => void
  /** Replaces the line numbers of the full-file layout: one label per line of the new side. */
  gutter?: string[]
  /** Code navigation on the new side: positions are lines and columns of the new text. */
  nav?: { ask(kind: 'definition' | 'references' | 'callers', line: number, column: number): void; hover(line: number, column: number): Promise<string> }
}
const hovers = new WeakMap<monaco.editor.ITextModel, (line: number, column: number) => Promise<string> | undefined>()
// What a language server says is shown as plain text, whatever it contains.
monaco.languages.registerHoverProvider('*', { async provideHover(model, at) {
  const text = await hovers.get(model)?.(at.lineNumber, at.column); if (!text) return null
  const fence = '`'.repeat(Math.max(3, ...(text.match(/`+/g) ?? []).map(s => s.length + 1)))
  return { contents: [{ value: `${fence}\n${text}\n${fence}` }] }
} })
const QUESTIONS = [['definition', 'Go to definition', monaco.KeyCode.F12], ['references', 'Find references', monaco.KeyMod.Shift | monaco.KeyCode.F12], ['callers', 'Find callers', monaco.KeyMod.Shift | monaco.KeyMod.Alt | monaco.KeyCode.KeyH]] as const

const splitLines = (t: string) => { const l = t.split('\n'); if (l.at(-1) === '') l.pop(); return l }
/** Throws if the rows do not describe both texts exactly. */
function check(o: string[], n: string[], rows: Row[], loose: boolean) {
  let i = 0, j = 0
  const same = (a: string, b: string) => a === b || (loose && a.replace(/\s/g, '') === b.replace(/\s/g, ''))
  for (const [kind, a, b] of rows) {
    if (kind === 'add' ? a !== null : a !== ++i) throw new Error('The old side does not match Git.')
    if (kind === 'del' ? b !== null : b !== ++j) throw new Error('The new side does not match Git.')
    if (kind === 'ctx' && !same(o[i - 1], n[j - 1])) throw new Error('Unchanged lines do not match Git.')
  }
  if (i !== o.length || j !== n.length) throw new Error('The diff is incomplete.')
}
/** A row's identity for comments: its new line if it has one, otherwise its old line. */
const anchorOf = ([, a, b]: Row): Anchor => b !== null ? { side: 'new', line: b } : { side: 'old', line: a! }

export function createDiffView(host: HTMLElement, opt: DiffOptions): DiffView {
  const { rows, layout } = opt, o = splitLines(opt.oldText), n = splitLines(opt.newText)
  check(o, n, rows, !!opt.looseContext)
  const own: monaco.IDisposable[] = []
  const dispose = () => { own.splice(0).reverse().forEach(d => d.dispose()); host.replaceChildren() }
  const gutter = new Set<number>([monaco.editor.MouseTargetType.GUTTER_LINE_NUMBERS, monaco.editor.MouseTargetType.GUTTER_GLYPH_MARGIN, monaco.editor.MouseTargetType.GUTTER_LINE_DECORATIONS])

  function pane(el: HTMLElement, shown: Row[], text: string[], label: string, extra: monaco.editor.IStandaloneEditorConstructionOptions = {}, isNew = true) {
    // A carriage return before the newline is part of Git's line, not a line break of its own.
    const model = monaco.editor.createModel(text.map(l => l.replace(/\r$/, '')).join('\n'), opt.language)
    // Monaco turns bracket colours back on for every model whenever an editor is created or its options change, so they are turned off again each time.
    const plain = () => { if (model.getOptions().bracketPairColorizationOptions.enabled) model.updateOptions({ bracketColorizationOptions: { enabled: false, independentColorPoolPerBracketType: false } }) }
    plain()
    own.push(model, model.onDidChangeOptions(plain))
    if (model.getLineCount() !== Math.max(text.length, 1)) throw new Error('The editor splits lines differently from Git.')
    const ed = monaco.editor.create(el, { model, readOnly: true, domReadOnly: true, automaticLayout: true, scrollBeyondLastLine: false, wordWrap: 'off', folding: false, minimap: { enabled: false }, glyphMargin: true, lineDecorationsWidth: 18, lineNumbersMinChars: 4,
      fontSize: opt.fontSize, fontFamily: 'ui-monospace, "SF Mono", Menlo, "Ubuntu Mono", "DejaVu Sans Mono", monospace', renderLineHighlight: 'none', roundedSelection: false, occurrencesHighlight: 'off', selectionHighlight: false, matchBrackets: 'never', stickyScroll: { enabled: false }, links: false, hover: { enabled: !!opt.nav && isNew }, contextmenu: false, unicodeHighlight: { ambiguousCharacters: false }, ariaLabel: label, ...extra })
    own.push(ed)
    ed.createDecorationsCollection(shown.flatMap(([kind], i) => kind === 'ctx' ? [] : [{ range: new monaco.Range(i + 1, 1, i + 1, 1), options: { isWholeLine: true, className: `row-${kind}`, marginClassName: `row-${kind}`, linesDecorationsClassName: `sign-${kind}` } }]))
    const zoneTypes = new Set<number>([monaco.editor.MouseTargetType.GUTTER_VIEW_ZONE, monaco.editor.MouseTargetType.CONTENT_VIEW_ZONE, monaco.editor.MouseTargetType.OVERLAY_WIDGET])
    const hover = ed.createDecorationsCollection(), usable = (line: number) => { const r = shown[line - 1]; return r && opt.canAnchor?.(anchorOf(r)) ? anchorOf(r) : null }
    own.push(ed.onMouseMove(e => { const l = e.target.position?.lineNumber; hover.set(l && usable(l) && !zoneTypes.has(e.target.type) ? [{ range: new monaco.Range(l, 1, l, 1), options: { glyphMarginClassName: 'add-draft' } }] : []) }), ed.onMouseLeave(() => hover.clear()))
    own.push(ed.onMouseDown(e => {                      // padding and insets never produce an anchor
      if (!gutter.has(e.target.type) || !e.target.position) return
      const r = shown[e.target.position.lineNumber - 1]
      if (r) opt.onAnchor?.(anchorOf(r), e.event.shiftKey)
    }))
    if (opt.nav && isNew) {                              // only lines that exist in the new text can be asked about
      const nav = opt.nav, here = (p: monaco.IPosition | null) => { const r = p && shown[p.lineNumber - 1]; return r && r[2] !== null ? [r[2], p.column] as const : null }
      hovers.set(model, (line, column) => { const at = here({ lineNumber: line, column }); return at ? nav.hover(...at) : undefined })
      for (const [kind, label, key] of QUESTIONS) own.push(ed.addAction({ id: 'rw-' + kind, label, keybindings: [key], run: e => { const at = here(e.getPosition()); if (at) nav.ask(kind, ...at) } }))
      own.push(ed.onMouseDown(e => { const at = (e.event.metaKey || e.event.ctrlKey) && e.target.type === monaco.editor.MouseTargetType.CONTENT_TEXT ? here(e.target.position) : null; if (at) nav.ask('definition', ...at) }))
    }
    return ed
  }

  const panes: { ed: Editor; shown: Row[]; lineOf: LineOf; marks: monaco.editor.IEditorDecorationsCollection }[] = []
  const add = (ed: Editor, shown: Row[], lineOf: LineOf) => panes.push({ ed, shown, lineOf, marks: ed.createDecorationsCollection() })
  let visual: [Row | null, Row | null][] = []           // what sits beside what; null is padding
  host.replaceChildren()
  try {
    if (layout === 'split') {
      const els = (['old', 'new'] as const).map(side => { const d = document.createElement('div'); d.className = 'pane'; d.dataset.side = side; return d })
      host.append(...els)
      const left = rows.filter(r => r[1] !== null), right = rows.filter(r => r[2] !== null)
      add(pane(els[0], left, o, `${opt.label}, old version`, {}, false), left, r => r[1])
      add(pane(els[1], right, n, `${opt.label}, new version`), right, r => r[2])
      let dels: Row[] = [], adds: Row[] = []
      const flush = () => { for (let i = 0; i < Math.max(dels.length, adds.length); i++) visual.push([dels[i] ?? null, adds[i] ?? null]); dels = []; adds = [] }
      for (const r of rows) { if (r[0] === 'ctx') { flush(); visual.push([r, r]) } else (r[0] === 'del' ? dels : adds).push(r) }
      flush()
      let busy = false
      panes.forEach((p, i) => own.push(p.ed.onDidScrollChange(e => { if (busy) return; busy = true; panes[1 - i].ed.setScrollPosition({ scrollTop: e.scrollTop, scrollLeft: e.scrollLeft }); busy = false })))
    } else {
      const el = document.createElement('div'); el.className = 'pane'; el.dataset.side = layout; host.append(el)
      const gone = layout === 'file' && !n.length         // a deleted file has only an old side
      const shown = layout === 'unified' ? rows : rows.filter(r => gone ? r[1] !== null : r[2] !== null)
      const at = new Map(shown.map((r, i) => [r, i + 1])), width = String(Math.max(o.length, n.length)).length, pad = (v: number | null) => String(v ?? '').padStart(width, '\u2007')
      add(pane(el, shown, shown.map(r => r[2] !== null ? n[r[2] - 1] : o[r[1]! - 1]), opt.label, layout === 'unified' ? { lineNumbersMinChars: 2 * width + 2, lineNumbers: i => { const r = shown[i - 1]; return r ? `${pad(r[1])} ${pad(r[2])}` : '' } } : opt.gutter ? { lineNumbersMinChars: Math.max(...opt.gutter.map(g => g.length), 4) + 1, lineNumbers: i => opt.gutter![(shown[i - 1]?.[2] ?? 0) - 1] ?? '' } : {}, !gone), shown, r => at.get(r) ?? null)
      visual = shown.map(r => [r, r])
    }
  } catch (e) { dispose(); throw e }

  const rowAt = new Map<string, number>()
  rows.forEach((r, i) => { if (r[1] !== null) rowAt.set('old' + r[1], i); if (r[2] !== null) rowAt.set('new' + r[2], i) })
  const find = (a: Anchor) => rows[rowAt.get(a.side + a.line) ?? -1] as Row | undefined
  const visualIndex = new Map<Row, number>(); visual.forEach((v, i) => v.forEach(r => r && visualIndex.set(r, i)))
  const primary = panes.findLast(p => p.shown.length) ?? panes[0], rowIndex = new Map(rows.map((r, i) => [r, i]))
  own.push(primary.ed.onDidScrollChange(e => { if (e.scrollTopChanged) opt.onScroll?.() }))

  // Insets (threads, drafts) need a gap of equal height on every side so that rows stay aligned.
  /** Keeps the same line under the reader's eyes while gaps above it change. */
  const steady = (change: () => void) => {
    const ed = primary.ed, line = ed.getVisibleRanges()[0]?.startLineNumber ?? 1, offset = ed.getScrollTop() - ed.getTopForLineNumber(line)
    change(); ed.setScrollTop(ed.getTopForLineNumber(line) + offset)
  }
  let slots: { zoneIds: string[][]; widgets: [Editor, monaco.editor.IOverlayWidget][]; observer?: ResizeObserver } = { zoneIds: panes.map(() => []), widgets: [] }
  function clear() {
    slots.observer?.disconnect(); slots.widgets.forEach(([ed, w]) => ed.removeOverlayWidget(w))
    panes.forEach((p, i) => p.ed.changeViewZones(a => slots.zoneIds[i].forEach(id => a.removeZone(id))))
    slots = { zoneIds: panes.map(() => []), widgets: [] }
  }
  const setInsets = (insets: Inset[]) => steady(() => place(insets))
  function place(insets: Inset[]) {
    clear()
    const after = new Map<number, Inset[]>()
    for (const i of insets) { const r = find(i), v = r && visualIndex.get(r); if (v !== undefined) after.set(v, [...(after.get(v) ?? []), i]) }
    const zones = new Map<HTMLElement, { ed: Editor; id: string; zone: monaco.editor.IViewZone }[]>(), cards = new Map<HTMLElement, { ed: Editor }>()
    const observer = new ResizeObserver(entries => steady(() => {
      for (const p of panes) p.ed.changeViewZones(a => entries.forEach(e => zones.get(e.target as HTMLElement)?.filter(z => z.ed === p.ed).forEach(z => { z.zone.heightInPx = Math.ceil((e.target as HTMLElement).offsetHeight); a.layoutZone(z.id) })))
    }))
    slots.observer = observer
    panes.forEach((p, side) => p.ed.changeViewZones(acc => {
      let line = 0, pad = 0, ordinal = 0
      const put = (zone: monaco.editor.IViewZone) => { const id = acc.addZone(zone); slots.zoneIds[side].push(id); return id }
      const flush = () => { if (pad) { const d = document.createElement('div'); d.className = 'pad'; put({ afterLineNumber: line, heightInLines: pad, domNode: d, ordinal: ordinal++ }); pad = 0 } }
      visual.forEach((v, i) => {
        const r = v[layout === 'split' ? side : 0]
        if (r) { flush(); line = p.lineOf(r)!; ordinal = 0 } else pad++
        for (const inset of after.get(i) ?? []) {
          flush()
          const mine = layout !== 'split' || (inset.side === 'old' ? side === 0 : side === 1), domNode = document.createElement('div')
          domNode.className = mine ? '' : 'gap'
          const zone: monaco.editor.IViewZone = { afterLineNumber: line, heightInPx: inset.node.offsetHeight || 60, domNode, ordinal: ordinal++, suppressMouseDown: true, ...(mine ? { onDomNodeTop: top => { inset.node.style.top = top + 'px' } } : {}) }
          zones.set(inset.node, [...(zones.get(inset.node) ?? []), { ed: p.ed, id: put(zone), zone }])
          if (mine) cards.set(inset.node, { ed: p.ed })
        }
      })
      flush()
    }))
    for (const inset of insets) {
      const c = cards.get(inset.node); if (!c) continue
      const w = { getId: () => 'inset-' + inset.id, getDomNode: () => inset.node, getPosition: () => null }
      c.ed.addOverlayWidget(w); slots.widgets.push([c.ed, w]);
      // Cards lie above the editor, which would otherwise not see the wheel.
      inset.node.onwheel = e => {
        const box = (e.target as HTMLElement).closest('textarea, pre'), unit = e.deltaMode ? 20 : 1
        if (e.ctrlKey || (box && box.scrollHeight > box.clientHeight)) return
        e.preventDefault(); c.ed.setScrollPosition({ scrollTop: c.ed.getScrollTop() + e.deltaY * unit, scrollLeft: c.ed.getScrollLeft() + (box ? 0 : e.deltaX * unit) })
      }
      fit(c.ed, inset.node); observer.observe(inset.node)
    }
  }
  const fit = (ed: Editor, node: HTMLElement) => { const l = ed.getLayoutInfo(); node.style.left = l.contentLeft + 'px'; node.style.width = Math.max(120, l.contentWidth - l.verticalScrollbarWidth - 8) + 'px' }
  panes.forEach(p => own.push(p.ed.onDidLayoutChange(() => slots.widgets.forEach(([ed, w]) => fit(ed, w.getDomNode())))))
  own.push({ dispose: () => slots.observer?.disconnect() })
  setInsets([])

  return {
    setInsets, dispose, focus: () => primary.ed.focus(),
    highlight(range) {
      const a = range && find(range.start), b = range && find(range.end)
      const picked = a && b ? rows.slice(rows.indexOf(a), rows.indexOf(b) + 1) : []
      for (const p of panes) p.marks.set(picked.flatMap(r => { const l = p.lineOf(r); return l ? [{ range: new monaco.Range(l, 1, l, 1), options: { isWholeLine: true, className: 'row-picked', marginClassName: 'row-picked-margin' } }] : [] }))
    },
    reveal(at) {
      const r = find(at); if (!r) return false
      const p = panes.find(p => p.lineOf(r) !== null && (layout !== 'split' || (at.side === 'old') === (p === panes[0]))); if (!p) return false
      p.ed.revealLineInCenter(p.lineOf(r)!, monaco.editor.ScrollType.Immediate); return true
    },
    top: () => { const r = primary.shown[(primary.ed.getVisibleRanges()[0]?.startLineNumber ?? 1) - 1]; return r ? rowIndex.get(r)! + 1 : 1 },
    setTop(row) {
      const r = row > 1 && rows.slice(row - 1).find(r => primary.shown.includes(r))
      primary.ed.setScrollTop(r ? primary.ed.getTopForLineNumber(primary.lineOf(r)!) : 0)
    },
    selection() {
      const p = panes.find(p => p.ed.hasTextFocus()), s = p?.ed.getSelection(); if (!p || !s) return null
      const last = s.endLineNumber > s.startLineNumber && s.endColumn === 1 ? s.endLineNumber - 1 : s.endLineNumber
      const a = p.shown[s.startLineNumber - 1], b = p.shown[last - 1]
      return a && b ? { start: anchorOf(a), end: anchorOf(b) } : null
    },
    selectedLines() {
      const p = panes.find(p => p.ed.hasTextFocus()), s = p?.ed.getSelection(), model = p?.ed.getModel(); if (!p || !s || !model) return null
      const last = s.endLineNumber > s.startLineNumber && s.endColumn === 1 ? s.endLineNumber - 1 : s.endLineNumber, rows = p.shown.slice(s.startLineNumber - 1, last)
      return rows.length ? { rows, text: rows.map((_, i) => model.getLineContent(s.startLineNumber + i)) } : null
    },
  }
}
