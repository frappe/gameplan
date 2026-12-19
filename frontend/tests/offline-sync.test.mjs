// Offline downloads keep the past month of discussions on the device, filed where the app's
// own resources read them. These tests run the real sync against an in-memory IndexedDB and a
// fake index/bundle server: what a run stores, what it asks for, how it resumes when cut off,
// and what it removes when access is lost. The settings journey is walked once in
// cypress/e2e/offline/downloads.cy.ts.
import './support/register.mjs'
import assert from 'node:assert/strict'
import { afterEach, beforeEach, describe, test } from 'node:test'
import { requests, resetServer, server, toasts } from './support/stubs/frappe-ui.mjs'
import { resetDatabases, storeContents } from './support/stubs/idb-keyval.mjs'
import { session } from './support/stubs/session.mjs'
import { network } from './support/stubs/vueuse.mjs'

globalThis.window = globalThis
globalThis.document = { visibilityState: 'visible', cookie: '', addEventListener() {} }
const workerMessages = []
Object.defineProperty(navigator, 'serviceWorker', {
  configurable: true,
  value: {
    controller: { postMessage: (message) => workerMessages.push(message) },
    addEventListener() {},
  },
})

const offline = await import('../src/data/offlineDownloads.ts')
const { cacheFor } = await import('../src/data/offline/cache.ts')
const { commentsCacheKey } = await import('../src/data/discussionTimeline.ts')
const { communityFeedKey, discussionFeedKey, spaceFeedKey } =
  await import('../src/data/discussions.ts')

const MEMBER = 'member@example.com'
const OTHER = 'member2@example.com'
const INDEX = 'gameplan.offline_downloads.get_offline_index'
const BUNDLE = 'gameplan.offline_downloads.get_offline_bundle'
const META = 'gameplan:offline-downloads'

/** idb-keyval's default store, which frappe-ui's resources cache into. */
const cached = storeContents()
const cache = cacheFor(MEMBER)
const docKey = (name, user = MEMBER) => cacheFor(user).docKey('GP Discussion', name)
const reactionsKey = (name) => cache.callKey(['Thread Reactions', 'GP Discussion', name])
const spaceFeed = cache.listKey(discussionFeedKey(spaceFeedKey('space-1')))
const communityFeed = cache.listKey(discussionFeedKey(communityFeedKey('community-1')))
const read = (key) => JSON.parse(cached.get(key) ?? 'null')

/** Discussions the server holds, all inside the download window. */
let discussions
const serverDiscussions = () => ({
  d1: { title: 'Welcome thread', content: '<p>Hello <img src="/files/welcome.png"></p>' },
  d2: { title: 'Browsed thread', content: '<p>Read online</p>' },
})

/** The index for a device holding `names`: everything in the window, all of it changed. */
const indexFor = (names) => (args) => ({
  user: session.user,
  discussions: names,
  reactions: {},
  places: Object.fromEntries(names.map((name) => [name, 'space-1'])),
  changed: names,
  revoked: [],
  synced_at: args.since ? '2026-12-19 10:00:00' : '2026-12-18 09:00:00',
})
const serveIndex = indexFor(['d1'])

const serveBundle = (args) => ({
  user: session.user,
  discussions: args.names.map((name) => ({
    name,
    project: 'space-1',
    team: 'community-1',
    ...discussions[name],
  })),
  rows: args.names.map((name) => ({
    name,
    title: discussions[name].title,
    project: 'space-1',
    team: 'community-1',
    last_post_at: `2026-12-1${name.at(-1)} 08:00:00`,
  })),
  comments: Object.fromEntries(
    args.names.map((name) => [
      name,
      [{ name: `${name}-reply`, content: '<p>Downloaded reply</p>' }],
    ]),
  ),
  activities: {},
  polls: {},
  reactions: Object.fromEntries(args.names.map((name) => [name, [{ emoji: '👍', user: OTHER }]])),
})

/**
 * The offline index and bundle methods, answering for the session user. A test replaces one
 * answer through `answers`, and reads what each was asked in `asked`.
 */
let answers
let asked
function serveOffline({ names = ['d1'] } = {}) {
  asked = { index: [], bundle: [] }
  answers = { index: indexFor(names), bundle: serveBundle }
  server.call = async (method, args) => {
    if (method === INDEX) {
      asked.index.push(args)
      return answers.index(args)
    }
    if (method === BUNDLE) {
      asked.bundle.push(args)
      return answers.bundle(args)
    }
    throw new Error(`Unexpected call ${method}`)
  }
}

