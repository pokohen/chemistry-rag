<script setup lang="ts">
import { computed } from 'vue'
import type { Verification } from './api'

const props = defineProps<{ result: Verification }>()
const claims = computed(() => props.result.status === 'done' ? props.result.claims : [])
const supported = computed(() => claims.value.filter(claim => claim.verdict === 'supported'))
const flagged = computed(() => claims.value.filter(claim => claim.verdict !== 'supported'))
const labels = {
  supported: '근거 확인',
  unsupported: '근거 없음',
  sources_conflict: '출처끼리 다름',
  knowledge_conflict: '일반 지식과 다름',
}
</script>

<template>
  <div class="verification">
    <span v-if="result.status === 'running'" class="chip" role="status">
      <i class="spinner" aria-hidden="true"></i> 검증 중…
    </span>
    <span v-else-if="result.status === 'error'" class="chip check" role="status">{{ result.message }}</span>
    <template v-else>
      <details v-if="result.overall === 'check'">
        <summary class="chip check">확인 필요 {{ flagged.length }}건</summary>
        <ul class="claims">
          <li v-for="(claim, index) in flagged" :key="index">
            <strong>{{ labels[claim.verdict] }} · {{ claim.text }}</strong>
            <div>{{ claim.reason }}</div>
            <small>출처 · {{ claim.sources.join(', ') || '없음' }}</small>
          </li>
        </ul>
      </details>
      <span v-else class="chip ok" role="status">근거 확인됨 · 주장 {{ claims.length }}개</span>
      <p v-if="result.scores" class="scores">
        <span>평가 <small>(5점 만점)</small></span>
        <span>질문 적합 <b>{{ result.scores.relevance }}</b></span>
        <span>완결성 <b>{{ result.scores.completeness }}</b></span>
        <span>명료성 <b>{{ result.scores.clarity }}</b></span>
        <span v-if="result.comment" class="comment">{{ result.comment }}</span>
      </p>
      <details v-if="supported.length" class="supported">
        <summary>근거 있는 주장 {{ supported.length }}개</summary>
        <ul class="claims">
          <li v-for="(claim, index) in supported" :key="index">
            <strong>{{ claim.text }}</strong>
            <div v-if="claim.reason">{{ claim.reason }}</div>
            <small>출처 · {{ claim.sources.join(', ') || '없음' }}</small>
          </li>
        </ul>
      </details>
    </template>
  </div>
</template>

<style scoped>
.verification { margin-block: .75rem; font-size: .85rem; overflow-wrap: anywhere; }
.chip { display: inline-block; padding: .24rem .65rem; border-radius: 1rem; background: #edf0f4; }
.ok { background: #e5f4e9; color: #23583a; }
.check { background: #fff1d4; color: #714500; }
summary { cursor: pointer; min-height: 44px; display: flex; align-items: center; }
summary.chip { display: inline-flex; min-height: 44px; padding-block: 10px; }
summary.chip::after { content: ' ▾'; }
details[open] > summary.chip::after { content: ' ▴'; }
.supported { margin-top: .45rem; }
.scores { display: flex; flex-wrap: wrap; gap: .25rem .8rem; margin: .5rem 0 0; color: #3d544d; }
.scores b { color: var(--green); }
.scores small { color: var(--muted); }
.scores .comment { flex-basis: 100%; color: var(--muted); }
.claims { padding-inline-start: 1.35rem; margin-block: .45rem; }
.claims li + li { margin-top: .5rem; }
.spinner {
  display: inline-block; width: .65rem; height: .65rem; border: 1px solid currentColor;
  border-right-color: transparent; border-radius: 50%; animation: spin 1s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .spinner { animation: none; } }
</style>
