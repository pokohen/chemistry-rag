<script setup lang="ts">
import type { ImageMode } from './api'

const imageMode = defineModel<ImageMode>('imageMode', { required: true })
const translate = defineModel<boolean>('translate', { required: true })
const verify = defineModel<boolean>('verify', { required: true })
const k = defineModel<number>('k', { required: true })

const modes: { value: ImageMode; label: string; caption: string }[] = [
  { value: 'off', label: '끄기', caption: '검색된 본문만 답변에 사용합니다.' },
  { value: 'auto', label: '자동', caption: '검색 결과에서 그림이 있는 페이지를 골라 보냅니다.' },
  { value: 'tool', label: '도구', caption: 'Claude가 필요한 PDF 페이지를 직접 요청합니다.' },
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
    <label class="setting-row"><span>질문 영어 변환</span><input v-model="translate" type="checkbox"></label>
    <label class="setting-row"><span>답변 검증</span><input v-model="verify" type="checkbox"></label>
    <label class="setting-row"><span>검색할 청크 수</span>
      <select v-model.number="k"><option v-for="n in 8" :key="n" :value="n + 2">{{ n + 2 }}</option></select>
    </label>
  </section>
</template>