const syncNow = () => offline.syncOfflineDownloadsNow()

beforeEach(() => {
  resetDatabases()
  resetServer()
  session.user = MEMBER
  network.isOnline.value = true
  workerMessages.length = 0
  discussions = serverDiscussions()
  serveOffline()
})
afterEach(() => {
  offline.offlineDownloadsEnabled.value = true
})

describe('a first download', () => {
  test('files the window where the app already reads it', async () => {
    await syncNow()

    assert.deepEqual(asked.index, [{ window_days: 30, cached: [], since: null }])
    assert.deepEqual(
      asked.bundle.map((args) => args.names),
      [['d1']],
    )
    // A downloaded discussion opens like a visited one: same keys, same shapes.
    assert.equal(read(docKey('d1')).title, 'Welcome thread')
    assert.equal(read(docKey('d1'))._offlineDownload, true)
    assert.deepEqual(
      read(cache.listKey(commentsCacheKey('GP Discussion', 'd1'))).map((c) => c.name),
      ['d1-reply'],
    )
    assert.deepEqual(read(reactionsKey('d1')), [{ emoji: '👍', user: OTHER }])
    for (const feed of [spaceFeed, communityFeed])
      assert.deepEqual(
        read(feed).map((row) => row.name),
        ['d1'],
      )
    assert.deepEqual(
      (await offline.offlineFeedRows(discussionFeedKey(spaceFeedKey('space-1')))).map(
        (row) => row.name,
      ),
      ['d1'],
      'offline, Load more reads the downloaded rows',
    )

    const meta = cached.get(META)
    assert.deepEqual(
      [meta.places, meta.since, meta.incomplete],
      [{ d1: 'space-1' }, '2026-12-18 09:00:00', false],
    )
    assert.deepEqual([offline.downloads.count, offline.downloads.syncing], [1, false])
    assert.deepEqual(workerMessages, [
      { type: 'CACHE_IMAGES', urls: ['/files/welcome.png'], generation: 'generation-1' },
    ])
  })

  test('keeps the first index timestamp when it is interrupted, and resumes from it', async () => {
    answers.bundle = () => {
      throw new Error('Internal Server Error')
    }
    await assert.rejects(syncNow(), /Internal Server Error/)

    const meta = cached.get(META)
    assert.deepEqual([meta.incomplete, meta.since, meta.places], [true, '2026-12-18 09:00:00', {}])
    assert.equal(cached.has(docKey('d1')), false)
    assert.equal(offline.downloads.incomplete, true)

    serveOffline()
    await syncNow()
    assert.equal(asked.index[0].since, '2026-12-18 09:00:00')
    assert.deepEqual(cached.get(META).places, { d1: 'space-1' })
  })

  test('never files an answer given for another account', async () => {
    // As if another tab signed someone else in while the request was out.
    answers.bundle = (args) => ({ ...serveBundle(args), user: OTHER })
    await assert.rejects(syncNow())

    answers.index = (args) => ({ ...serveIndex(args), user: OTHER })
    await assert.rejects(syncNow())

    const filed = [...cached.keys()].filter((key) => key.includes('GP Discussion/d1'))
    assert.deepEqual(filed, [])
  })

  test('starts over when the stored record is another account’s', async () => {
    cached.set(META, {
      user: OTHER,
      window: 30,
      since: '2026-12-01 00:00:00',
      places: { d1: 'space-1' },
      lastSyncedAt: 1,
      incomplete: false,
    })
    await syncNow()
    assert.deepEqual([asked.index[0].since, asked.index[0].cached], [null, []])
    assert.equal(cached.get(META).user, MEMBER)
  })

  test('needs the connection to turn saving on', async () => {
    network.isOnline.value = false
    offline.offlineDownloadsEnabled.value = false
    assert.equal(offline.setOfflineDownloads(true), undefined)
    assert.ok(toasts.some((t) => t.message === "You're offline. Reconnect to do this."))
    assert.equal(offline.offlineDownloadsEnabled.value, false)
    assert.deepEqual(requests, [])
  })
})

