import DOMPurify from 'dompurify'
import { Marked } from 'marked'
import { useLayoutEffect, useMemo, useRef } from 'react'

// Comments are written by other people. They may format text and link to web pages, nothing else: no styles, forms, frames or remote images.
const escape = (s: string) => s.replace(/[&<>"]/g, c => `&#${c.charCodeAt(0)};`)
const marked = new Marked({ gfm: true, breaks: true, renderer: {
  image: ({ href, text }) => `<a href="${escape(href)}">Image: ${escape(text || href)}</a>`,
  checkbox: ({ checked }) => (checked ? '☑ ' : '☐ '),
} })
const purify = DOMPurify(window)
purify.addHook('afterSanitizeAttributes', el => {
  if (el.hasAttribute('class') && !(el.tagName === 'CODE' && /^language-[\w:+-]+$/.test(el.className))) el.removeAttribute('class')
  if (el.tagName === 'A') { el.setAttribute('target', '_blank'); el.setAttribute('rel', 'noopener noreferrer') }
})
const RULES = {
  ALLOWED_TAGS: ['a', 'b', 'blockquote', 'br', 'code', 'del', 'details', 'em', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'i', 'kbd', 'li', 'ol', 'p', 'pre', 's', 'strong', 'sub', 'summary', 'sup', 'table', 'tbody', 'td', 'th', 'thead', 'tr', 'ul'],
  ALLOWED_ATTR: ['href', 'title', 'class', 'start'], ALLOW_DATA_ATTR: false, ALLOW_ARIA_ATTR: false, ALLOWED_URI_REGEXP: /^(?:https?|mailto):/i,
}
/** Adds a name and a Copy button to each code block, the same wherever Markdown is shown (issue #33). The HTML is the sanitised Markdown; only text and a button are added. */
function decorate(root: HTMLElement) {
  for (const pre of root.querySelectorAll<HTMLElement>('pre')) {
    if (pre.parentElement?.classList.contains('code')) continue
    const code = pre.querySelector('code'), language = /\blanguage-([\w:+-]+)/.exec(code?.className ?? '')?.[1] ?? 'code', suggestion = language.startsWith('suggestion')
    const box = document.createElement('div'), head = document.createElement('div'), name = document.createElement('span'), copy = document.createElement('button')
    box.className = 'code'; head.className = 'code-head'; name.textContent = suggestion ? 'Suggested change' : language; if (suggestion) name.className = 'suggested'; copy.type = 'button'; copy.className = 'quiet'; copy.textContent = 'Copy'; copy.setAttribute('aria-label', `Copy the ${suggestion ? 'suggested change' : language + ' code'}`)
    copy.onclick = () => navigator.clipboard.writeText((code ?? pre).textContent ?? '').then(() => { copy.textContent = 'Copied'; setTimeout(() => { copy.textContent = 'Copy' }, 1500) }, () => { copy.textContent = 'Could not copy' })
    head.append(name, copy); pre.replaceWith(box); box.append(head, pre)
  }
}
export function Markdown({ text }: { text: string }) {
  const html = useMemo(() => purify.sanitize(marked.parse(text, { async: false }), RULES), [text]), root = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => decorate(root.current!), [html])  // before paint, so a card's height does not change after it is shown
  return <div className="markdown" ref={root} dangerouslySetInnerHTML={{ __html: html }} />
}
