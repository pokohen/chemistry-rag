<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import AnswerCard from './AnswerCard.vue'
import OverlayPanel from './OverlayPanel.vue'
import ResultList from './ResultList.vue'
import SearchBox from './SearchBox.vue'
import LibraryPanel from './LibraryPanel.vue'
import LogPanel from './LogPanel.vue'
import PageLightbox from './PageLightbox.vue'
import SettingsPanel from './SettingsPanel.vue'
import { ask } from './api'
import type { ImageMode, RetrievalMode } from './api'
import { useDocuments } from './useDocuments'
import type { Exchange } from './exchange'

const examples = [
  '메테인의 C–H 결합 길이, 결합 세기, H–C–H 결합각은?',
  '아세틸렌의 C≡C 결합 길이와 결합 세기는?',
  '1.11절 예제의 O₂ 분자 오비탈 다이어그램에서 π*2p 오비탈에 있는 홀전자는 몇 개인가?',
  '벤젠이 방향족인지 판단하는 휘켈 규칙(4n+2)을 설명해 줘.',
]
const credentials = ref<boolean>()
const imageMode = ref<ImageMode>('auto')
const retrieval = ref<RetrievalMode>('basic')
const verify = ref(true)
const k = ref(6)
let settingsTouched = false
watch([imageMode, retrieval, verify, k], () => { settingsTouched = true })
const topQuestion = ref('')
const followup = ref('')
const library = useDocuments()
const documentCount = computed(() => library.documents.value.length)
const drawer = ref<InstanceType<typeof OverlayPanel>>()
const settings = ref<InstanceType<typeof OverlayPanel>>()
const logDialog = ref<InstanceType<typeof OverlayPanel>>()
const logPanel = ref<InstanceType<typeof LogPanel>>()
function openLog() {
  logPanel.value?.load()
  logDialog.value?.open()
}
const exchanges = ref<Exchange[]>([])
const selected = ref<number>()
const focused = ref<number>()
const focusTick = ref(0)
// Wide screens show the related pages in a side rail instead of under each answer.
const wideQuery = window.matchMedia('(min-width: 1200px)')
const wide = ref(wideQuery.matches)
async function onWide(event: MediaQueryListEvent) {
  // Move the highlighted citation (and focus, if it was there) to the other layout.
  const hadFocus = !!(document.activeElement as HTMLElement | null)?.closest('.related li')
  wide.value = event.matches
  if (selected.value !== undefined && focused.value !== undefined) await revealCitation(selected.value, hadFocus)
}
const highlightedAnswer = ref<number>()
const lightbox = ref<InstanceType<typeof PageLightbox>>()
const controller = ref<AbortController>()

const byId = (id?: number) => exchanges.value.find(entry => entry.id === id)
const original = (entry: Exchange) => byId(entry.duplicateOf) ?? entry
// The rail follows the answer last asked or whose footnote was clicked.
const railEntry = computed(() => byId(selected.value) ?? exchanges.value.at(-1))
// The answer being produced has no pages yet: the rail shows placeholders.
const railSearching = computed(() => !!controller.value && railEntry.value?.id === exchanges.value.length
  && !original(railEntry.value).searched && !original(railEntry.value).hits.length)
// Announced from a region that outlives the skeleton.
const railStatus = computed(() => {
  if (!railEntry.value) return ''
  if (railSearching.value) return '관련 페이지를 찾는 중'
  const count = original(railEntry.value).hits.length
  return count ? `관련 페이지 ${count}개를 찾았어요.` : railEmpty.value
})
const railEmpty = computed(() => railEntry.value && original(railEntry.value).searched
  ? '찾은 페이지가 없어요.' : '검색이 끝나기 전에 멈춰서 관련 페이지가 없어요.')
// The fixed rail starts under the sticky header, whatever its height.
const header = ref<HTMLElement>()
let headerObserver: ResizeObserver | undefined

onMounted(() => {
  headerObserver = new ResizeObserver(() => document.documentElement.style.setProperty(
    '--header-height', `${header.value?.offsetHeight ?? 0}px`))
  if (header.value) headerObserver.observe(header.value)
  window.addEventListener('pagehide', resetConversation)
  wideQuery.addEventListener('change', onWide)
  fetch('/api/health').then(response => response.json()).then(data => {
    credentials.value = data.credentials
    // Start from the server's configured defaults (config.yaml), unless the
    // user already changed a setting or asked a question before this arrived.
    if (data.defaults && !settingsTouched && !exchanges.value.length) {
      imageMode.value = data.defaults.image_mode
      retrieval.value = data.defaults.retrieval_mode
      verify.value = data.defaults.verify
      k.value = data.defaults.k
    }
  }).catch(() => {})
})

onUnmounted(() => {
  headerObserver?.disconnect()
  window.removeEventListener('pagehide', resetConversation)
  wideQuery.removeEventListener('change', onWide)
  controller.value?.abort()
})

function selectAnswer(id: number) {
  selected.value = id
  focused.value = undefined
}

