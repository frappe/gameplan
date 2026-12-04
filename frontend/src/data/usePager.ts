import { ref, type Ref } from 'vue'
import { debounce } from 'frappe-ui'

export function usePager<T>(
  fetchPage: (start: number) => Promise<T[]>,
  pageSize: () => number,
  wait = 0,
) {
  const rows = ref([]) as Ref<T[]>
  const loading = ref(false)
  const error = ref<unknown>(null)
  const hasNextPage = ref(false)
  const isFinished = ref(false)
  let request = 0

  async function load(current: number, reset: boolean) {
    const start = reset ? 0 : rows.value.length
    const limit = pageSize()
    try {
      const page = await fetchPage(start)
      if (current !== request) return
      rows.value = reset ? page : [...rows.value, ...page]
      hasNextPage.value = page.length === limit
      error.value = null
    } catch (e) {
      if (current !== request) return
      error.value = e
      if (reset) {
        rows.value = []
        hasNextPage.value = false
      }
    } finally {
      if (current === request) {
        loading.value = false
        isFinished.value = true
      }
    }
  }
  const loadAfterWait = wait ? debounce(load, wait) : load

  function reload() {
    loading.value = true
    loadAfterWait(++request, true)
  }

  function next() {
    if (loading.value || !hasNextPage.value) return
    loading.value = true
    load(++request, false)
  }

  function cancel() {
    request++
    loading.value = false
  }

  return { rows, loading, error, hasNextPage, isFinished, reload, next, cancel }
}
