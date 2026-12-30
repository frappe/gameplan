/**
 * Loads that can't reach the server while the browser reports a connection, through the real
 * `useDoc` wrapper and shared-document cache. `respond` decides how each request settles.
 */
import './support/register.mjs'
import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'
import { setTimeout as wait } from 'node:timers/promises'
import { network } from './support/stubs/vueuse.mjs'
import { resetServer, server } from './support/stubs/frappe-ui.mjs'
import { ref, watch, withScope } from './support/stubs/vue.mjs'

const { useDoc, revalidateOnReconnect } = await import('../src/data/offline/resources.ts')
const { createSharedDoc } = await import('../src/data/sharedDoc.ts')

const unreachable = () => new TypeError('Failed to fetch')
const succeeds = () => null

let requestCount
let respond

/**
 * Settles as VueUse's `useFetch` does: `error` clears when a request starts, and a request that
 * replaces one in flight aborts it without `loading` dropping in between.
 */
function fetchedDoc({ immediate = true }) {
  const loading = ref(false)
  const isFinished = ref(false)
  const error = ref(null)
  let abortRequestInFlight = () => {}
  async function reload() {
    requestCount++
    abortRequestInFlight()
    loading.value = true
    isFinished.value = false
    error.value = null
    const aborted = await Promise.race([
      wait(1, false),
      new Promise((resolve) => (abortRequestInFlight = () => resolve(true))),
    ])
    if (aborted) return
    error.value = respond()
    loading.value = false
    isFinished.value = true
  }
  if (immediate) Promise.resolve().then(reload)
  return {
    reload,
    get loading() {
      return loading.value
    },
    get isFinished() {
      return isFinished.value
    },
    get error() {
      return error.value
    },
  }
}

async function requestsSentBy(action) {
  requestCount = 0
  const result = await action()
  await wait(30)
  return { result, sent: requestCount }
}

function createDiscussions() {
  const sharedDiscussion = createSharedDoc((name) => useDoc({ doctype: 'GP Discussion', name }))
  return (name) => withScope(() => ({ discussion: revalidateOnReconnect(sharedDiscussion(name)) }))
}

beforeEach(() => {
  resetServer()
  server.useDoc = fetchedDoc
  network.isOnline.value = true
  respond = unreachable
})

test('a discussion that keeps failing is retried once per failure, however many callers share it', async () => {
  const openDiscussion = createDiscussions()

  const firstVisit = await requestsSentBy(() => [openDiscussion('1'), openDiscussion('1')])
  assert.equal(firstVisit.sent, 2)
  const [page, detail] = firstVisit.result
  assert.ok(page.discussion.error)

  const manualRetry = await requestsSentBy(() => page.discussion.reload())
  assert.equal(manualRetry.sent, 2)

  page.dispose()
  detail.dispose()
  const secondVisit = await requestsSentBy(() => [openDiscussion('1'), openDiscussion('1')])
  assert.equal(secondVisit.sent, 2)
})

test('a load that recovers gets a fresh retry for its next failure', async () => {
  const outcomes = [unreachable, succeeds, unreachable, succeeds]
  respond = () => outcomes.shift()()
  const openDiscussion = createDiscussions()

  const firstVisit = await requestsSentBy(() => openDiscussion('1'))
  assert.equal(firstVisit.sent, 2)
  const { discussion } = firstVisit.result
  assert.equal(discussion.error, null)

  const laterFailure = await requestsSentBy(() => discussion.reload())
  assert.equal(laterFailure.sent, 2)
  assert.equal(discussion.error, null)
})

test('a request that replaces the automatic retry gets its own retry', async () => {
  const openDiscussion = createDiscussions()
  const { sent } = await requestsSentBy(() => {
    const page = openDiscussion('1')
    respond = () => {
      if (requestCount === 1) queueMicrotask(() => page.discussion.reload())
      return unreachable()
    }
  })
  assert.equal(sent, 4)
})

test('nothing waiting for a load to finish sees the failure that is being retried', async () => {
  const requestsSentAtFinish = []
  await requestsSentBy(() => {
    const { discussion } = createDiscussions()('1')
    watch(
      () => discussion.isFinished,
      (isFinished) => isFinished && requestsSentAtFinish.push(requestCount),
      { flush: 'sync' },
    )
  })
  assert.deepEqual(requestsSentAtFinish, [2])
})

test('a store made outside a component is retried too', async () => {
  const { sent } = await requestsSentBy(() => useDoc({ doctype: 'GP Team', name: '1' }))
  assert.equal(sent, 2)
})

test('server errors, failures while offline and on-demand calls are not retried', async () => {
  respond = () => new Error('PermissionError')
  const refused = await requestsSentBy(() => createDiscussions()('1'))
  assert.equal(refused.sent, 1)

  respond = unreachable
  const onDemand = useDoc({ doctype: 'GP Discussion', name: '1', immediate: false })
  assert.equal((await requestsSentBy(() => onDemand.reload())).sent, 1)

  network.isOnline.value = false
  const offline = await requestsSentBy(() => createDiscussions()('1'))
  assert.equal(offline.sent, 1)
})
