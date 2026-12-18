export type Side = 'old' | 'new'
export type Row = [kind: 'ctx' | 'add' | 'del', old: number | null, new_: number | null]
export type Layout = 'split' | 'unified' | 'file'
export interface Person { name: string; username: string }
export interface ChangedFile { path: string; old_path: string; new_path: string; status: 'added' | 'deleted' | 'renamed' | 'modified'; special: string | null; additions: number; deletions: number; binary: boolean }
export interface Commit { sha: string; author: string; date: string; title: string; body: string }
export interface Tab { kind: 'overview' | 'diff' | 'file'; path: string; commit: string | null; top: number }
export interface Revision {
  id: number; project: string; base_sha: string; start_sha: string; head_sha: string; version: number | null; latest: number; listed_by_gitlab: number
  mr: { iid: number; title: string; description: string | null; state: string; draft: boolean; source_branch: string; target_branch: string; web_url: string; created_at: string; updated_at: string; labels: string[]; author: Person; fork: boolean }
  revisions: { id: number; version: number | null; head_sha: string; base_sha: string; observed_at: string; drafts: number }[]
  files: ChangedFile[]; commits: Commit[]; viewed: string[]; tabs: { tabs: Tab[]; active: number } | null
}
export interface Diff { file: ChangedFile; unavailable?: string; old_text: string; new_text: string; rows: Row[]; no_inline: string | null; same: Record<Side, boolean>; anchors: Record<Side, [number, number][]> }
export interface Preferences { theme: 'system' | 'light' | 'dark'; layout: Layout; font_size: number; left: number; right: number; left_open: boolean; right_open: boolean; templates: { name: string; body: string }[] }
export interface Status { demo: boolean; url: string | null; ssh_host: string | null; token: boolean; can_remember: boolean }
export interface MrItem { iid: number; title: string; state: string; draft: boolean; source_branch: string; target_branch: string; updated_at: string; author: Person }
export interface Draft { id: number; revision_id: number; version: number | null; head_sha: string; path: string | null; start_side: Side; start_line: number; end_side: Side; end_line: number; excerpt: string | null; body: string; state: 'local' | 'sending' | 'unknown'; created_at: string; updated_at: string }
export interface Note { id: number; mine: boolean; author: Person; created_at: string; edited: boolean; body: string }
export interface Thread { id: string; kind: 'general' | 'inline' | 'outdated' | 'unplaced'; path?: string; line?: number; side?: Side; start_line?: number | null; resolvable: boolean; resolved: boolean; notes: Note[] }
export interface Navigation { enabled: boolean; reason: string | null; languages: string[] }
export interface Place { path: string; line: number; column: number; text: string; name?: string }
export interface Places { places: Place[]; total: number; outside: number }
export interface CodeSymbol extends Place { kind: string; container?: string; depth?: number }
/** The language whose server can answer questions about this file, if navigation is on for it. */
export const languageFor = (path: string, nav?: Navigation) => { const l = /\.pyi?$/i.test(path) ? 'python' : /\.java$/i.test(path) ? 'java' : ''; return nav?.languages.includes(l) ? l : null }
export interface Hit { path: string; line: number; column: number; text: string }
export interface Pipelines { pipeline: { id: number; status: string; sha: string; web_url: string } | null; for_this_revision: boolean; jobs_complete: boolean; jobs_problem: string | null; merge_result: boolean; jobs: { id: number; name: string; stage: string; status: string; web_url: string; allow_failure: boolean }[] }

export class ApiError extends Error { constructor(public status: number, public code: string, message: string) { super(message) } }

let csrf: string | null = null
let onSignedOut = () => {}
export const session = { set: (token: string | null) => { csrf = token }, whenEnded: (f: () => void) => { onSignedOut = f } }

export async function api<T = void>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response
  try {
    r = await fetch('/api' + path, { method, headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(csrf ? { 'X-CSRF-Token': csrf } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch { throw new ApiError(0, 'offline', 'Review Workbench is not running. Start it again in the terminal, then reload this page.') }
  if (r.status === 204) return undefined as T
  const data = await r.json()
  if (!r.ok) { if (data.error === 'session') onSignedOut(); throw new ApiError(r.status, data.error, data.message) }
  return data
}
export const get = <T,>(path: string) => api<T>('GET', path)
export const query = (params: Record<string, string | boolean | null | undefined>) => '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== false && v !== '').map(([k, v]) => [k, String(v)]))
