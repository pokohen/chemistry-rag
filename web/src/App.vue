<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import AnswerVerification from './AnswerVerification.vue'
import LibraryPanel from './LibraryPanel.vue'
import PageLightbox from './PageLightbox.vue'
import SettingsPanel from './SettingsPanel.vue'
import SourcesPanel from './SourcesPanel.vue'
import { ask } from './api'
import type { ImageMode } from './api'
import { renderAnswer } from './citations'
import type { Exchange } from './exchange'

const examples = [
  '메테인의 C–H 결합 길이, 결합 세기, H–C–H 결합각은?',
  '아세틸렌의 C≡C 결합 길이와 결합 세기는?',
  '1.11절 예제의 O₂ 분자 오비탈 다이어그램에서 π*2p 오비탈에 있는 홀전자는 몇 개인가?',
  '벤젠이 방향족인지 판단하는 휘켈 규칙(4n+2)을 설명해 줘.',
]
const credentials = ref<boolean>()
const imageMode = ref<ImageMode>('auto')
const translate = ref(false)
const verify = ref(true)
const k = ref(6)
const question = ref('')
const exchanges = ref<Exchange[]>([])
const selected = ref<number>()
const tab = ref<'sources' | 'debug'>('sources')
const focused = ref<number>()
const highlightedAnswer = ref<number>()
const scrollArea = ref<HTMLElement>()
const lightbox = ref<InstanceType<typeof PageLightbox>>()
const controller = ref<AbortController>()
const number = new Intl.NumberFormat('ko-KR')

const byId = (id?: number) => exchanges.value.find(entry => entry.id === id)
const selectedAnswer = computed(() => byId(selected.value))
// A reused answer has no evidence of its own; show the original's instead.
const evidence = computed(() => {
  const entry = selectedAnswer.value
  return entry?.duplicateOf !== undefined ? byId(entry.duplicateOf) ?? entry : entry
})

onMounted(() => {
  window.addEventListener('pagehide', resetConversation)
  fetch('/api/health').then(response => response.json()).then(data => {
    credentials.value = data.credentials
  }).catch(() => {})
})

onUnmounted(() => {
  window.removeEventListener('pagehide', resetConversation)
  controller.value?.abort()
})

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
      <LibraryPanel />
      <SettingsPanel v-model:image-mode="imageMode" v-model:translate="translate"
        v-model:verify="verify" v-model:k="k" />
    </aside>

    <section class="chat" aria-labelledby="chat-title">
      <div class="chat-heading"><h2 id="chat-title">질문과 답변</h2>
        <button v-if="exchanges.length" type="button" class="quiet" @click="resetConversation">새 대화</button>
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
            <button type="button" class="quiet" :aria-pressed="selected === entry.id" @click="selectAnswer(entry.id, true)">출처 보기</button>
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
              v-html="renderAnswer(entry.answer, entry.citations)" @click="followCitation($event, entry.id)"></div>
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

    <SourcesPanel v-model:tab="tab" :entry="evidence" :focused="focused"
      :reused-from="selectedAnswer?.duplicateOf" @open="page => lightbox?.open(page)" />
  </main>

  <PageLightbox ref="lightbox" />
</template>
