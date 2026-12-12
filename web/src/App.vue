<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import MarkdownIt from 'markdown-it'
import AnswerVerification from './AnswerVerification.vue'
import { ask, pageAlt, pageUrl, responseError } from './api'
import type { Citation, DocumentInfo, HistoryExchange, Hit, ImageMode, Page, PageView, Usage, Verification } from './api'

interface Exchange extends HistoryExchange {
  id: number
  completed?: boolean
  duplicateOf?: number
  turn: number
  hits: Hit[]
  citations: Citation[]
  pages: PageView[]
  usage?: Usage
  verification?: Verification
  notice?: string
  viewing?: PageView
}
const examples = [
  '메테인의 C–H 결합 길이, 결합 세기, H–C–H 결합각은?',
  '아세틸렌의 C≡C 결합 길이와 결합 세기는?',
  '1.11절 예제의 O₂ 분자 오비탈 다이어그램에서 π*2p 오비탈에 있는 홀전자는 몇 개인가?',
  '벤젠이 방향족인지 판단하는 휘켈 규칙(4n+2)을 설명해 줘.',
]
const modes: { value: ImageMode; label: string; caption: string }[] = [
  { value: 'off', label: '끄기', caption: '검색된 본문만 답변에 사용합니다.' },
  { value: 'auto', label: '자동', caption: '검색 결과에서 그림이 있는 페이지를 골라 보냅니다.' },
  { value: 'tool', label: '도구', caption: 'Claude가 필요한 PDF 페이지를 직접 요청합니다.' },
]
const statusLabel = { indexing: '색인 중', ready: '준비됨', error: '색인 실패' }
const documents = ref<DocumentInfo[]>([])
// 가나다순, numbers in natural order (2장 before 10장).
const sortedDocuments = computed(() => [...documents.value].sort(
  (a, b) => a.file.localeCompare(b.file, 'ko', { numeric: true, sensitivity: 'base' })))
const displayName = (doc: DocumentInfo) => doc.file.replace(/\.pdf$/i, '').replace(/_/g, ' ')
const docNotice = ref('')
const confirming = ref<number>()
const removing = ref(false)
const progress = ref<number>()
const dragging = ref(false)
const credentials = ref<boolean>()
const imageMode = ref<ImageMode>('auto')
const translate = ref(false)
const verify = ref(true)
const k = ref(6)
const question = ref('')
const exchanges = ref<Exchange[]>([])
const selected = ref<number>()
const selectedAnswer = computed(() => exchanges.value.find(entry => entry.id === selected.value))
const tab = ref<'sources' | 'debug'>('sources')
const focused = ref<number>()
const highlightedAnswer = ref<number>()
const scrollArea = ref<HTMLElement>()
const dialog = ref<HTMLDialogElement>()
const enlarged = ref<Page>()
const controller = ref<AbortController>()
let timer: ReturnType<typeof setInterval>
let uploadRequest: XMLHttpRequest | undefined
const markdown = new MarkdownIt({ html: false })
const number = new Intl.NumberFormat('ko-KR')

async function refreshDocuments() {
  const response = await fetch('/api/documents')
  if (!response.ok) throw new Error('문서 목록을 불러오지 못했습니다.')
  documents.value = await response.json()
}

onMounted(async () => {
  window.addEventListener('pagehide', resetConversation)
  timer = setInterval(() => {
    if (documents.value.some(doc => doc.status === 'indexing')) {
      refreshDocuments().catch(error => { docNotice.value = error.message })
    }
  }, 1500)
  fetch('/api/health').then(response => response.json()).then(data => {
    credentials.value = data.credentials
  }).catch(() => {})
  try { await refreshDocuments() } catch (error) { docNotice.value = (error as Error).message }
})

onUnmounted(() => {
  window.removeEventListener('pagehide', resetConversation)
  clearInterval(timer)
  controller.value?.abort()
  uploadRequest?.abort()
})

