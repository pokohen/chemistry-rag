<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { label, pageUrl } from './api'
import type { Hit, Page } from './api'
import type { Exchange } from './exchange'

const props = defineProps<{
  entry: Exchange
  question: string
  /** Prefix for element ids, so footnotes can scroll to a result. */
  listId: number
  /** The footnote number last clicked in this answer. */
  focused?: number
  /** Changes on every footnote click, so clicking the same one again still works. */
  focusTick?: number
  /** "rail": the side column on wide screens (shows every result); "inline": under the answer. */
  variant?: 'rail' | 'inline'
}>()
const prefix = computed(() => `result-${props.variant ?? 'inline'}-${props.listId}`)
const visible = computed(() => props.variant === 'rail' || expanded.value ? results.value : results.value.slice(0, 4))
const emit = defineEmits<{ open: [page: Page] }>()
const expanded = ref(false)
const terms = computed(() => {
  const words = props.question.match(/[\p{L}\p{N}]+(?:[–≡-][\p{L}\p{N}]+)*/gu) ?? []
  return [...new Set(words.flatMap(word => {
    const stem = word.replace(/(?:에서는|에서|으로|은|는|이|가|을|를|의|과|와|도)$/u, '')
    return [word, stem]
  }).filter(word => word.length >= 2))].sort((a, b) => b.length - a.length)
})
const pattern = computed(() => terms.value.length
  ? new RegExp(terms.value.join('|'), 'giu')
  : null)
function snippet(text: string) {
  // Drop the "[section title]" line (it is in the breadcrumb already) and, when a
  // chunk starts mid-sentence because of the overlap, skip to the next sentence.
  let body = text.replace(/^\[[^\]\n]*\]\n/, '')
  if (/^(?:[a-z]|[은는이가을를의에로와과도만]\s)/.test(body)) {
    const end = body.search(/[.!?]\s/)
    if (end >= 0 && end < 200) body = body.slice(end + 2)
  }
  const plain = body.replace(/\s+/g, ' ').trim()
  const match = pattern.value ? plain.search(pattern.value) : -1
  const start = match > 110 ? Math.max(0, plain.lastIndexOf(' ', match - 45) + 1) : 0
  const end = start + 310
  const excerpt = (start ? '…' : '') + plain.slice(start, end) + (plain.length > end ? '…' : '')
  const segments: { text: string; bold: boolean }[] = []
  let offset = 0
  for (const token of pattern.value ? excerpt.matchAll(pattern.value) : []) {
    const index = token.index ?? 0
    segments.push({ text: excerpt.slice(offset, index), bold: false }, { text: token[0], bold: true })
    offset = index + token[0].length
  }
  segments.push({ text: excerpt.slice(offset), bold: false })
  return segments
}
function getPage(hit: Hit): Page {
  return { document_id: hit.document_id, file: hit.filename, name: hit.name, page: hit.locator.page ?? hit.locator.pages?.[0] ?? 1 }
}
const quote = (text: string) => {
  const plain = text.replace(/\s+/g, ' ').trim()
  return plain.length > 320 ? `${plain.slice(0, 320)}…` : plain
}
const results = computed(() => props.entry.hits.map((hit, index) => {
  const page = getPage(hit)
  const pages = hit.locator.pages ?? [page.page, page.page]
  const cited = props.entry.citations.filter(cite => cite.document_index === index)
  return { hit, page, pages, cited, snippet: snippet(hit.text), index }
}))
// Open the list far enough to show the result a footnote points to.
watch(() => [props.focused, props.focusTick], () => {
  const number = props.focused
  const position = results.value.findIndex(result => result.cited.some(cite => cite.number === number))
  if (position >= 4) expanded.value = true
}, { flush: 'sync', immediate: true })
</script>

<template>
  <section v-if="results.length" class="related" :class="variant"
    :aria-label="variant === 'rail' ? undefined : '관련 페이지'">
    <h2 v-if="variant === 'rail'" id="rail-heading">관련 페이지</h2>
    <h3 v-else>관련 페이지</h3>
    <p v-if="variant === 'rail'" class="rail-question">{{ question }}</p>
    <p v-if="entry.pages.length" class="viewed-line">
      Claude가 본 페이지:
      <button v-for="(viewed, n) in entry.pages" :key="n" class="viewed-chip" @click="emit('open', viewed)">
        {{ label(viewed) }} p{{ viewed.page }} · {{ viewed.mode === 'tool' ? '직접 요청' : '자동 첨부' }}
      </button>
    </p>
    <ul>
      <li v-for="{ hit, page, pages, cited, snippet: parts, index } in visible" :key="hit.chunk_id"
        :id="`${prefix}-${index}`" tabindex="-1" :aria-label="`${label(hit)} p${(cited[0] ?? page).page}`"
        :class="{ focused: focused !== undefined && cited.some(cite => cite.number === focused) }">
        <button class="result-row" :aria-label="`${label(hit)} p${(cited[0] ?? page).page}`"
          :aria-describedby="`${prefix}-body-${index}`" @click="emit('open', cited[0] ?? page)">
          <span :id="`${prefix}-body-${index}`" class="result-copy">
            <strong class="result-title">{{ label(hit) }}</strong>
            <span class="result-meta">
              p{{ pages[0] }}<template v-if="pages[1] !== pages[0]">–{{ pages[1] }}</template>
              <template v-if="hit.locator.section"> · §{{ hit.locator.section }}</template>
              <template v-if="hit.rerank_rank != null"> · 재정렬 {{ hit.rerank_rank }}위</template>
              <template v-if="hit.bm25_rank != null"> · 키워드 {{ hit.bm25_rank }}위</template>
              <template v-if="hit.vec_rank != null"> · 의미 {{ hit.vec_rank }}위</template>
            </span>
            <span class="result-snippet">
              <template v-for="(part, index) in parts" :key="index"><b v-if="part.bold">{{ part.text }}</b><template v-else>{{ part.text }}</template></template>
            </span>
            <span v-if="cited.length" class="cited-tag">답변에 인용됨 {{ cited.map(cite => `[${cite.number}]`).join(' ') }}</span>
            <span v-for="cite in cited" :key="cite.number" class="cited-quote">
              <b>[{{ cite.number }}]</b> {{ quote(cite.text) }}
            </span>
          </span>
          <img class="result-image" :src="pageUrl(page)" alt="" loading="lazy">
        </button>
      </li>
    </ul>
    <button v-if="variant !== 'rail' && results.length > 4" class="quiet" :aria-expanded="expanded" @click="expanded = !expanded">
      {{ expanded ? '관련 페이지 접기' : '관련 페이지 더 보기' }}
    </button>
  </section>
</template>
