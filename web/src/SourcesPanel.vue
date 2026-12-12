<script setup lang="ts">
import { pageAlt, pageUrl } from './api'
import type { Page } from './api'
import type { Exchange } from './exchange'

defineProps<{
  /** The answer whose evidence is shown (for a reused answer, the original). */
  entry?: Exchange
  /** Question number of the original answer when the selected one was reused. */
  reusedFrom?: number
  focused?: number
}>()
const tab = defineModel<'sources' | 'debug'>('tab', { required: true })
const emit = defineEmits<{ open: [page: Page] }>()
</script>

<template>
  <aside class="sources" aria-label="답변의 근거">
    <div class="source-tabs" aria-label="답변 상세">
      <button :aria-pressed="tab === 'sources'" @click="tab = 'sources'">출처</button>
      <button :aria-pressed="tab === 'debug'" @click="tab = 'debug'">디버그</button>
    </div>
    <div class="source-content">
      <p v-if="!entry" class="source-empty">답변이 생성되면 이곳에서 인용과 PDF 페이지를 확인할 수 있습니다.</p>
      <template v-else>
        <p v-if="reusedFrom" class="reused-note">같은 질문이라 {{ reusedFrom }}번째 질문의 답변을 다시 보여 줬어요. 아래는 그 답변의 근거입니다.</p>
        <template v-if="tab === 'sources'">
          <p v-if="!entry.citations.length && !entry.pages.length" class="source-empty">표시할 인용 또는 페이지가 없습니다.</p>
          <div v-for="cite in entry.citations" :id="`source-${entry.id}-${cite.number}`"
            :key="cite.number" class="source-card" :class="{ highlighted: focused === cite.number }" tabindex="-1">
            <div class="source-label"><span class="counter">{{ cite.number }}</span><span>{{ cite.file }}</span></div>
            <p class="page-label">p{{ cite.pages[0] }}<template v-if="cite.pages[0] !== cite.pages[1]">–{{ cite.pages[1] }}</template>
              <template v-if="cite.section"> · §{{ cite.section }}</template></p>
            <blockquote>{{ cite.text }}</blockquote>
            <button class="thumbnail" :aria-label="`${pageAlt(cite)} 확대`" @click="emit('open', cite)">
              <img :src="pageUrl(cite)" :alt="pageAlt(cite)" loading="lazy"><span>p{{ cite.page }} 확대 ↗</span>
            </button>
          </div>
          <h3 v-if="entry.pages.length" class="page-list-title">사용한 페이지</h3>
          <button v-for="(page, index) in entry.pages" :key="index" class="viewed-page"
            :aria-label="`${pageAlt(page)} 확대`" @click="emit('open', page)">
            <img :src="pageUrl(page)" :alt="pageAlt(page)" loading="lazy">
            <span><strong>p{{ page.page }}</strong> · {{ page.mode === 'tool' ? '도구로 봄' : '자동 전송' }}
              <small>{{ page.file }}</small></span>
          </button>
        </template>
        <template v-else>
          <h3>검색 결과</h3>
          <p v-if="!entry.hits.length" class="source-empty">검색 결과가 없습니다.</p>
          <details v-for="(hit, index) in entry.hits" :key="hit.chunk_id" class="hit">
            <summary><strong>{{ index + 1 }}. {{ hit.filename }}</strong>
              <span>p{{ hit.locator.pages?.join('–') ?? hit.locator.page }} <template v-if="hit.locator.section">· §{{ hit.locator.section }}</template></span>
              <span>BM25 {{ hit.bm25_rank ?? '–' }} · 벡터 {{ hit.vec_rank ?? '–' }} · RRF {{ hit.rrf.toFixed(6) }}</span>
            </summary>
            <p>{{ hit.text }}</p>
          </details>
          <h3 v-if="entry.usage">모델 사용량</h3>
          <pre v-if="entry.usage" class="usage">{{ JSON.stringify(entry.usage, null, 2) }}</pre>
          <template v-if="entry.verification?.status === 'done'">
            <h3>검증 사용량</h3>
            <pre class="usage">{{ JSON.stringify({
              ...entry.verification.usage, elapsed: entry.verification.elapsed,
            }, null, 2) }}</pre>
          </template>
        </template>
      </template>
    </div>
  </aside>
</template>
