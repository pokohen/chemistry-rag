export type ImageMode = 'off' | 'auto' | 'tool'
export type RetrievalMode = 'basic' | 'translate' | 'rerank'
/** The settings an answer was actually produced with, echoed by the server. */
export interface AnswerSettings {
  image_mode: ImageMode
  verify: boolean
  retrieval_mode: RetrievalMode
  k: number
  /** Server-side reranker, only in "rerank" mode; absent on older answers. */
  reranker?: string
}
export interface HistoryExchange {
  question: string
  answer: string
  image_mode: ImageMode
  settings?: AnswerSettings
}
export interface DocumentInfo {
  name?: string
  id: number
  file: string
  pages: number
  chunks: number
  figure_pages: number
  sections: string[]
  status: 'indexing' | 'ready' | 'error'
}

export interface Page {
  name?: string
  document_id: number
  file: string
  page: number
}

export interface PageView extends Page { mode: 'auto' | 'tool' }

export interface Citation extends Page {
  number: number
  document_index: number
  pages: [number, number]
  section: string | null
  text: string
  offsets: number[]
}

export interface Hit {
  name?: string
  chunk_id: number
  document_id: number
  filename: string
  locator: { page: number; pages?: [number, number]; section?: string }
  text: string
  bm25_rank: number | null
  vec_rank: number | null
  rrf: number
  rrf_rank?: number | null
  rerank_score?: number | null
  rerank_rank?: number | null
}

/** How the hits were found: the English rendering and the cost of translate/rerank. */
export interface RetrievalReport {
  mode: RetrievalMode
  english: string
  translate_ms: number
  rerank_ms: number
  /** Which reranker ran in "rerank" mode: Claude, bge-m3, or bge-m3 then Claude. */
  reranker?: 'sonnet' | 'm3' | 'm3_sonnet'
  m3_ms?: number
  /** Stages that failed and were bypassed, e.g. ["rerank"]. */
  fallbacks: string[]
  usage: Record<string, Record<string, number>>
}
export type Retrieval =
  | { status: 'running'; mode: RetrievalMode }
  | ({ status: 'done' } & RetrievalReport)

type TokenUsage = Pick<Usage, 'input_tokens' | 'output_tokens' | 'cache_read_input_tokens' | 'cache_creation_input_tokens'>

/** Whole-answer scores from the evaluation step, 1 (poor) to 5 (excellent). */
export interface Scores { relevance: number; completeness: number; clarity: number }

/** What the question log keeps of one attempt's evaluation. */
export interface EvaluationSummary {
  attempt: number
  status: 'done' | 'error'
  overall?: 'ok' | 'check'
  groundedness?: number
  scores?: Scores
  comment?: string
  claims?: number
  flagged?: { text: string; verdict: Claim['verdict'] }[]
}

export interface Usage {
  duplicate?: boolean
  /** How many times the answer was written (2 when the evaluation asked for a retry). */
  attempts?: number
  cost_usd?: number
  partial?: boolean
  stages?: Record<string, Partial<TokenUsage>>
  evaluations?: EvaluationSummary[]
  settings?: AnswerSettings | null
  retrieval?: RetrievalReport
  turns: number
  viewed: PageView[]
  input_tokens: number
  output_tokens: number
  cache_read_input_tokens: number
  cache_creation_input_tokens: number
  elapsed: number
  time_to_first_token: number | null
}

export interface Claim {
  text: string
  verdict: 'supported' | 'unsupported' | 'sources_conflict' | 'knowledge_conflict'
  reason: string
  sources: string[]
}

export type Verification =
  | { status: 'running' }
  | { status: 'error'; message: string; attempt?: number }
  | { status: 'done'; overall: 'ok' | 'check'; claims: Claim[]; elapsed: number; usage: TokenUsage;
      scores?: Scores; comment?: string; groundedness?: number; attempt?: number }

/** The graph is answering again because the evaluation found problems. */
export interface Attempt {
  attempt: number
  flagged: { text: string; verdict: Claim['verdict'] }[]
  completeness?: number | null
}

type EventData = {
  duplicate: { index: number; similarity: number }
  retrieval: Retrieval
  hits: Hit[]
  page_view: PageView
  text: { delta: string; turn: number }
  citations: Citation[]
  verify: Verification
  attempt: Attempt
  usage: Usage
  done: Record<string, never>
  refusal: { message: string }
  error: { message: string }
}
type AskEvent = { [K in keyof EventData]: { type: K; data: EventData[K] } }[keyof EventData]

