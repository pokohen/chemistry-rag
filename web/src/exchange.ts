import type { Citation, HistoryExchange, Hit, PageView, Retrieval, Usage, Verification } from './api'

/** One question and its answer in this page session (kept only in memory). */
export interface Exchange extends HistoryExchange {
  id: number
  completed?: boolean
  /** Set when the server reused an earlier answer for a repeated question. */
  duplicateOf?: number
  turn: number
  hits: Hit[]
  citations: Citation[]
  pages: PageView[]
  usage?: Usage
  verification?: Verification
  notice?: string
  viewing?: PageView
  retrieval?: Retrieval
}
