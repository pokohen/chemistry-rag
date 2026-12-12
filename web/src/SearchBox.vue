<script setup lang="ts">
import { ref, watch } from 'vue'
const value = defineModel<string>({ required: true })
defineProps<{ label: string; busy?: boolean; canStop?: boolean }>()
const emit = defineEmits<{ submit: []; stop: [] }>()
const input = ref<HTMLTextAreaElement>()
watch([input, value], () => {
  if (!input.value || CSS.supports('field-sizing', 'content')) return
  input.value.style.height = 'auto'
  input.value.style.height = `${input.value.scrollHeight}px`
}, { flush: 'post' })
function enter(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if (!event.repeat) input.value?.form?.requestSubmit()
}
</script>

<template>
  <form class="search-box" role="search" :aria-label="label" @submit.prevent="!busy && emit('submit')">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">
      <circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 4.5 4.5"/>
    </svg>
    <textarea ref="input" v-model="value" :aria-label="label" :placeholder="label" maxlength="8000"
      rows="1" enterkeyhint="search" @keydown.enter="enter"></textarea>
    <button v-if="busy && canStop" type="button" class="primary" @click="emit('stop')">중지</button>
    <button v-else class="primary" :disabled="busy || !value.trim()">검색</button>
  </form>
</template>