function resetConversation() {
  controller.value?.abort()
  controller.value = undefined
  topQuestion.value = ''
  followup.value = ''
  exchanges.value = []
  selected.value = undefined
  focused.value = undefined
  highlightedAnswer.value = undefined
}

async function showEarlierAnswer(id: number) {
  selectAnswer(id)
  highlightedAnswer.value = id
  await nextTick()
  const target = document.getElementById(`answer-${id}`)
  target?.scrollIntoView({ block: 'center' })
  target?.focus({ preventScroll: true })
}

async function submit(value: string, force = false, mode = imageMode.value) {
  const prompt = value.trim()
  if (!prompt || controller.value) return
  const abort = new AbortController()
  controller.value = abort
  topQuestion.value = prompt
  followup.value = ''
  highlightedAnswer.value = undefined
  const earlier = exchanges.value.filter(entry => entry.completed && !entry.notice && entry.answer.trim())
  const history = earlier.map(({ question, answer, image_mode, settings }) => ({ question, answer, image_mode, settings }))
  const entry = reactive<Exchange>({
    id: exchanges.value.length + 1, question: prompt, turn: 0,
    image_mode: mode,
    answer: '', citations: [], pages: [], hits: [],
  })
  exchanges.value.push(entry)
  selectAnswer(entry.id)
  await nextTick()
  document.getElementById(`exchange-${entry.id}`)?.scrollIntoView({ block: 'start' })
  try {
    await ask({ question: prompt, image_mode: mode, retrieval_mode: retrieval.value,
      verify: verify.value, k: k.value, history, force }, abort.signal, event => {
      if (controller.value !== abort) return
      switch (event.type) {
        case 'duplicate': entry.duplicateOf = earlier[event.data.index]?.id; break
        case 'retrieval': entry.retrieval = event.data; break
        case 'done': entry.completed = true; break
        case 'hits': entry.hits = event.data; entry.searched = true; break
        case 'page_view':
          entry.pages.push(event.data)
          if (event.data.mode === 'tool') entry.viewing = event.data
          break
        case 'text':
          entry.viewing = undefined
          entry.retrying = undefined
          if (entry.turn !== event.data.turn) entry.answer = ''
          entry.turn = event.data.turn
          entry.answer += event.data.delta
          break
        case 'citations': entry.citations = event.data; break
        case 'verify': entry.verification = event.data; break
        case 'attempt':
          // The evaluation found problems: keep this attempt for comparison and start over.
          entry.previous = [...(entry.previous ?? []), { answer: entry.answer, verification: entry.verification, retry: event.data }]
          entry.retrying = event.data
          entry.answer = ''
          entry.turn = 0
          entry.citations = []
          entry.pages = []
          entry.verification = undefined
          break
        case 'usage': entry.usage = event.data; entry.settings = event.data.settings ?? undefined; break
        case 'error':
        case 'refusal': entry.notice = event.data.message; break
      }
    })
  } catch (error) {
    entry.notice = abort.signal.aborted ? '답변 생성을 중지했습니다.' : (error as Error).message
  } finally {
    if (entry.verification?.status === 'running') entry.verification = undefined
    entry.viewing = undefined
    entry.retrying = undefined
    if (controller.value === abort) controller.value = undefined
  }
}