describe('a device that has downloaded', () => {
  beforeEach(async () => {
    await syncNow()
    asked = { index: [], bundle: [] }
    workerMessages.length = 0
  })

  test('costs one index call when nothing changed, and refreshes reactions from it', async () => {
    for (const reactions of [[{ emoji: '💖', user: OTHER }], []]) {
      answers.index = (args) => ({ ...serveIndex(args), changed: [], reactions: { d1: reactions } })
      await syncNow()
      assert.deepEqual(read(reactionsKey('d1')), reactions)
    }
    assert.equal(asked.index.length, 2)
    assert.deepEqual(asked.bundle, [], 'no bundle for an unchanged device')
    assert.deepEqual(asked.index[0].cached, ['d1'], 'downloads are checked for lost access too')
  })

  test('fetches only what changed since the last sync', async () => {
    discussions.d1.content = '<p>Edited since</p>'
    answers.index = (args) => ({ ...serveIndex(args), changed: ['d1'] })
    await syncNow()
    assert.equal(asked.index[0].since, '2026-12-18 09:00:00')
    assert.deepEqual(
      asked.bundle.map((args) => args.names),
      [['d1']],
    )
    assert.equal(read(docKey('d1')).content, '<p>Edited since</p>')
  })

  test('refiles every page of a legacy partial download that has no timestamp', async () => {
    cached.set(META, { ...cached.get(META), since: null, incomplete: true })
    answers.index = (args) => ({ ...serveIndex(args), changed: [] })
    await syncNow()
    assert.equal(asked.index[0].since, null)
    assert.deepEqual(
      asked.bundle.map((args) => args.names),
      [['d1']],
    )
    assert.equal(cached.get(META).incomplete, false)
  })

  test('removes a discussion whose access was lost, from every feed of this account', async () => {
    const retained = [
      { name: 'keep-last', title: 'Last' },
      { name: 'keep-first', title: 'First' },
    ]
    const rows = JSON.stringify([
      retained[0],
      { name: 'd1', title: 'Revoked preview' },
      retained[1],
    ])
    const bookmarks = (user) => cacheFor(user).listKey(['Discussions', 'Bookmarks'])
    cached.set(bookmarks(MEMBER), rows)
    cached.set(bookmarks(OTHER), rows)
    answers.index = (args) => ({
      ...serveIndex(args),
      discussions: [],
      places: {},
      changed: [],
      revoked: ['d1'],
    })

    await syncNow()

    assert.deepEqual(asked.index[0].cached, ['d1'])
    assert.equal(cached.has(docKey('d1')), false)
    assert.equal(cached.has(reactionsKey('d1')), false)
    assert.deepEqual(JSON.parse(cached.get(bookmarks(MEMBER))), retained)
    assert.equal(cached.get(bookmarks(OTHER)), rows, 'another account’s cache is not this run’s')
    assert.equal(cached.has(spaceFeed), false, 'a feed left empty is dropped, not kept empty')
    assert.deepEqual(cached.get(META).places, {})
    assert.deepEqual(workerMessages, [
      { type: 'FORGET_IMAGES', urls: ['/files/welcome.png'], generation: 'generation-1' },
    ])
  })

  test('keeps a readable discussion that leaves the window, but stops updating it', async () => {
    answers.index = (args) => ({ ...serveIndex(args), discussions: [], places: {}, changed: [] })
    await syncNow()
    assert.equal(read(docKey('d1')).title, 'Welcome thread')
    assert.deepEqual(cached.get(META).places, {})
  })
})

describe('turning saving off', () => {
  test('removes the downloads, and keeps what was opened while browsing', async () => {
    serveOffline({ names: ['d1', 'd2'] })
    // d2 was opened online before any download: its document and feed row are the browser's.
    const browsedRow = {
      name: 'd2',
      title: 'Browsed thread',
      project: 'space-1',
      team: 'community-1',
      last_post_at: '2026-12-12 08:00:00',
    }
    cached.set(docKey('d2'), JSON.stringify({ name: 'd2', ...discussions.d2 }))
    cached.set(spaceFeed, JSON.stringify([browsedRow]))
    await syncNow()
    assert.deepEqual(
      read(spaceFeed).map((row) => row.name),
      ['d2', 'd1'],
    )

    await offline.setOfflineDownloads(false)

    assert.equal(cached.has(docKey('d1')), false)
    assert.equal(read(docKey('d2')).title, 'Browsed thread')
    assert.deepEqual(
      read(spaceFeed).map((row) => row.name),
      ['d2'],
    )
    assert.equal(cached.has(communityFeed), false, 'a feed of only downloads goes entirely')
    assert.equal(cached.has(META), false)
    assert.equal(offline.downloads.count, 0)
  })
})
