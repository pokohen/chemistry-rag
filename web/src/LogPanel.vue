<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { renderAnswer } from './citations'
import { fetchLogEntry, fetchLogs, fetchLogSummary } from './api'
import type { EvaluationSummary, LogDay, LogDetail, LogItem, LogPage } from './api'

const items = ref<LogItem[]>([])
const days = ref<LogDay[]>([])
const budget = ref<LogPage['budget']>()
const more = ref(false)
const loading = ref(false)
const error = ref('')
const openId = ref<number>()
const details = ref<Record<number, LogDetail>>({})
const detailErrors = ref<Record<number, string>>({})

const statusLabel: Record<LogItem['status'], string> = {
  done: '답변', error: '오류', refusal: '거절', cancelled: '중지', duplicate: '재사용', budget: '한도 초과',
}
const stageLabel: Record<string, string> = { translate: '번역', rerank: '재정렬', answer: '답변', verify: '평가' }
const verdictLabel: Record<string, string> = {
  unsupported: '근거 없음', sources_conflict: '출처끼리 다름', knowledge_conflict: '일반 지식과 다름',
}
const won = (usd: number) => `$${usd.toFixed(usd >= 1 ? 2 : 3)}`
const seconds = (value: number | null) => value === null ? '–' : `${value.toFixed(1)}초`
const percent = (value?: number) => value === undefined ? '–' : `${Math.round(value * 100)}%`
const time = (iso: string) => new Date(iso).toLocaleString('ko-KR', {
  timeZone: 'Asia/Seoul', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
})
const usedShare = computed(() => budget.value?.limit ? Math.min(1, budget.value.spent / budget.value.limit) : 0)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [page, summary] = await Promise.all([fetchLogs(), fetchLogSummary()])
    items.value = page.items
    budget.value = page.budget
    more.value = page.items.length === 30
    days.value = summary
  } catch (exc) {
    error.value = (exc as Error).message
  } finally {
    loading.value = false
  }
}

async function loadMore() {
  const last = items.value.at(-1)
  if (!last) return
  loading.value = true
  try {
    const page = await fetchLogs(last.id)
    items.value.push(...page.items)
    more.value = page.items.length === 30
    // The "more" button may disappear: move focus to the first row just added.
    const first = page.items[0]
    if (first) {
      await nextTick()
      document.getElementById(`log-row-${first.id}`)?.focus()
    }
  } catch (exc) {
    error.value = (exc as Error).message
  } finally {
    loading.value = false
  }
}

async function toggle(id: number) {
  openId.value = openId.value === id ? undefined : id
  if (openId.value !== undefined && !details.value[id]) await loadDetail(id)
}

async function loadDetail(id: number) {
  delete detailErrors.value[id]
  try {
    details.value[id] = await fetchLogEntry(id)
  } catch (exc) {
    detailErrors.value[id] = (exc as Error).message
  }
}

const scoreText = (evaluation: EvaluationSummary | null | undefined) => evaluation?.scores
  ? `적합 ${evaluation.scores.relevance} · 완결 ${evaluation.scores.completeness} · 명료 ${evaluation.scores.clarity}`
  : ''
const tokens = (usage: Record<string, number | undefined>) =>
  (usage.input_tokens ?? 0) + (usage.cache_read_input_tokens ?? 0) + (usage.cache_creation_input_tokens ?? 0)

defineExpose({ load })
</script>

