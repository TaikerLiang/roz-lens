import * as monaco from 'monaco-editor/esm/vs/editor/editor.api.js'
import 'monaco-editor/esm/vs/editor/editor.all.js'
import 'monaco-editor/esm/vs/basic-languages/java/java.contribution.js'
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution.js'
import EditorWorker from 'monaco-editor/esm/vs/editor/editor.worker.js?worker'
import { LineRange } from 'monaco-editor/esm/vs/editor/common/core/ranges/lineRange.js'
import { DetailedLineRangeMapping } from 'monaco-editor/esm/vs/editor/common/diff/rangeMapping.js'
// Git-driven diff: internal Monaco service override (not public API), hunks = [oldStart, oldCount, newStart, newCount]
const hunks = new Map()
const gitProvider = { createDiffProvider: () => ({ onDidChange: () => ({ dispose() {} }), dispose() {}, setOptions() {},
  async computeDiff(o) { const h = hunks.get(o.uri.toString()) || []
    return { identical: !h.length, quitEarly: false, moves: [], changes: h.map(([a, b, c, d]) => new DetailedLineRangeMapping(LineRange.ofLength(a, b), LineRange.ofLength(c, d), undefined)) } } }) }
self.MonacoEnvironment = { getWorker: () => new EditorWorker() }
const el = document.getElementById('ed')
const T = monaco.editor.MouseTargetType
let diff, clicks = []
const models = new Map()
const model = (uri, text, lang) => {
  const u = monaco.Uri.parse(uri); let m = monaco.editor.getModel(u)
  if (!m) { m = monaco.editor.createModel(text, lang, u); models.set(uri, m) } return m
}
const settled = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))
let gd
window.spike = {
  async openGit(id, oldT, newT, h) {
    if (!gd) { const d = document.body.appendChild(document.createElement('div')); d.id = 'gd'; d.style.cssText = 'height:600px;width:1200px'; gd = monaco.editor.createDiffEditor(d, { readOnly: true }, { diffProviderFactoryService: gitProvider }) }
    hunks.set(`rw://${id}/old`, h); gd.setModel(null); gd.setModel({ original: model(`rw://${id}/old`, oldT, 'java'), modified: model(`rw://${id}/new`, newT, 'java') })
    const t0 = performance.now(); while (!(gd.getLineChanges() || []).length && performance.now() - t0 < 5000) await new Promise(r => setTimeout(r, 5))
    const r = gd.getLineChanges(); gd.setModel(null); return r
  },
  async open(id, oldT, newT, lang, opts = {}) {
    const t0 = performance.now()
    if (!diff) {
      diff = monaco.editor.createDiffEditor(el, { readOnly: true, originalEditable: false, automaticLayout: true, glyphMargin: true,
        lineNumbersMinChars: 6, useInlineViewWhenSpaceIsLimited: false, maxComputationTime: 5000, maxFileSize: 50 })
      const hook = (ed, side) => ed.onMouseDown(e => clicks.push({ side, type: T[e.target.type], line: e.target.position?.lineNumber ?? null, zone: e.target.detail?.viewZoneId ?? null, after: e.target.detail?.afterLineNumber ?? null }))
      hook(diff.getOriginalEditor(), 'old'); hook(diff.getModifiedEditor(), 'new')
    }
    diff.updateOptions({ renderSideBySide: true, ignoreTrimWhitespace: false, hideUnchangedRegions: { enabled: false }, ...opts })
    diff.setModel(null) // otherwise getLineChanges() can return the previous file's result
    diff.setModel({ original: model(`rw://${id}/old`, oldT, lang), modified: model(`rw://${id}/new`, newT, lang) })
    await settled(); const tPaint = performance.now() - t0
    // onDidUpdateDiff also fires for the empty pre-computation state, so wait for a real result
    while (oldT !== newT && !(diff.getLineChanges() || []).length && performance.now() - t0 < 30000) await new Promise(r => setTimeout(r, 5))
    await settled()
    return { paint: Math.round(tPaint), diff: Math.round(performance.now() - t0), changes: (diff.getLineChanges() || []).length }
  },
  opts: o => diff.updateOptions(o), changes: () => diff.getLineChanges(),
  reveal: (side, n) => (side === 'old' ? diff.getOriginalEditor() : diff.getModifiedEditor()).revealLineInCenter(n),
  clicks: () => clicks.splice(0), save: () => diff.saveViewState(), restore: s => diff.restoreViewState(s),
  top: () => diff.getModifiedEditor().getScrollTop(),
  gitDecorate(side, ls) { const ed = side === 'old' ? diff.getOriginalEditor() : diff.getModifiedEditor()
    ed.createDecorationsCollection(ls.map(l => ({ range: new monaco.Range(l, 1, l, 1), options: { isWholeLine: true, glyphMarginClassName: 'anchor' } }))) },
  async scroll(frames) { const ed = diff.getModifiedEditor(), h = ed.getScrollHeight(); const ts = []; let p = performance.now()
    for (let i = 0; i < frames; i++) { ed.setScrollTop(h * i / frames); await new Promise(requestAnimationFrame); const n = performance.now(); ts.push(n - p); p = n }
    ts.sort((a, b) => a - b); return { p50: +ts[frames >> 1].toFixed(1), p95: +ts[Math.floor(frames * .95)].toFixed(1), max: +ts.at(-1).toFixed(1) } },
  disposeAll() { diff.setModel(null); models.forEach(m => m.dispose()); models.clear() }
}
