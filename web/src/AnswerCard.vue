<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AnswerVerification from './AnswerVerification.vue'
import { documentName, pageUrl } from './api'
import type { Page } from './api'
import { renderAnswer } from './citations'
import type { Exchange } from './exchange'

const props = defineProps<{ entry: Exchange; active: boolean; highlighted: boolean; selected: boolean }>()
const emit = defineEmits<{ open: [page: Page]; citation: [event: MouseEvent]; select: [] }>()
const answer = ref<HTMLElement>()
const expanded = ref(false)
const long = ref(false)
const html = computed(() => renderAnswer(props.entry.answer, props.entry.citations))
const collapsed = computed(() => long.value && !expanded.value)
const number = new Intl.NumberFormat('ko-KR')
watch(answer, (node, _, onCleanup) => {
  if (!node) return
  const observer = new ResizeObserver(() => {
    long.value = node.offsetHeight > parseFloat(getComputedStyle(node).lineHeight) * 9 + 1
  })
  observer.observe(node)
  onCleanup(() => observer.disconnect())
}, { flush: 'post' })

function revealFocusedLink(event: FocusEvent) {
  if (!collapsed.value || !(event.target instanceof HTMLElement)) return
  const viewport = answer.value?.parentElement
  if (viewport && event.target.getBoundingClientRect().bottom > viewport.getBoundingClientRect().bottom - 24) {
    expanded.value = true
    viewport.scrollTop = 0
  }
}
</script>

<template>
  <div :id="`answer-${entry.id}`" class="answer-card" :class="{ 'answer-highlight': highlighted }" tabindex="-1">
    <div class="answer-heading">
      <span class="answer-icon" aria-hidden="true">§</span>
      <strong>문서 기반 답변 <span>· Claude</span></strong>
      <button v-if="entry.citations.length || entry.pages.length" class="quiet rail-select"
        :aria-pressed="selected" @click="emit('select')">출처 보기</button>
    </div>
    <p v-if="active && !entry.notice" class="activity" role="status">
      {{ entry.viewing ? `p${entry.viewing.page} 페이지를 보는 중…` : entry.answer ? '답변 작성 중…'
        : entry.retrieval?.status === 'running' ? (entry.retrieval.mode === 'rerank' ? '찾은 결과를 관련도로 다시 정렬하는 중…' : '영어 질문으로도 함께 찾는 중…')
        : '문서에서 근거를 찾는 중…' }}
    </p>
    <div v-if="entry.answer" :id="`answer-text-${entry.id}`" class="answer-viewport"
      :class="{ collapsed }">
      <div ref="answer" class="answer" v-html="html" @click="emit('citation', $event)"
        @focusin="revealFocusedLink"></div>
    </div>
    <button v-if="long" class="quiet more-answer" :aria-expanded="expanded"
      :aria-controls="`answer-text-${entry.id}`" @click="expanded = !expanded">{{ expanded ? '접기' : '더 보기' }}</button>
    <p v-if="entry.notice" class="notice" role="status">{{ entry.notice }}</p>
    <div v-if="entry.citations.length" class="source-chips" aria-label="인용 페이지">
      <button v-for="cite in entry.citations" :key="cite.number"
        :title="`[${cite.number}] ${documentName(cite.file)} p${cite.page}`" @click="emit('open', cite)">
        <img :src="pageUrl(cite)" alt="" loading="lazy">
        <span>{{ documentName(cite.file) }}</span><strong>p{{ cite.page }}</strong>
      </button>
    </div>
    <AnswerVerification v-if="entry.verification" :result="entry.verification" />
    <p v-if="entry.usage" class="metrics">
      {{ entry.usage.turns }}턴 · {{ entry.usage.viewed.length }}쪽 ·
      토큰 {{ number.format(entry.usage.input_tokens + entry.usage.output_tokens) }} ·
      <template v-if="entry.usage.cache_read_input_tokens > 0">
        캐시 재사용 {{ number.format(entry.usage.cache_read_input_tokens) }} ·
      </template>
      첫 토큰 {{ entry.usage.time_to_first_token === null ? '–' : `${entry.usage.time_to_first_token.toFixed(2)}초` }}
    </p>
  </div>
</template>
