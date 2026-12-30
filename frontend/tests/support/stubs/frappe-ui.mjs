/**
 * The parts of frappe-ui the tested modules call. Requests go to `server`, which a test fills
 * in with the answers it needs; anything it has not set up fails loudly. Every request and
 * every toast is recorded, so a test can assert on what was sent and shown.
 */
import { ref } from './vue.mjs'

const unexpected = (what) => async (args) => {
  throw new Error(`Unexpected ${what}: ${JSON.stringify(args)}`)
}

const resource = () => ({
  data: null,
  loading: false,
  submit: async () => null,
  reload: async () => null,
  fetch: async () => null,
})

export const server = {}
export const requests = []
export const toasts = []

export function resetServer() {
  Object.assign(server, {
    call: unexpected('call'),
    insert: unexpected('insert'),
    setValue: unexpected('setValue'),
    delete: unexpected('delete'),
    useDoc: resource,
  })
  requests.length = 0
  toasts.length = 0
}
resetServer()

export function call(method, args) {
  requests.push({ type: 'call', method, args })
  return server.call(method, args)
}

/** One doctype's write API, as `useDoctype(doctype)` returns it. */
export function useDoctype(doctype) {
  const resource = (type) => ({
    submit(args) {
      requests.push({ type, doctype, args })
      return server[type](args, doctype)
    },
  })
  return { setValue: resource('setValue'), delete: resource('delete'), insert: resource('insert') }
}

const record = (type) => (message, options) => void toasts.push({ type, message, options })
export const toast = {
  success: record('success'),
  error: record('error'),
  warning: record('warning'),
  info: record('info'),
  dismiss: () => {},
  promise(promise, options) {
    toasts.push({ type: 'promise', message: options?.loading, options })
    return promise
  },
}

export function debounce(fn, wait) {
  let timer = null
  const debounced = (...args) => {
    clearTimeout(timer)
    timer = setTimeout(() => {
      timer = null
      fn(...args)
    }, wait)
  }
  debounced.cancel = () => {
    clearTimeout(timer)
    timer = null
  }
  return debounced
}

export const useList = () => ({ ...resource(), insert: resource(), removeRow() {} })
export const useDoc = (options) => server.useDoc(options)
export const useCall = resource
export const createResource = resource

export const dayjs = () => ({ format: () => '', tz: () => ({ format: () => '' }) })
export const dayjsLocal = dayjs
export const getConfig = () => undefined
export const dialog = () => {}
export const shellScrollContainer = ref(null)

// Types the source imports without `import type`.
export var UseListOptions, CacheKey, Dayjs