<template>
  <section class="panel-section log-panel">
    <h2>사용 기록</h2>
    <p class="hint">질문마다 비용·응답 시간과 Claude가 매긴 답변 평가를 남겨요. 시간은 한국 시간이에요.</p>
    <p v-if="error" class="notice" role="alert">{{ error }}</p>

    <div v-if="budget" class="budget">
      <div class="budget-text">
        <strong>오늘 비용 {{ won(budget.spent) }}</strong>
        <span v-if="budget.limit">/ 하루 한도 {{ won(budget.limit) }}</span>
        <span v-else>· 하루 한도 없음</span>
      </div>
      <div v-if="budget.limit" class="meter" role="meter" :aria-valuenow="Math.round(usedShare * 100)"
        aria-valuemin="0" aria-valuemax="100" aria-label="오늘 한도 사용률">
        <i :style="{ width: `${usedShare * 100}%` }" :class="{ high: usedShare >= .8 }"></i>
      </div>
    </div>

    <h3>날짜별 요약 <small>(최근 14일)</small></h3>
    <div v-if="days.length" class="table-scroll" tabindex="0" role="region" aria-label="날짜별 요약 표 (가로로 스크롤)">
      <table class="log-days">
        <thead>
          <tr><th scope="col">날짜</th><th scope="col">질문</th><th scope="col">다시 답함</th><th scope="col">확인 필요</th>
            <th scope="col">근거율</th><th scope="col">평균 점수 (적합·완결·명료)</th><th scope="col">평균 응답</th><th scope="col">비용</th></tr>
        </thead>
        <tbody>
          <tr v-for="day in days" :key="day.day">
            <th scope="row">{{ day.day.slice(5).replace('-', '/') }}</th>
            <td>{{ day.questions }}<small v-if="day.reused || day.failed"> (재사용 {{ day.reused }} · 실패 {{ day.failed }})</small></td>
            <td>{{ day.retried }}</td>
            <td>{{ day.flagged }}</td>
            <td>{{ percent(day.avg_scores?.groundedness) }}</td>
            <td>{{ day.avg_scores ? `${day.avg_scores.relevance.toFixed(1)} · ${day.avg_scores.completeness.toFixed(1)} · ${day.avg_scores.clarity.toFixed(1)}` : '–' }}</td>
            <td>{{ seconds(day.avg_elapsed) }}</td>
            <td>{{ won(day.cost_usd) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!loading" class="hint">아직 기록이 없어요.</p>

    <h3>최근 질문</h3>
    <ol class="log-items">
      <li v-for="item in items" :key="item.id" :class="{ open: openId === item.id }">
        <button :id="`log-row-${item.id}`" type="button" class="log-row" :aria-expanded="openId === item.id"
          :aria-controls="`log-detail-${item.id}`" @click="toggle(item.id)">
          <span class="log-time">{{ time(item.created_at) }}</span>
          <span class="log-question">{{ item.question }}</span>
          <span class="log-tags">
            <span class="tag" :class="item.status">{{ statusLabel[item.status] }}</span>
            <span v-if="item.attempts > 1" class="tag retry">{{ item.attempts }}차 답변</span>
            <span v-if="item.evaluation" class="tag" :class="item.evaluation.overall">
              {{ item.evaluation.overall === 'ok' ? '근거 확인' : '확인 필요' }}</span>
            <span v-if="item.evaluation?.scores" class="tag plain">{{ scoreText(item.evaluation) }}</span>
            <span class="tag plain">{{ item.partial ? '최소 ' : '' }}{{ won(item.cost_usd) }} · {{ seconds(item.elapsed) }}</span>
          </span>
        </button>
        <div v-if="openId === item.id" :id="`log-detail-${item.id}`" class="log-detail">
          <p v-if="detailErrors[item.id]" class="notice" role="alert">
            {{ detailErrors[item.id] }}
            <button type="button" class="quiet" @click="loadDetail(item.id)">다시 시도</button>
          </p>
          <p v-else-if="!details[item.id]" class="hint" role="status">불러오는 중…</p>
          <template v-else>
            <p v-if="details[item.id].message" class="notice">{{ details[item.id].message }}</p>
            <h4>답변</h4>
            <h4 class="log-full-question">질문</h4>
            <p class="log-full-question-text">{{ details[item.id].question }}</p>
            <blockquote v-if="details[item.id].answer" class="answer" tabindex="0" aria-label="기록된 답변 (스크롤)"
              v-html="renderAnswer(details[item.id].answer, [])"></blockquote>
            <p v-else class="hint">(답변 없음)</p>
            <template v-if="details[item.id].evaluations.length">
              <h4>평가</h4>
              <ul class="log-evaluations">
                <li v-for="evaluation in details[item.id].evaluations" :key="evaluation.attempt">
                  <strong>{{ evaluation.attempt }}차</strong>
                  <template v-if="evaluation.status === 'done'">
                    · {{ evaluation.overall === 'ok' ? '근거 확인' : '확인 필요' }} · 근거율 {{ percent(evaluation.groundedness) }}
                    ({{ evaluation.claims }}개 주장) · {{ scoreText(evaluation) }}
                    <div class="hint">{{ evaluation.comment }}</div>
                    <ul v-if="evaluation.flagged?.length">
                      <li v-for="claim in evaluation.flagged" :key="claim.text">{{ verdictLabel[claim.verdict] }} · {{ claim.text }}</li>
                    </ul>
                  </template>
                  <template v-else> · 평가하지 못함</template>
                </li>
              </ul>
            </template>
            <h4>단계별 토큰</h4>
            <p class="hint">
              <span v-for="(usage, stage) in details[item.id].stages" :key="stage" class="stage">
                {{ stageLabel[stage] ?? stage }} 입력 {{ tokens(usage).toLocaleString('ko-KR') }} · 출력 {{ (usage.output_tokens ?? 0).toLocaleString('ko-KR') }}
              </span>
              <span v-if="!Object.keys(details[item.id].stages).length">Claude 호출 없음</span>
            </p>
            <p v-if="details[item.id].partial" class="hint">중지되거나 실패한 호출의 토큰은 알 수 없어, 비용은 최소값이에요.</p>
            <template v-if="details[item.id].retrieval.sources?.length">
              <h4>찾은 페이지</h4>
              <p class="hint">
                {{ details[item.id].retrieval.sources!.map(source => `${source.name} p${source.page}${source.section ? ` §${source.section}` : ''}`).join(' · ') }}
              </p>
            </template>
            <p class="hint">설정 · 검색 {{ details[item.id].settings.retrieval_mode }}{{ details[item.id].settings.reranker ? ` (${details[item.id].settings.reranker})` : '' }} · 이미지 {{ details[item.id].settings.image_mode }}
              · 평가 {{ details[item.id].settings.verify ? '켬' : '끔' }} · 청크 {{ details[item.id].settings.k }}
              · 첫 글자 {{ seconds(details[item.id].ttft) }}</p>
          </template>
        </div>
      </li>
    </ol>
    <p v-if="loading" class="hint" role="status">불러오는 중…</p>
    <button v-if="more && !loading" type="button" class="quiet load-more" @click="loadMore">더 보기</button>
  </section>
</template>
