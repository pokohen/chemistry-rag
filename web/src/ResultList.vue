<script setup lang="ts">
import { computed, ref } from 'vue'
import { documentName, pageUrl } from './api'
import type { Hit, Page } from './api'
import type { Exchange } from './exchange'

const props = defineProps<{ entry: Exchange; question: string }>()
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
  return { document_id: hit.document_id, file: hit.filename, page: hit.locator.page ?? hit.locator.pages?.[0] ?? 1 }
}
const results = computed(() => props.entry.hits.map((hit, index) => {
  const page = getPage(hit)
  const pages = hit.locator.pages ?? [page.page, page.page]
  const cited = props.entry.citations.filter(cite => cite.document_index === index)
  return { hit, page, pages, cited, snippet: snippet(hit.text) }
}))
</script>

<template>
  <section v-if="results.length" class="related" aria-label="관련 페이지">
    <h3>관련 페이지</h3>
    <ul>
      <li v-for="{ hit, page, pages, cited, snippet: parts } in results.slice(0, expanded ? undefined : 4)" :key="hit.chunk_id">
        <button class="result-row" @click="emit('open', page)">
          <span class="result-copy">
            <strong class="result-title">{{ documentName(hit.filename) }}</strong>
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
          </span>
          <img class="result-image" :src="pageUrl(page)" alt="" loading="lazy">
        </button>
      </li>
    </ul>
    <button v-if="results.length > 4" class="quiet" :aria-expanded="expanded" @click="expanded = !expanded">
      {{ expanded ? '관련 페이지 접기' : '관련 페이지 더 보기' }}
    </button>
  </section>
</template>
