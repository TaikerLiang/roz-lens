import { useMemo, useState, type ReactNode } from 'react'
import { moveFocus } from './ui'

interface Dir<T> { name: string; path: string; dirs: Map<string, Dir<T>>; files: { name: string; item: T }[] }

function build<T extends { path: string }>(items: T[]) {
  const root: Dir<T> = { name: '', path: '', dirs: new Map(), files: [] }
  for (const item of items) {
    const parts = item.path.split('/'), name = parts.pop()!; let d = root
    for (const p of parts) { if (!d.dirs.has(p)) d.dirs.set(p, { name: p, path: d.path + p + '/', dirs: new Map(), files: [] }); d = d.dirs.get(p)! }
    d.files.push({ name, item })
  }
  return root
}
const byName = (a: { name: string }, b: { name: string }) => a.name.localeCompare(b.name)

/** The order in which the tree lists files: folders first at every level. */
export function inTreeOrder<T extends { path: string }>(items: T[]): T[] {
  const walk = (d: Dir<T>): T[] => [...[...d.dirs.values()].sort(byName).flatMap(walk), ...d.files.sort(byName).map(f => f.item)]
  return walk(build(items))
}

/** Files grouped by folder. Folders holding only one folder are joined into a single row. */
export function Tree<T extends { path: string }>({ items, label, startOpen, selected, onOpen, extra }: { items: T[]; label: string; startOpen: boolean; selected?: string; onOpen: (item: T) => void; extra?: (item: T) => ReactNode }) {
  const root = useMemo(() => build(items), [items])
  const [toggled, setToggled] = useState<Set<string>>(new Set())
  const flip = (p: string) => setToggled(s => { const n = new Set(s); if (!n.delete(p)) n.add(p); return n })
  const render = (d: Dir<T>, depth: number): ReactNode => <>
    {[...d.dirs.values()].sort(byName).map(first => {
      let dir = first, name = first.name
      while (dir.dirs.size === 1 && !dir.files.length) { dir = [...dir.dirs.values()][0]; name += '/' + dir.name }
      const open = toggled.has(dir.path) !== startOpen
      return <div key={dir.path} role="none">
        <button data-row role="treeitem" aria-expanded={open} aria-level={depth} className="row dir" style={{ paddingLeft: depth * 12 - 4 }} title={dir.path} onClick={() => flip(dir.path)}
          onKeyDown={e => { if ((e.key === 'ArrowRight' && !open) || (e.key === 'ArrowLeft' && open)) flip(dir.path) }}><span className="twist" aria-hidden>{open ? '▾' : '▸'}</span><span className="name">{name}</span></button>
        {open && <div role="group">{render(dir, depth + 1)}</div>}
      </div>
    })}
    {d.files.sort(byName).map(({ name, item }) => <div key={item.path} role="none" className={'line' + (selected === item.path ? ' selected' : '')}>
      <button data-row role="treeitem" aria-level={depth} aria-selected={selected === item.path} className="row" style={{ paddingLeft: depth * 12 + 10 }} title={item.path} onClick={() => onOpen(item)}><span className="name">{name}</span></button>{extra?.(item)}
    </div>)}
  </>
  return <div role="tree" aria-label={label} className="tree" onKeyDown={moveFocus}>{render(root, 1)}</div>
}
