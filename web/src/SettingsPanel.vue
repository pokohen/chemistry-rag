<script setup lang="ts">
import type { ImageMode, RetrievalMode } from './api'

const imageMode = defineModel<ImageMode>('imageMode', { required: true })
const retrieval = defineModel<RetrievalMode>('retrieval', { required: true })
const verify = defineModel<boolean>('verify', { required: true })
const k = defineModel<number>('k', { required: true })

const modes: { value: ImageMode; label: string; caption: string }[] = [
  { value: 'off', label: '끄기', caption: '검색된 본문만 답변에 사용합니다.' },
  { value: 'auto', label: '자동', caption: '검색 결과에서 그림이 있는 페이지를 골라 보냅니다.' },
  { value: 'tool', label: '도구', caption: 'Claude가 필요한 PDF 페이지를 직접 요청합니다.' },
]
const retrievalModes: { value: RetrievalMode; label: string; caption: string }[] = [
  { value: 'basic', label: '기본', caption: '질문 그대로 키워드·의미 검색을 합니다.' },
  { value: 'translate', label: '번역', caption: '영어로도 함께 검색해 영어 교재를 놓치지 않습니다.' },
  { value: 'rerank', label: '번역+재정렬', caption: '영어로도 찾은 뒤 Claude가 관련도로 다시 정렬합니다. 몇 초 더 걸립니다.' },
]
</script>

<template>
  <section class="panel-section">
    <h2>검색 설정</h2>
    <fieldset>
      <legend>페이지 이미지</legend>
      <div class="segments">
        <label v-for="mode in modes" :key="mode.value">
          <input v-model="imageMode" type="radio" name="image-mode" :value="mode.value">
          <span>{{ mode.label }}</span>
        </label>
      </div>
      <p class="hint">{{ modes.find(mode => mode.value === imageMode)?.caption }}</p>
    </fieldset>
    <fieldset>
      <legend>검색 방식</legend>
      <div class="segments">
        <label v-for="option in retrievalModes" :key="option.value">
          <input v-model="retrieval" type="radio" name="retrieval-mode" :value="option.value">
          <span>{{ option.label }}</span>
        </label>
      </div>
      <p class="hint">{{ retrievalModes.find(option => option.value === retrieval)?.caption }}</p>
    </fieldset>
    <label class="setting-row"><span>답변 평가</span><input v-model="verify" type="checkbox"></label>
    <p class="hint">답변의 근거를 확인하고 점수를 매겨요. 근거 없는 주장이나 빠진 내용이 보이면 한 번 더 답해요.</p>
    <label class="setting-row"><span>검색할 청크 수</span>
      <select v-model.number="k"><option v-for="n in 8" :key="n" :value="n + 2">{{ n + 2 }}</option></select>
    </label>
  </section>
</template>
