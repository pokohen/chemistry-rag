<script setup lang="ts">
import { ref } from 'vue'
import type { DocumentInfo } from './api'
import { useDocuments } from './useDocuments'

const { documents, sorted, notice, progress, removing, upload, remove } = useDocuments()
const statusLabel = { indexing: '색인 중', ready: '준비됨', error: '색인 실패' }
const dragging = ref(false)
const confirming = ref<number>()
const displayName = (doc: DocumentInfo) => doc.file.replace(/\.pdf$/i, '').replace(/_/g, ' ')

function pickFile(event: Event) {
  const input = event.target as HTMLInputElement
  upload(input.files?.[0])
  input.value = ''
}

function dropFile(event: DragEvent) {
  dragging.value = false
  upload(event.dataTransfer?.files[0])
}

async function confirmRemove(id: number) {
  if (await remove(id)) confirming.value = undefined
}
</script>

<template>
  <section class="panel-section">
    <h2 class="section-heading">문서</h2>
    <label class="dropzone" :class="{ dragging }" @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false" @drop.prevent="dropFile">
      <input type="file" accept=".pdf,application/pdf" :disabled="progress !== undefined" @change="pickFile">
      <span class="upload-icon" aria-hidden="true">↑</span>
      <strong>PDF 올리기</strong><span>끌어다 놓거나 파일 선택 · 최대 50 MB</span>
    </label>
    <div v-if="progress !== undefined" class="upload-progress">
      <progress :value="progress" max="100" aria-label="PDF 업로드 진행률"></progress>
      <span>{{ progress }}%</span>
    </div>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <details v-if="documents.length" class="doc-list">
      <summary>문서 목록 <span>{{ documents.length }}개</span></summary>
      <!-- Scrolls on its own so the search settings below stay in reach. -->
      <div class="doc-items">
        <details v-for="doc in sorted" :key="doc.id" class="document">
          <summary :title="doc.file">
            <span class="document-title">{{ displayName(doc) }}</span>
            <span class="badge" :class="doc.status">{{ statusLabel[doc.status] }}</span>
          </summary>
          <div class="doc-body">
            <div class="doc-meta">
              <span>{{ doc.pages }}쪽 · 청크 {{ doc.chunks }}개 · 그림 {{ doc.figure_pages }}쪽</span>
              <button v-if="doc.status !== 'indexing' && confirming !== doc.id" class="quiet delete"
                :aria-label="`${doc.file} 삭제`" @click="confirming = doc.id">삭제</button>
            </div>
            <p v-if="doc.sections?.length" class="doc-sections">절 {{ doc.sections.join(' · ') }}</p>
            <p class="doc-file">{{ doc.file }}</p>
            <div v-if="confirming === doc.id" class="confirmation">
              <span>이 문서를 삭제할까요?</span>
              <button class="quiet" :disabled="removing" @click="confirming = undefined">취소</button>
              <button class="danger" :disabled="removing" @click="confirmRemove(doc.id)">삭제</button>
            </div>
          </div>
        </details>
      </div>
    </details>
  </section>
</template>
