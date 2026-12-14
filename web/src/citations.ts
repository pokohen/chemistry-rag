import MarkdownIt from 'markdown-it'
import type { Citation } from './api'

// No raw HTML, and no images: an answer (or a logged one reopened later) must not
// make the browser fetch an outside URL.
const markdown = new MarkdownIt({ html: false }).disable('image')

/**
 * Render an answer as HTML with clickable [n] footnotes.
 * The server gives each citation the character offset where its cited text
 * ends; the marker is moved to the end of that sentence so it never splits one.
 */
export function renderAnswer(answer: string, citations: Citation[]): string {
  if (!citations.length) return markdown.render(answer)
  const characters = Array.from(answer)
  const marks = new Map<number, number[]>()
  for (const cite of citations) {
    for (const offset of cite.offsets) {
      const end = sentenceEnd(characters, offset)
      const labels = marks.get(end) ?? []
      if (!labels.includes(cite.number)) marks.set(end, [...labels, cite.number])
    }
  }
  let text = ''
  let start = 0
  for (const [end, labels] of [...marks].sort(([a], [b]) => a - b)) {
    text += characters.slice(start, end).join('')
    text += labels.map(label => ` [\\[${label}\\]](#citation-${label})`).join('')
    start = end
  }
  return markdown.render(text + characters.slice(start).join(''))
}

export function sentenceEnd(characters: string[], offset: number): number {
  const prefix = characters.slice(0, offset).join('').trimEnd()
  if (/[.!?。！？][*_~"'”’)]*$/.test(prefix)) return Array.from(prefix).length
  const rest = characters.slice(offset).join('')
  // Lowercase list labels such as "a." can occur inside a single cited sentence.
  const end = rest.match(/(?:[가-힣\d)]|[a-z]{2})[.!?。！？]+[*_~"'”’)]*(?=\s|$)|\n/i)
  if (end?.index === undefined) return characters.length
  const through = end[0] === '\n' ? end.index : end.index + end[0].length
  return offset + Array.from(rest.slice(0, through).trimEnd()).length
}
