<script setup lang="ts">
import { ref } from 'vue'
defineProps<{ label: string; variant: 'drawer' | 'settings' | 'log' }>()
const dialog = ref<HTMLDialogElement>()
function open() { dialog.value?.showModal() }
function close() { dialog.value?.close() }
function trapFocus(event: KeyboardEvent) {
  if (event.key !== 'Tab' || !dialog.value) return
  const controls = Array.from(dialog.value.querySelectorAll<HTMLElement>(
    'button:enabled, input:enabled, select:enabled, summary, a[href], [tabindex="0"]',
  )).filter(control => control.checkVisibility())
  const first = controls[0]
  const last = controls.at(-1)
  const edge = event.shiftKey ? first : last
  if (document.activeElement !== edge) return
  event.preventDefault()
  const destination = event.shiftKey ? last : first
  destination?.focus()
}
defineExpose({ open })
</script>

<template>
  <dialog ref="dialog" class="overlay" :class="variant" :aria-label="label" @click.self="close" @keydown="trapFocus">
    <div class="overlay-content">
      <button type="button" class="quiet overlay-close" autofocus @click="close">닫기 ×</button>
      <slot />
    </div>
  </dialog>
</template>