export async function responseError(response: Response, fallback: string) {
  const body = await response.json().catch(() => null)
  return typeof body?.detail === 'string' ? body.detail : fallback
}

export const documentName = (file: string) => file.replace(/\.pdf$/i, "").replace(/_/g, " ")
/** The server's display name (the PDF title when the file name is generic, e.g. "Full.pdf"). */
export const label = (item: { file?: string; filename?: string; name?: string }) =>
  item.name || documentName(item.file ?? item.filename ?? "")
export const pageUrl = (page: Page) => `/api/pages/${page.document_id}/${page.page}`
export const pageAlt = (page: Page) => `${label(page)} p${page.page}`

export async function ask(
  body: { question: string; image_mode: ImageMode; retrieval_mode: RetrievalMode; verify: boolean; k: number;
    history?: HistoryExchange[]; force?: boolean },
  signal: AbortSignal,
  receive: (event: AskEvent) => void,
) {
  const response = await fetch('/api/ask', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), signal,
  })
  if (!response.ok) throw new Error(await responseError(response, '질문을 보낼 수 없습니다.'))
  const reader = response.body?.getReader()
  if (!reader) throw new Error('응답 스트림을 열 수 없습니다.')
  const decoder = new TextDecoder()
  let buffer = ''
  let type = ''
  let data: string[] = []
  let terminal = false
  try {
    while (true) {
      const chunk = await reader.read()
      if (chunk.done) break
      buffer += decoder.decode(chunk.value, { stream: true })
      let newline: number
      while ((newline = buffer.indexOf('\n')) !== -1) {
        const line = buffer.slice(0, newline).replace(/\r$/, '')
        buffer = buffer.slice(newline + 1)
        if (!line) {
          if (type && data.length) {
            if (['done', 'refusal', 'error'].includes(type)) terminal = true
            receive({ type, data: JSON.parse(data.join('\n')) } as AskEvent)
          }
          type = ''
          data = []
        } else if (line.startsWith('event:')) type = line.slice(6).trim()
        else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
      }
    }
    if (!terminal) throw new Error('답변이 끝나기 전에 연결이 끊겼습니다.')
  } finally {
    reader.releaseLock()
  }
}

export interface LogItem {
  id: number
  created_at: string
  day: string
  question: string
  status: 'done' | 'error' | 'refusal' | 'cancelled' | 'duplicate' | 'budget'
  message: string | null
  attempts: number
  cost_usd: number
  /** 1 when a stopped or failed call's tokens are unknown (the cost is a lower bound). */
  partial: number
  elapsed: number | null
  ttft: number | null
  settings: Partial<AnswerSettings>
  evaluation: EvaluationSummary | null
}
export interface LogDetail extends Omit<LogItem, 'evaluation'> {
  answer: string
  stages: Record<string, Partial<TokenUsage>>
  retrieval: { mode?: RetrievalMode; english?: string; fallbacks?: string[];
    sources?: { name: string; page: number | null; section: string | null }[] }
  evaluations: EvaluationSummary[]
}
export interface LogDay {
  day: string
  questions: number
  answered: number
  failed: number
  reused: number
  retried: number
  evaluated: number
  flagged: number
  cost_usd: number
  avg_elapsed: number | null
  avg_ttft: number | null
  avg_scores: (Scores & { groundedness: number }) | null
}
export interface LogPage { items: LogItem[]; budget: { day: string; spent: number; limit: number } }

async function getJson<T>(url: string, fallback: string): Promise<T> {
  const response = await fetch(url)
  if (!response.ok) throw new Error(await responseError(response, fallback))
  return response.json()
}
export const fetchLogs = (before?: number) =>
  getJson<LogPage>(`/api/logs?limit=30${before ? `&before=${before}` : ''}`, '기록을 불러올 수 없습니다.')
export const fetchLogSummary = () => getJson<LogDay[]>('/api/logs/summary?days=14', '요약을 불러올 수 없습니다.')
export const fetchLogEntry = (id: number) => getJson<LogDetail>(`/api/logs/${id}`, '기록을 불러올 수 없습니다.')
