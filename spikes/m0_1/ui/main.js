import { createDiffView } from './diffAdapter.js'
const host = document.getElementById('ed'); let view, got = []
const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))
window.spike = {
  async open(f, layout) { view?.dispose(); view = null; got = []; const t = performance.now()
    try { view = createDiffView(host, { ...f, layout, onAnchor: a => got.push(a) }) } catch (e) { return { error: e.message } }
    await frame(); return { ms: Math.round(performance.now() - t) } },
  // vertical position of every context row on both sides: equal <=> aligned
  misaligned: rows => rows.filter(r => r[0] === 'ctx' && view.editors.old.getTopForLineNumber(r[1]) !== view.editors.new.getTopForLineNumber(r[2])).length,
  async show(ed, line) { view.editors[ed].revealLineInCenter(line, 1); await frame(); got = []
    const e = view.editors[ed], p = e.getScrolledVisiblePosition({ lineNumber: line, column: 1 }), b = e.getDomNode().getBoundingClientRect(), l = e.getLayoutInfo()
    return [b.left + l.lineNumbersLeft + l.lineNumbersWidth / 2, b.top + p.top + p.height / 2] },
  got: () => got, tops: () => Object.values(view.editors).map(e => e.getScrollTop()), zone: () => { const b = document.querySelector('.pad')?.getBoundingClientRect(); return b && [b.left + 40, b.top + b.height / 2] },
  async scroll(n) { const e = Object.values(view.editors).at(-1), h = e.getScrollHeight(), t = []; let p = performance.now()
    for (let i = 0; i < n; i++) { e.setScrollTop(h * i / n); await new Promise(requestAnimationFrame); const q = performance.now(); t.push(q - p); p = q }
    return +t.sort((a, b) => a - b)[Math.floor(n * .95)].toFixed(1) }
}
