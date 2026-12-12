<script setup lang="ts">
import { nextTick, ref } from 'vue'
import { pageAlt, pageUrl } from './api'
import type { Page } from './api'

const dialog = ref<HTMLDialogElement>()
const page = ref<Page>()

async function open(next: Page) {
  page.value = next
  await nextTick()
  dialog.value?.showModal()
}

defineExpose({ open })
</script>

<template>
  <dialog ref="dialog" class="lightbox" aria-label="PDF 페이지 확대" @click.self="dialog?.close()" @close="page = undefined">
    <div v-if="page" class="lightbox-content">
      <div><strong>{{ pageAlt(page) }}</strong><button class="quiet" autofocus @click="dialog?.close()">닫기 ×</button></div>
      <img :src="pageUrl(page)" :alt="pageAlt(page)">
    </div>
  </dialog>
</template>