function upload(file?: File) {
  if (!file || progress.value !== undefined) return
  docNotice.value = ''
  if (!file.name.toLowerCase().endsWith('.pdf') || file.size > 50 * 1024 * 1024) {
    docNotice.value = '50 MB 이하의 PDF 파일을 선택해 주세요.'
    return
  }
  progress.value = 0
  const request = new XMLHttpRequest()
  uploadRequest = request
  request.open('POST', '/api/documents')
  request.upload.onprogress = event => {
    if (event.lengthComputable) progress.value = Math.round(100 * event.loaded / event.total)
  }
  request.onerror = () => { docNotice.value = '파일을 올리는 중 연결이 끊겼습니다.' }
  request.onload = async () => {
    if (request.status !== 202) {
      try { docNotice.value = JSON.parse(request.responseText).detail } catch { docNotice.value = '파일을 올리지 못했습니다.' }
      return
    }
    try { await refreshDocuments() } catch (error) { docNotice.value = (error as Error).message }
  }
  request.onloadend = () => { progress.value = undefined; uploadRequest = undefined }
  const data = new FormData()
  data.append('file', file)
  request.send(data)
}

function pickFile(event: Event) {
  const input = event.target as HTMLInputElement
  upload(input.files?.[0])
  input.value = ''
}

function dropFile(event: DragEvent) {
  dragging.value = false
  upload(event.dataTransfer?.files[0])
}

async function removeDocument(id: number) {
  removing.value = true
  docNotice.value = ''
  try {
    const response = await fetch(`/api/documents/${id}`, { method: 'DELETE' })
    if (!response.ok) throw new Error(await responseError(response, '문서를 삭제하지 못했습니다.'))
    confirming.value = undefined
    await refreshDocuments()
  } catch (error) {
    docNotice.value = (error as Error).message
  } finally {
    removing.value = false
  }
}

function selectAnswer(id: number, openSources = false) {
  selected.value = id
  focused.value = undefined
  if (openSources) tab.value = 'sources'
}

function scrollToAnswer() {
  void nextTick(() => {
    if (scrollArea.value) scrollArea.value.scrollTop = scrollArea.value.scrollHeight
  })
}

function resetConversation() {
  controller.value?.abort()
  controller.value = undefined
  question.value = ''
  exchanges.value = []
  selected.value = undefined
  focused.value = undefined
  highlightedAnswer.value = undefined
  tab.value = 'sources'
}

async function showEarlierAnswer(id: number) {
  selectAnswer(id, true)
  highlightedAnswer.value = id
  await nextTick()
  const target = document.getElementById(`answer-${id}`)
  target?.scrollIntoView({ block: 'center' })
  target?.focus({ preventScroll: true })
}

async function submit(value = question.value, force = false, mode = imageMode.value) {
  const prompt = value.trim()
  if (!prompt || controller.value) return
  const abort = new AbortController()
  controller.value = abort
  if (!force) question.value = ''
  highlightedAnswer.value = undefined
  const earlier = exchanges.value.filter(entry => entry.completed && !entry.notice && entry.answer.trim())
  const history = earlier.map(({ question, answer, image_mode, settings }) => ({ question, answer, image_mode, settings }))
  const entry = reactive<Exchange>({
    id: exchanges.value.length + 1, question: prompt, turn: 0,
    image_mode: mode,
    answer: '', citations: [], pages: [], hits: [],
  })
  exchanges.value.push(entry)
  selectAnswer(entry.id, true)
  scrollToAnswer()
  try {
    await ask({ question: prompt, image_mode: mode, translate: translate.value,
      verify: verify.value, k: k.value, history, force }, abort.signal, event => {
      if (controller.value !== abort) return
      switch (event.type) {
        case 'duplicate': entry.duplicateOf = earlier[event.data.index]?.id; break
        case 'done': entry.completed = true; break
        case 'hits': entry.hits = event.data; break
        case 'page_view':
          entry.pages.push(event.data)
          if (event.data.mode === 'tool') entry.viewing = event.data
          break
        case 'text':
          entry.viewing = undefined
          if (entry.turn !== event.data.turn) entry.answer = ''
          entry.turn = event.data.turn
          entry.answer += event.data.delta
          break
        case 'citations': entry.citations = event.data; break
        case 'verify': entry.verification = event.data; break
        case 'usage': entry.usage = event.data; entry.settings = event.data.settings; break
        case 'error':
        case 'refusal': entry.notice = event.data.message; break
      }
      const area = scrollArea.value
      if (area && area.scrollHeight - area.scrollTop - area.clientHeight < 120) scrollToAnswer()
    })
  } catch (error) {
    entry.notice = abort.signal.aborted ? '답변 생성을 중지했습니다.' : (error as Error).message
  } finally {
    if (entry.verification?.status === 'running') entry.verification = undefined
    entry.viewing = undefined
    if (controller.value === abort) controller.value = undefined
  }
}

