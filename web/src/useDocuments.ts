import { computed, onMounted, onUnmounted, ref } from 'vue'
import { label, responseError } from './api'
import type { DocumentInfo } from './api'

const MAX_UPLOAD = 50 * 1024 * 1024

/** Document list, upload with progress, deletion, and polling while indexing. */
export function useDocuments() {
  const documents = ref<DocumentInfo[]>([])
  // 가나다순, numbers in natural order (2장 before 10장).
  const sorted = computed(() => [...documents.value].sort(
    (a, b) => label(a).localeCompare(label(b), 'ko', { numeric: true, sensitivity: 'base' })))
  const notice = ref('')
  const progress = ref<number>()
  const removing = ref(false)
  let timer: ReturnType<typeof setInterval> | undefined
  let request: XMLHttpRequest | undefined

  async function refresh() {
    const response = await fetch('/api/documents')
    // The site locked (daily budget): polling on would reopen the login prompt every time.
    if (response.status === 401) clearInterval(timer)
    if (!response.ok) throw new Error(await responseError(response, '문서 목록을 불러오지 못했습니다.'))
    documents.value = await response.json()
  }

  const report = (error: unknown) => { notice.value = (error as Error).message }

  function upload(file?: File) {
    if (!file || progress.value !== undefined) return
    notice.value = ''
    if (!file.name.toLowerCase().endsWith('.pdf') || file.size > MAX_UPLOAD) {
      notice.value = '50 MB 이하의 PDF 파일을 선택해 주세요.'
      return
    }
    progress.value = 0
    const xhr = new XMLHttpRequest()
    request = xhr
    xhr.open('POST', '/api/documents')
    xhr.upload.onprogress = event => {
      if (event.lengthComputable) progress.value = Math.round(100 * event.loaded / event.total)
    }
    xhr.onerror = () => { notice.value = '파일을 올리는 중 연결이 끊겼습니다.' }
    xhr.onload = async () => {
      if (xhr.status !== 202) {
        try { notice.value = JSON.parse(xhr.responseText).detail } catch { notice.value = '파일을 올리지 못했습니다.' }
        return
      }
      await refresh().catch(report)
    }
    xhr.onloadend = () => { progress.value = undefined; request = undefined }
    const data = new FormData()
    data.append('file', file)
    xhr.send(data)
  }

  async function remove(id: number) {
    removing.value = true
    notice.value = ''
    try {
      const response = await fetch(`/api/documents/${id}`, { method: 'DELETE' })
      if (!response.ok) throw new Error(await responseError(response, '문서를 삭제하지 못했습니다.'))
      await refresh()
      return true
    } catch (error) {
      report(error)
      return false
    } finally {
      removing.value = false
    }
  }

  onMounted(() => {
    timer = setInterval(() => {
      if (documents.value.some(doc => doc.status === 'indexing')) refresh().catch(report)
    }, 1500)
    refresh().catch(report)
  })
  onUnmounted(() => {
    clearInterval(timer)
    request?.abort()
  })

  return { documents, sorted, notice, progress, removing, upload, remove }
}
