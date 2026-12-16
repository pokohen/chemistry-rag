import type { Attempt, Citation, HistoryExchange, Hit, PageView, Retrieval, Usage, Verification } from './api'

/** An earlier attempt the evaluation sent back to be answered again. */
export interface PreviousAttempt {
  answer: string
  verification?: Verification
  retry: Attempt
}

/** One question and its answer in this page session (kept only in memory). */
export interface Exchange extends HistoryExchange {
  id: number
  completed?: boolean
  /** Set when the server reused an earlier answer for a repeated question. */
  duplicateOf?: number
  turn: number
  hits: Hit[]
  /** The search finished (its result may be empty), as opposed to stopped or failed before it. */
  searched?: boolean
  citations: Citation[]
  pages: PageView[]
  usage?: Usage
  verification?: Verification
  notice?: string
  viewing?: PageView
  retrieval?: Retrieval
  /** Set while the graph writes another attempt; earlier attempts are kept for comparison. */
  retrying?: Attempt
  previous?: PreviousAttempt[]
}
