<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AnswerVerification from './AnswerVerification.vue'
import { label, pageUrl } from './api'
import type { Attempt, Page } from './api'
import { renderAnswer } from './citations'
import type { Exchange } from './exchange'

const props = defineProps<{ entry: Exchange; active: boolean; highlighted: boolean; }>()
const emit = defineEmits<{ open: [page: Page]; citation: [event: MouseEvent] }>()
const answer = ref<HTMLElement>()
const expanded = ref(true)  // answers start open; the reader can fold a long one
const long = ref(false)
const html = computed(() => renderAnswer(props.entry.answer, props.entry.citations))
const collapsed = computed(() => long.value && !expanded.value)
// A retry starts the answer over, open again. Watch the attempts, not the empty
// text: the reset and the new text can arrive in one batch.
watch(() => props.entry.previous?.length, () => { expanded.value = true })
const number = new Intl.NumberFormat('ko-KR')
watch(answer, (node, _, onCleanup) => {
  if (!node) return
  const observer = new ResizeObserver(() => {
    long.value = node.offsetHeight > parseFloat(getComputedStyle(node).lineHeight) * 9 + 1
  })
  observer.observe(node)
  onCleanup(() => observer.disconnect())
}, { flush: 'post' })

function retryReason(retry: Attempt) {
  const unsupported = retry.flagged.filter(claim => claim.verdict === 'unsupported').length
  if (unsupported) return `근거 없는 주장 ${unsupported}개가 보여`
  return '빠진 내용이 보여'
}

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
    </div>
    <p v-if="active && !entry.notice" class="activity" role="status">
      {{ entry.retrying ? `평가에서 ${retryReason(entry.retrying)} 다시 답하는 중…` : entry.viewing ? `p${entry.viewing.page} 페이지를 보는 중…` : entry.answer ? '답변 작성 중…'
        : entry.retrieval?.status === 'running' ? (entry.retrieval.mode === 'rerank' ? '찾은 결과를 관련도로 다시 정렬하는 중…' : '영어 질문으로도 함께 찾는 중…')
        : '문서에서 근거를 찾는 중…' }}
    </p>
    <div v-if="entry.answer" :id="`answer-text-${entry.id}`" class="answer-viewport"
      :class="{ collapsed }">
      <div ref="answer" class="answer" v-html="html" @click="emit('citation', $event)"
        @focusin="revealFocusedLink"></div>
    </div>
    <button v-if="long && entry.answer" type="button" class="text-toggle" :aria-expanded="expanded"
      :aria-controls="`answer-text-${entry.id}`" @click="expanded = !expanded">{{ expanded ? '답변 접기' : '답변 펼치기' }}</button>
    <p v-if="entry.notice" class="notice" role="status">{{ entry.notice }}</p>
    <div v-if="entry.citations.length" class="source-chips" aria-label="인용 페이지">
      <button v-for="cite in entry.citations" :key="cite.number"
        :title="`[${cite.number}] ${label(cite)} p${cite.page}`" @click="emit('open', cite)">
        <img :src="pageUrl(cite)" alt="" loading="lazy">
        <span>{{ label(cite) }}</span><strong>p{{ cite.page }}</strong>
      </button>
    </div>
    <AnswerVerification v-if="entry.verification" :result="entry.verification" />
    <details v-if="entry.previous?.length && !entry.retrying" class="previous-attempts">
      <summary>평가 후 다시 답했어요 · 처음 답변 보기</summary>
      <div v-for="(item, index) in entry.previous" :key="index" class="previous-attempt">
        <p class="previous-reason">{{ index + 1 }}차 답변 — {{ retryReason(item.retry) }} 다시 답했어요.</p>
        <ul v-if="item.retry.flagged.length">
          <li v-for="claim in item.retry.flagged" :key="claim.text">{{ claim.text }}</li>
        </ul>
        <blockquote class="answer" v-html="renderAnswer(item.answer, [])"></blockquote>
      </div>
    </details>
    <p v-if="entry.usage" class="metrics">
      {{ entry.usage.turns }}턴 · {{ entry.usage.viewed.length }}쪽 ·
      토큰 {{ number.format(entry.usage.input_tokens + entry.usage.output_tokens) }} ·
      <template v-if="entry.usage.cache_read_input_tokens > 0">
        캐시 재사용 {{ number.format(entry.usage.cache_read_input_tokens) }} ·
      </template>
      첫 토큰 {{ entry.usage.time_to_first_token === null ? '–' : `${entry.usage.time_to_first_token.toFixed(2)}초` }}
      <template v-if="entry.usage.cost_usd !== undefined"> · 비용 ${{ entry.usage.cost_usd.toFixed(3) }}</template>
    </p>
  </div>
</template>