function onEnter(event: KeyboardEvent) {
  if (event.isComposing || event.shiftKey) return
  event.preventDefault()
  void submit()
}

function renderAnswer(entry: Exchange) {
  if (!entry.citations.length) return markdown.render(entry.answer)
  const characters = Array.from(entry.answer)
  const marks = new Map<number, number[]>()
  for (const cite of entry.citations) {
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

function sentenceEnd(characters: string[], offset: number) {
  const prefix = characters.slice(0, offset).join('').trimEnd()
  if (/[.!?。！？][*_~"'”’)]*$/.test(prefix)) return Array.from(prefix).length
  const rest = characters.slice(offset).join('')
  // Lowercase list labels such as "a." can occur inside a single cited sentence.
  const end = rest.match(/(?:[가-힣\d)]|[a-z]{2})[.!?。！？]+[*_~"'”’)]*(?=\s|$)|\n/i)
  if (end?.index === undefined) return characters.length
  const through = end[0] === '\n' ? end.index : end.index + end[0].length
  return offset + Array.from(rest.slice(0, through).trimEnd()).length
}

async function followCitation(event: MouseEvent, id: number) {
  const link = (event.target as HTMLElement).closest('a')
  const match = link?.getAttribute('href')?.match(/^#citation-(\d+)$/)
  if (!match) return
  event.preventDefault()
  selectAnswer(id, true)
  focused.value = Number(match[1])
  await nextTick()
  const card = document.getElementById(`source-${id}-${focused.value}`)
  card?.focus({ preventScroll: true })
  card?.scrollIntoView({ block: 'nearest' })
}

async function openPage(page: Page) {
  enlarged.value = page
  await nextTick()
  dialog.value?.showModal()
}

function time(seconds: number | null) {
  return seconds === null ? '–' : `${seconds.toFixed(2)}초`
}
</script>

<template>
  <header class="masthead">
    <a class="brand" href="/" aria-label="문서 탐구실 처음으로">
      <span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
      문서 탐구실
    </a>
    <span class="mast-description">PDF 질의응답</span>
    <span v-if="credentials !== undefined" class="service" :class="{ offline: !credentials }">
      <i aria-hidden="true"></i>{{ credentials ? 'Claude 연결 설정됨' : 'Claude 인증 필요' }}
    </span>
  </header>

  <main class="workspace">
    <aside class="library" aria-label="문서 및 설정">
      <section class="panel-section">
        <div class="section-heading"><h2>문서</h2><span>{{ documents.length }}개</span></div>
        <label class="dropzone" :class="{ dragging }" @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false" @drop.prevent="dropFile">
          <input type="file" accept=".pdf,application/pdf" :disabled="progress !== undefined" @change="pickFile">
          <span class="upload-icon" aria-hidden="true">↑</span>
          <strong>PDF 올리기</strong><span>끌어다 놓거나 파일 선택 · 최대 50 MB</span>
        </label>
        <div v-if="progress !== undefined" class="upload-progress">
          <progress :value="progress" max="100" aria-label="PDF 업로드 진행률"></progress>
          <span>{{ progress }}%</span>
        </div>
        <p v-if="docNotice" class="notice" role="status">{{ docNotice }}</p>
        <details v-if="documents.length" class="doc-list">
          <summary>문서 목록 <span>{{ documents.length }}개</span></summary>
          <details v-for="doc in sortedDocuments" :key="doc.id" class="document">
            <summary :title="doc.file">
              <span class="document-title">{{ displayName(doc) }}</span>
              <span class="badge" :class="doc.status">{{ statusLabel[doc.status] }}</span>
            </summary>
            <div class="doc-body">
              <div class="doc-meta">
                <span>{{ doc.pages }}쪽 · 청크 {{ doc.chunks }}개 · 그림 {{ doc.figure_pages }}쪽</span>
                <button v-if="doc.status !== 'indexing' && confirming !== doc.id" class="quiet delete"
                  :aria-label="`${doc.file} 삭제`" @click="confirming = doc.id">삭제</button>
              </div>
              <p v-if="doc.sections?.length" class="doc-sections">절 {{ doc.sections.join(' · ') }}</p>
              <p class="doc-file">{{ doc.file }}</p>
              <div v-if="confirming === doc.id" class="confirmation">
                <span>이 문서를 삭제할까요?</span>
                <button class="quiet" :disabled="removing" @click="confirming = undefined">취소</button>
                <button class="danger" :disabled="removing" @click="removeDocument(doc.id)">삭제</button>
              </div>
            </div>
          </details>
        </details>
      </section>
      <section class="panel-section settings">
        <h2>검색 설정</h2>
        <fieldset>
          <legend>페이지 이미지</legend>
          <div class="segments">
            <label v-for="mode in modes" :key="mode.value">
              <input v-model="imageMode" type="radio" name="image-mode" :value="mode.value">
              <span>{{ mode.label }}</span>
            </label>
          </div>
          <p class="hint">{{ modes.find(mode => mode.value === imageMode)?.caption }}</p>
        </fieldset>
        <label class="setting-row"><span>질문 영어 변환</span><input v-model="translate" type="checkbox"></label>
        <label class="setting-row"><span>답변 검증</span><input v-model="verify" type="checkbox"></label>
        <label class="setting-row"><span>검색할 청크 수</span>
          <select v-model.number="k"><option v-for="n in 8" :key="n" :value="n + 2">{{ n + 2 }}</option></select>
        </label>
      </section>
    </aside>

    <section class="chat" aria-labelledby="chat-title">
      <div class="chat-heading"><h2 id="chat-title">질문과 답변</h2>
        <button type="button" class="quiet" @click="resetConversation">새 대화</button>
      </div>
      <div ref="scrollArea" class="conversation">
        <div v-if="!exchanges.length" class="welcome">
          <div class="welcome-icon" aria-hidden="true">§</div>
          <h1>문서에 질문해 보세요</h1>
          <p>PDF 본문과 그림을 바탕으로 답하고, 출처를 함께 보여 줍니다.</p>
          <div class="examples" aria-label="예시 질문">
            <button v-for="example in examples" :key="example" @click="submit(example)">
              <span>{{ example }}</span><span aria-hidden="true">↗</span>
            </button>
          </div>
        </div>
        <article v-for="entry in exchanges" :key="entry.id" class="exchange">
          <p class="question">{{ entry.question }}</p>
          <div v-if="entry.duplicateOf !== undefined" class="duplicate-card">
            <strong>앞에서 같은 질문에 답했어요 · 토큰 0</strong>
            <a :href="`#answer-${entry.duplicateOf}`" @click.prevent="showEarlierAnswer(entry.duplicateOf)">이전 답변 보기</a>
            <button type="button" class="quiet" :disabled="!!controller"
              @click="submit(entry.question, true, entry.image_mode)">다시 묻기</button>
          </div>
          <template v-else>
            <div class="answer-heading">
              <span class="answer-icon" aria-hidden="true">§</span><strong>문서 답변</strong>
              <button class="quiet" :aria-pressed="selected === entry.id" @click="selectAnswer(entry.id, true)">출처 보기</button>
            </div>
            <div v-if="entry.answer" :id="`answer-${entry.id}`" class="answer"
              :class="{ 'answer-highlight': highlightedAnswer === entry.id }" tabindex="-1"
              v-html="renderAnswer(entry)" @click="followCitation($event, entry.id)"></div>
            <p v-if="entry.viewing" class="activity" role="status">p{{ entry.viewing.page }} 페이지를 보는 중…</p>
            <p v-else-if="!entry.answer && !entry.notice && !entry.usage" class="activity" role="status">문서에서 근거를 찾는 중…</p>
            <p v-if="entry.notice" class="notice" role="status">{{ entry.notice }}</p>
            <AnswerVerification v-if="entry.verification" :result="entry.verification" />
            <p v-if="entry.usage" class="metrics">
              {{ entry.usage.turns }}턴 · {{ entry.usage.viewed.length }}쪽 ·
              토큰 {{ number.format(entry.usage.input_tokens + entry.usage.output_tokens) }} ·
              <template v-if="entry.usage.cache_read_input_tokens > 0">
                캐시 재사용 {{ number.format(entry.usage.cache_read_input_tokens) }} ·
              </template>
              첫 토큰 {{ time(entry.usage.time_to_first_token) }}
            </p>
          </template>
        </article>
      </div>
      <form class="composer" @submit.prevent="submit()">
        <textarea v-model="question" aria-label="질문" maxlength="8000" rows="2"
          placeholder="문서에 대해 무엇이 궁금한가요?" @keydown.enter="onEnter"></textarea>
        <div class="compose-controls">
          <span><kbd>Enter</kbd> 전송 <span class="key-divider">·</span> <kbd>Shift + Enter</kbd> 줄바꿈</span>
          <button v-if="controller" type="button" class="primary" @click="controller.abort()">중지</button>
          <button v-else class="primary" :disabled="!question.trim()">질문 보내기 <span aria-hidden="true">↑</span></button>
        </div>
      </form>
    </section>

    <aside class="sources" aria-label="답변의 근거">
      <div class="source-tabs" aria-label="답변 상세">
        <button :aria-pressed="tab === 'sources'" @click="tab = 'sources'">출처</button>
        <button :aria-pressed="tab === 'debug'" @click="tab = 'debug'">디버그</button>
      </div>
      <div class="source-content">
        <p v-if="!selectedAnswer" class="source-empty">답변이 생성되면 이곳에서 인용과 PDF 페이지를 확인할 수 있습니다.</p>
        <template v-else-if="tab === 'sources'">
          <p v-if="!selectedAnswer.citations.length && !selectedAnswer.pages.length" class="source-empty">표시할 인용 또는 페이지가 없습니다.</p>
          <div v-for="cite in selectedAnswer.citations" :id="`source-${selectedAnswer.id}-${cite.number}`"
            :key="cite.number" class="source-card" :class="{ highlighted: focused === cite.number }" tabindex="-1">
            <div class="source-label"><span class="counter">{{ cite.number }}</span><span>{{ cite.file }}</span></div>
            <p class="page-label">p{{ cite.pages[0] }}<template v-if="cite.pages[0] !== cite.pages[1]">–{{ cite.pages[1] }}</template>
              <template v-if="cite.section"> · §{{ cite.section }}</template></p>
            <blockquote>{{ cite.text }}</blockquote>
            <button class="thumbnail" :aria-label="`${pageAlt(cite)} 확대`" @click="openPage(cite)">
              <img :src="pageUrl(cite)" :alt="pageAlt(cite)" loading="lazy"><span>p{{ cite.page }} 확대 ↗</span>
            </button>
          </div>
          <h3 v-if="selectedAnswer.pages.length" class="page-list-title">사용한 페이지</h3>
          <button v-for="(page, index) in selectedAnswer.pages" :key="index" class="viewed-page"
            :aria-label="`${pageAlt(page)} 확대`" @click="openPage(page)">
            <img :src="pageUrl(page)" :alt="pageAlt(page)" loading="lazy">
            <span><strong>p{{ page.page }}</strong> · {{ page.mode === 'tool' ? '도구로 봄' : '자동 전송' }}
              <small>{{ page.file }}</small></span>
          </button>
        </template>
        <template v-else>
          <h3>검색 결과</h3>
          <p v-if="!selectedAnswer.hits.length" class="source-empty">검색 결과가 없습니다.</p>
          <details v-for="(hit, index) in selectedAnswer.hits" :key="hit.chunk_id" class="hit">
            <summary><strong>{{ index + 1 }}. {{ hit.filename }}</strong>
              <span>p{{ hit.locator.pages?.join('–') ?? hit.locator.page }} <template v-if="hit.locator.section">· §{{ hit.locator.section }}</template></span>
              <span class="ranks">BM25 {{ hit.bm25_rank ?? '–' }} · 벡터 {{ hit.vec_rank ?? '–' }} · RRF {{ hit.rrf.toFixed(6) }}</span>
            </summary>
            <p>{{ hit.text }}</p>
          </details>
          <h3 v-if="selectedAnswer.usage">모델 사용량</h3>
          <pre v-if="selectedAnswer.usage" class="usage">{{ JSON.stringify(selectedAnswer.usage, null, 2) }}</pre>
          <template v-if="selectedAnswer.verification?.status === 'done'">
            <h3>검증 사용량</h3>
            <pre class="usage">{{ JSON.stringify({
              ...selectedAnswer.verification.usage, elapsed: selectedAnswer.verification.elapsed,
            }, null, 2) }}</pre>
          </template>
        </template>
      </div>
    </aside>
  </main>

  <dialog ref="dialog" class="lightbox" aria-label="PDF 페이지 확대" @click.self="dialog?.close()" @close="enlarged = undefined">
    <div v-if="enlarged" class="lightbox-content">
      <div><strong>{{ pageAlt(enlarged) }}</strong><button class="quiet" autofocus @click="dialog?.close()">닫기 ×</button></div>
      <img :src="pageUrl(enlarged)" :alt="pageAlt(enlarged)">
    </div>
  </dialog>
</template>
