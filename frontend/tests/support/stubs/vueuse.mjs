/** The @vueuse/core functions the tested modules call. `network` is what `useNetwork` reads. */
import { ref, watch } from './vue.mjs'

export const network = { isOnline: ref(true), saveData: ref(false) }
export const useNetwork = () => network

export function watchDebounced(source, callback, { debounce = 0 } = {}) {
  let timer = null
  return watch(source, (...args) => {
    clearTimeout(timer)
    // Unref'd: a reconnect a test leaves pending must not hold the process open.
    timer = setTimeout(() => callback(...args), debounce).unref()
  })
}

/** Starts at `initial` every time: these tests have no storage to come back from. */
export const useLocalStorage = (key, initial) => ref(initial)
export const useDocumentVisibility = () => ref('visible')