async function followCitation(event: MouseEvent, id: number) {
  const link = (event.target as HTMLElement).closest('a')
  const match = link?.getAttribute('href')?.match(/^#citation-(\d+)$/)
  if (!match) return
  event.preventDefault()
  selectAnswer(id)
  focused.value = Number(match[1])
  focusTick.value += 1
  await revealCitation(id, true)
}

// Show the related-page result the focused footnote was cited from.
async function revealCitation(id: number, moveFocus: boolean) {
  const index = byId(id)?.citations.find(cite => cite.number === focused.value)?.document_index
  if (index === undefined) return
  await nextTick()  // the list may have mounted or expanded to show it
  const row = document.getElementById(`result-${wide.value ? 'rail' : 'inline'}-${id}-${index}`)
  if (!row) return
  const rail = wide.value ? row.closest<HTMLElement>('.related-rail') : null
  if (rail) {
    // Scroll only the rail, so the answer being read stays where it is.
    const box = rail.getBoundingClientRect(), target = row.getBoundingClientRect()
    const header = rail.querySelector<HTMLElement>('.related.rail > h2')?.offsetHeight ?? 0
    if (target.top < box.top + header || target.bottom > box.bottom) {
      rail.scrollTo({ top: rail.scrollTop + target.top - box.top - header - 8, behavior: 'smooth' })
    }
  } else {
    row.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }
  if (moveFocus) row.focus({ preventScroll: true })
}

</script>

<template>
  <header ref="header" class="search-header" :class="{ 'has-results': exchanges.length }">
    <button v-if="exchanges.length" class="brand" aria-label="문서 탐구실 새 대화" @click="resetConversation">
      <span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
      <span>문서 탐구실</span>
    </button>
    <SearchBox v-if="exchanges.length" v-model="topQuestion" label="문서 검색" :busy="!!controller" @submit="submit(topQuestion)" />
    <nav class="search-actions" aria-label="페이지 메뉴">
      <span v-if="credentials !== undefined" class="service" :class="{ offline: !credentials }"
        role="status" :title="credentials ? 'Claude 연결 설정됨' : 'Claude 인증 필요'">
        <i aria-hidden="true"></i><span>{{ credentials ? 'Claude 연결 설정됨' : 'Claude 인증 필요' }}</span>
      </span>
      <button class="quiet" aria-haspopup="dialog" @click="drawer?.open()">문서 <span v-if="!exchanges.length">{{ documentCount }}</span></button>
      <button class="quiet" aria-haspopup="dialog" @click="openLog">기록</button>
      <button class="quiet" aria-haspopup="dialog" @click="settings?.open()">설정</button>
      <button v-if="exchanges.length" class="quiet" @click="resetConversation">새 대화</button>
    </nav>
  </header>

  <main v-if="!exchanges.length" class="landing">
    <h1 class="brand">
      <span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
      문서 탐구실
    </h1>
    <p>교재 PDF에서 찾아 근거와 함께 답해요</p>
    <SearchBox v-model="topQuestion" label="문서에 대해 질문하기" @submit="submit(topQuestion)" />
    <div class="examples" aria-label="예시 질문">
      <button v-for="example in examples" :key="example" @click="submit(example)">{{ example }}</button>
    </div>
  </main>

  <main v-else class="results-layout">
    <section class="results-column" aria-label="검색 결과">
      <article v-for="entry in exchanges" :id="`exchange-${entry.id}`" :key="entry.id" class="exchange">
        <h2 class="question">{{ entry.question }}</h2>
        <div v-if="entry.duplicateOf !== undefined" class="duplicate-card">
          <strong>앞에서 같은 질문에 답했어요 · 토큰 0</strong>
          <a :href="`#answer-${entry.duplicateOf}`" @click.prevent="showEarlierAnswer(entry.duplicateOf)">이전 답변 보기</a>
          <button type="button" class="quiet" :disabled="!!controller"
            @click="submit(entry.question, true, entry.image_mode)">다시 묻기</button>
        </div>
        <AnswerCard v-else :entry="entry" :active="!!controller && entry.id === exchanges.length"
          :highlighted="highlightedAnswer === entry.id"
          @open="page => lightbox?.open(page)" @citation="followCitation($event, entry.id)" />
        <ResultList v-if="!wide" :entry="original(entry)" :question="entry.question" :list-id="entry.id" variant="inline"
          :focused="selected === entry.id ? focused : undefined"
          :focus-tick="selected === entry.id ? focusTick : undefined" @open="page => lightbox?.open(page)" />
        <details class="debug">
          <summary>디버그</summary>
          <pre class="usage">{{ JSON.stringify({ usage: entry.usage, verification: entry.verification }, null, 2) }}</pre>
        </details>
      </article>
      <div class="followup">
        <SearchBox v-model="followup" label="이어서 질문하기" :busy="!!controller" can-stop
          @submit="submit(followup)" @stop="controller?.abort()" />
      </div>
    </section>
    <p v-if="wide" class="visually-hidden" role="status">{{ railStatus }}</p>
    <!-- keyed: another answer's pages start at the top of the rail -->
    <aside v-if="wide && railEntry" :key="railEntry.id" class="related-rail" aria-labelledby="rail-heading">
      <ResultList v-if="original(railEntry).hits.length" :entry="original(railEntry)"
        :question="railEntry.question" :list-id="railEntry.id"
        variant="rail" :focused="selected === railEntry.id ? focused : undefined"
        :focus-tick="selected === railEntry.id ? focusTick : undefined" @open="page => lightbox?.open(page)" />
      <section v-else class="related rail" :aria-busy="railSearching">
        <h2 id="rail-heading">관련 페이지</h2>
        <p class="rail-question">{{ railEntry.question }}</p>
        <ul v-if="railSearching" class="skeleton-list" aria-hidden="true">
          <li v-for="n in 5" :key="n" class="skeleton-row">
            <span class="skeleton-copy"><i class="sk sk-title"></i><i class="sk sk-meta"></i><i class="sk sk-line"></i><i class="sk sk-line short"></i></span>
            <i class="sk sk-thumb"></i>
          </li>
        </ul>
        <p v-else class="rail-empty">{{ railEmpty }}</p>
      </section>
    </aside>
  </main>

  <OverlayPanel ref="drawer" label="문서" variant="drawer">
    <LibraryPanel :library="library" />
  </OverlayPanel>
  <OverlayPanel ref="settings" label="검색 설정" variant="settings">
    <SettingsPanel v-model:image-mode="imageMode" v-model:retrieval="retrieval" v-model:verify="verify" v-model:k="k" />
  </OverlayPanel>
  <OverlayPanel ref="logDialog" label="사용 기록" variant="log">
    <LogPanel ref="logPanel" />
  </OverlayPanel>
  <PageLightbox ref="lightbox" />
</template>
