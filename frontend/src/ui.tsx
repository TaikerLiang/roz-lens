import { useEffect, useState, type ReactNode } from 'react'
import { ApiError } from './api'

export const Failure = ({ error, retry }: { error: unknown; retry?: () => void }) => (
  <div className="notice bad" role="alert"><p>{error instanceof Error ? error.message : 'Something went wrong.'}</p>{retry && <button onClick={retry}>Try again</button>}</div>
)
export const Busy = ({ children }: { children: ReactNode }) => <p className="busy" role="status">{children}</p>
export const short = (sha: string) => sha.slice(0, 8)
/** Names a partial view: one commit, or everything since an earlier version. */
export const partial = (commit: string) => commit.startsWith('since:') ? `Since ${short(commit.slice(6))}` : `Commit ${short(commit)}`
export const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
export const isCode = (e: unknown, code: string) => e instanceof ApiError && e.code === code

/** A bar dragged, or moved with the arrow keys, to resize what is beside it. The value is in whole pixels unless `per` gives the
 * value's unit per pixel; a double click restores `reset`. */
export function Divider({ label, value, min, max, onChange, flip, per, reset }: { label: string; value: number; min: number; max: number; onChange: (v: number) => void; flip?: boolean; per?: (el: HTMLElement) => number; reset?: number }) {
  const clamp = (v: number) => { v = Math.max(min, Math.min(max, v)); return per ? Math.round(v * 10) / 10 : Math.round(v) }, unit = (el: HTMLElement) => (flip ? -1 : 1) * (per?.(el) ?? 1)
  return <div className="divider" role="separator" aria-orientation="vertical" aria-label={label} aria-valuenow={value} aria-valuemin={min} aria-valuemax={max} tabIndex={0}
    onKeyDown={e => { const d = { ArrowLeft: -20, ArrowRight: 20 }[e.key]; if (d) onChange(clamp(value + d * unit(e.currentTarget))) }} onDoubleClick={reset === undefined ? undefined : () => onChange(reset)}
    onPointerDown={e => { const x = e.clientX, el = e.currentTarget, u = unit(el); el.setPointerCapture(e.pointerId); el.onpointermove = m => onChange(clamp(value + (m.clientX - x) * u)); el.onpointerup = () => { el.onpointermove = null } }} />
}

export function useHash() {
  const [hash, set] = useState(location.hash)
  useEffect(() => { const f = () => set(location.hash); addEventListener('hashchange', f); return () => removeEventListener('hashchange', f) }, [])
  return hash
}

/** Arrow keys move between the rows of a list or tree. */
export function moveFocus(e: React.KeyboardEvent<HTMLElement>) {
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]; if (!step) return
  const all = [...e.currentTarget.querySelectorAll<HTMLElement>('[data-row]')], i = all.indexOf(document.activeElement as HTMLElement)
  if (all.length) { e.preventDefault(); all[Math.max(0, Math.min(all.length - 1, i + step))].focus() }
}

/** The product's icon and name. `large` is for the screens before the app can be used. */
export const Brand = ({ large }: { large?: boolean }) => <div className={large ? 'brand large' : 'brand'}><img src="/roz-lens-icon.svg" alt="" /><strong>Roz Lens</strong></div>
