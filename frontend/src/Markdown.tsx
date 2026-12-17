import DOMPurify from 'dompurify'
import { Marked } from 'marked'
import { useMemo } from 'react'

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
export function Markdown({ text }: { text: string }) {
  const html = useMemo(() => purify.sanitize(marked.parse(text, { async: false }), RULES), [text])
  return <div className="markdown" dangerouslySetInnerHTML={{ __html: html }} />
}
