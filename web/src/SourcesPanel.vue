<script setup lang="ts">
import { documentName, pageAlt, pageUrl } from './api'
import type { Page } from './api'
import type { Exchange } from './exchange'

defineProps<{
  /** The answer whose evidence is shown (for a reused answer, the original). */
  entry?: Exchange
  /** Question number of the original answer when the selected one was reused. */
  reusedFrom?: number
  focused?: number
}>()
const emit = defineEmits<{ open: [page: Page] }>()
</script>

<template>
  <aside class="sources" aria-label="답변의 근거">
    <h2 class="source-rail-title">출처</h2>
    <div class="source-content">
      <p v-if="!entry" class="source-empty">답변이 생성되면 이곳에서 인용과 PDF 페이지를 확인할 수 있습니다.</p>
      <template v-else>
        <p v-if="reusedFrom" class="reused-note">같은 질문이라 {{ reusedFrom }}번째 질문의 답변을 다시 보여 줬어요. 아래는 그 답변의 근거입니다.</p>
        <p v-if="!entry.citations.length && !entry.pages.length" class="source-empty">표시할 인용 또는 페이지가 없습니다.</p>
        <div v-for="cite in entry.citations" :id="`source-${entry.id}-${cite.number}`"
          :key="cite.number" class="source-card" :class="{ highlighted: focused === cite.number }" tabindex="-1">
          <div class="source-label"><span class="counter">{{ cite.number }}</span><span :title="cite.file">{{ documentName(cite.file) }}</span></div>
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
    </div>
  </aside>
</template>
