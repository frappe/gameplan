// Drafts keep one name from their first keystroke: the local copy, the `?draft=` link and the
// GP Draft row all use it. These tests run the real draft store and sync code against an
// in-memory IndexedDB and GP Draft server, for the races a browser test can only stage by
// patching IndexedDB: other tabs, other devices, lost connections and saves still in flight.
// One draft journey per composer is walked in cypress/e2e/discussions/drafts.cy.ts.
import './support/register.mjs'
import assert from 'node:assert/strict'
import { setImmediate as tick } from 'node:timers/promises'
import { afterEach, beforeEach, describe, test } from 'node:test'
import { requests, resetServer, server, toasts } from './support/stubs/frappe-ui.mjs'
import { failNext, resetDatabases, storeContents } from './support/stubs/idb-keyval.mjs'
import { session } from './support/stubs/session.mjs'
import { withScope } from './support/stubs/vue.mjs'
import { network } from './support/stubs/vueuse.mjs'

const store = await import('../src/data/draftStore.ts')
const { reconcileDraft, recoverOrphanedDrafts, deleteDraft, useDraftSync } =
  await import('../src/data/useDraftSync.ts')
const { withLock } = await import('../src/utils/locks.ts')

// A composer races its lookup against an 8-second deadline (RESOLVE_TIMEOUT_MS). Those timers
// are unref'd, so they cannot hold the process open after the last test, and kept in
// `deadlines`, so a test can make one pass at once.
const deadlines = []
const setTimer = globalThis.setTimeout
globalThis.setTimeout = (callback, ms, ...args) => {
  const timer = setTimer(callback, ms, ...args)
  if (ms < 8000) return timer
  deadlines.push(() => {
    clearTimeout(timer)
    callback(...args)
  })
  return timer.unref()
}

const MEMBER = 'member@example.com'
const OTHER = 'member2@example.com'
const DISCUSSION = 'discussion-1'
const NEW_DISCUSSION = { type: 'Discussion', mode: 'New' }
const REPLY = {
  type: 'Comment',
  mode: 'New',
  referenceDoctype: 'GP Discussion',
  referenceName: DISCUSSION,
}

/** The raw IndexedDB records, keyed by draft name. */
const local = storeContents('gameplan-drafts', 'records')

function record(overrides = {}) {
  return {
    key: 'localdraft0000000001',
    identity: NEW_DISCUSSION,
    payload: { title: 'Plans', content: '<p>Body</p>', project: 'space-1' },
    saved: false,
    user: MEMBER,
    updatedAt: 2000,
    syncedAt: null,
    ...overrides,
  }
}

const error = (type) => Object.assign(new Error(type), { type })

/**
 * GP Draft rows as the server keeps them. A deleted name stays refused: creating it again
 * fails, so an old tab can never bring a deleted draft back.
 */
function draftServer() {
  const rows = new Map()
  const gone = new Set()
  const readable = new Set([DISCUSSION, 'space-1'])
  server.insert = async (fields) => {
    if (gone.has(fields.name)) throw error('DoesNotExistError')
    if (rows.has(fields.name)) throw error('DuplicateEntryError')
    const row = { owner: session.user, ...fields }
    rows.set(fields.name, row)
    return row
  }
  server.setValue = async ({ name, ...fields }) => {
    const row = rows.get(name)
    if (!row) throw error('DoesNotExistError')
    return Object.assign(row, fields)
  }
  server.delete = async ({ name }) => {
    if (!rows.delete(name)) throw error('DoesNotExistError')
    gone.add(name)
  }
  server.call = async (method, args) => {
    if (method.endsWith('.find_my_draft')) {
      const mine = [...rows.values()].filter(
        (row) =>
          row.owner === session.user &&
          row.type === args.type &&
          row.reference_name === args.reference_name,
      )
      return mine.at(-1) ?? null
    }
    if (method === 'frappe.client.get') {
      if (!rows.has(args.name)) throw error('DoesNotExistError')
      return rows.get(args.name)
    }
    if (method === 'frappe.client.get_value') {
      return readable.has(args.filters.name) ? { name: args.filters.name } : null
    }
    throw new Error(`Unexpected call ${method}`)
  }
  return {
    rows,
    readable,
    /** Another tab or device deletes the row. */
    deleteElsewhere(name) {
      rows.delete(name)
      gone.add(name)
    },
  }
}

const writes = () => requests.filter((r) => ['insert', 'setValue', 'delete'].includes(r.type))

/** Messages other tabs would receive. */
let broadcasts
let channel
beforeEach(() => {
  resetDatabases()
  resetServer()
  session.user = MEMBER
  network.isOnline.value = true
  broadcasts = []
  channel = new BroadcastChannel('gameplan-drafts')
  channel.addEventListener('message', (event) => broadcasts.push(event.data))
})
afterEach(() => channel.close())

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

/** Waits up to two seconds for `predicate`, which debounced saves and lookups settle well within. */
async function until(predicate, what) {
  const deadline = Date.now() + 2000
  while (!predicate()) {
    if (Date.now() > deadline) assert.fail(`timed out waiting for ${what}`)
    await sleep(1)
  }
}

describe('the local store', () => {
  // Each of these loads its own copy of the store, because records from older versions are
  // converted once, on the first read or write after the app loads.
  let fresh = 0
  const freshStore = () => import(`../src/data/draftStore.ts?fresh=${++fresh}`)

  test('converts drafts from older versions, past a record it cannot read', async () => {
    const legacy = { identity: NEW_DISCUSSION, payload: record().payload, user: MEMBER }
    local.set('broken-record', null)
    local.set('Discussion::New', { ...legacy, updatedAt: 1, syncedAt: null })
    local.set('Comment::New::GP Discussion::discussion-1', {
      ...legacy,
      identity: REPLY,
      serverName: 'serverdraft000000001',
    })
    local.set('Discussion::deleted', { ...legacy, deleted: true })
    local.set('Discussion::no-identity', { payload: legacy.payload })
    local.set('unflaggedrecord00001', {
      ...record({ key: 'unflaggedrecord00001' }),
      saved: undefined,
    })

    const records = await (await freshStore()).listDraftRecords()

    const byIdentity = (type) => records.filter((r) => r.identity.type === type)
    assert.equal(records.length, 3)
    const [discussion, unflagged] = byIdentity('Discussion').sort(
      (a, b) => a.updatedAt - b.updatedAt,
    )
    assert.match(discussion.key, /^[a-z0-9]{20}$/, 'a legacy draft gets a name of its own')
    assert.equal(discussion.saved, false)
    assert.deepEqual(
      [byIdentity('Comment')[0].key, byIdentity('Comment')[0].saved],
      ['serverdraft000000001', true],
      'a legacy draft that reached the server keeps the name of its row',
    )
    assert.deepEqual([unflagged.key, unflagged.saved], ['unflaggedrecord00001', false])
    assert.equal(local.has('broken-record'), false)
  })

  test('tries the conversion again after a passing storage failure, without a reload', async () => {
    const drafts = await freshStore()
    failNext('getAllKeys', new DOMException('Temporary IndexedDB failure', 'UnknownError'))
    await assert.rejects(drafts.getDraftRecord('anything'), /Temporary IndexedDB failure/)

    await drafts.putDraftRecord(record())
    assert.equal((await drafts.getDraftRecord(record().key)).payload.content, '<p>Body</p>')
  })

  test('keeps a record saved once saved, whatever a tab that missed the save writes', async () => {
    await store.putDraftRecord(record({ saved: true }))
    await store.putDraftRecord(record({ saved: false, payload: { content: '<p>Later</p>' } }))
    const stored = await store.getDraftRecord(record().key)
    assert.deepEqual([stored.saved, stored.payload.content], [true, '<p>Later</p>'])
  })

  test('moves only a copy with edits the server has not seen', async () => {
    await store.putDraftRecord(record({ saved: true, syncedAt: 2000 }))
    assert.equal(await store.moveDraftRecord(record().key, 'replacement000000001'), null)

    await store.putDraftRecord(record({ saved: true, updatedAt: 3000, syncedAt: 2000 }))
    const moved = await store.moveDraftRecord(record().key, 'replacement000000001')
    assert.deepEqual(
      [moved.key, moved.saved, moved.updatedAt],
      ['replacement000000001', false, 3000],
    )
    assert.deepEqual([...local.keys()], ['replacement000000001'])
  })

  test('counts a title or a body as content, and an empty editor as none', () => {
    assert.equal(store.hasContent({ title: '', content: '<p></p>' }), false)
    assert.equal(store.hasContent({ title: '  ', content: '<p>&nbsp;</p><br>' }), false)
    assert.equal(store.hasContent({ title: 'Only a title', content: '<p></p>' }), true)
    assert.equal(store.hasContent({ content: '<div data-type="poll"></div>' }), true)
  })
})

describe('where a composer starts', () => {
  const seed = { title: '', content: '', project: null }
  const start = (input) =>
    reconcileDraft({
      local: null,
      server: null,
      seed,
      sessionUser: MEMBER,
      opened: null,
      name: 'newdraft',
      ...input,
    })

  test('prefers edits made here that the server has not seen', () => {
    const draft = start({
      local: record({ saved: true, updatedAt: 3000, syncedAt: 2000 }),
      server: { name: record().key, owner: MEMBER, content: '<p>Older</p>' },
    })
    assert.deepEqual(
      [draft.payload.content, draft.saved, draft.restored],
      ['<p>Body</p>', true, true],
    )
  })

  test('takes the server copy over a synced local one, and writes it locally', () => {
    const draft = start({
      local: record({ syncedAt: 2000 }),
      server: {
        name: record().key,
        owner: MEMBER,
        title: 'From another device',
        content: '<p>New</p>',
      },
    })
    assert.deepEqual(
      [draft.payload.title, draft.payload.content, draft.needsLocalWrite],
      ['From another device', '<p>New</p>', true],
    )
  })

  test('never restores another account’s copy left in a shared browser', () => {
    for (const user of [OTHER, undefined]) {
      const draft = start({ local: record({ user }) })
      assert.deepEqual([draft.name, draft.restored, draft.owner], ['newdraft', false, MEMBER])
    }
  })

  test('opens someone else’s draft read-only, under their name', () => {
    const draft = start({
      local: record(),
      server: { name: 'shared', owner: OTHER, title: 'Theirs', content: '<p>Shared</p>' },
      opened: 'shared',
    })
    assert.deepEqual([draft.name, draft.owner, draft.payload.title], ['shared', OTHER, 'Theirs'])
  })

  test('keeps a draft opened by name read-only until a copy says whose it is', () => {
    assert.equal(start({ opened: 'unknown' }).owner, null)
    assert.equal(start({}).owner, MEMBER, 'a new composition is the writer’s own')
  })

  test('shapes a server copy like the composer, so a reply never grows a title', () => {
    const draft = start({
      seed: { content: '' },
      server: { name: 'reply', owner: MEMBER, title: '', content: '<p>Reply</p>' },
    })
    assert.deepEqual(draft.payload, { content: '<p>Reply</p>' })
  })
})

describe('saving drafts left only on this device', () => {
  test('saves a discussion started offline under the name it had from the start', async () => {
    const { rows } = draftServer()
    local.set('mine0000000000000001', record({ key: 'mine0000000000000001' }))
    local.set('theirs00000000000001', record({ key: 'theirs00000000000001', user: OTHER }))
    local.set(
      'empty000000000000001',
      record({ key: 'empty000000000000001', payload: { content: '<p></p>' } }),
    )
    local.set(
      'edit0000000000000001',
      record({
        key: 'edit0000000000000001',
        identity: {
          type: 'Discussion',
          mode: 'Edit',
          referenceDoctype: 'GP Discussion',
          referenceName: DISCUSSION,
        },
      }),
    )

    assert.equal(await recoverOrphanedDrafts(), 1)

    assert.deepEqual([...rows.keys()], ['mine0000000000000001'])
    assert.equal(rows.get('mine0000000000000001').title, 'Plans')
    const saved = local.get('mine0000000000000001')
    assert.deepEqual([saved.saved, saved.syncedAt >= saved.updatedAt], [true, true])
    assert.ok(broadcasts.some((change) => change.key === 'mine0000000000000001'))
  })

  test('keeps a reply whose discussion can no longer be reached', async () => {
    const { rows, readable } = draftServer()
    readable.delete(DISCUSSION)
    local.set(
      'reply000000000000001',
      record({
        key: 'reply000000000000001',
        identity: REPLY,
        payload: { content: '<p>Reply</p>' },
      }),
    )

    assert.equal(await recoverOrphanedDrafts(), 0)
    assert.equal(rows.size, 0)
    assert.ok(local.has('reply000000000000001'))
  })

  test('keeps edits typed while the save was in flight', async () => {
    const { rows } = draftServer()
    const insert = server.insert
    server.insert = async (fields) => {
      await store.putDraftRecord({
        ...record(),
        payload: { ...record().payload, content: '<p>Body, and more</p>' },
        updatedAt: 5000,
      })
      return insert(fields)
    }
    local.set(record().key, record())

    await recoverOrphanedDrafts()

    const stored = local.get(record().key)
    assert.equal(rows.get(record().key).content, '<p>Body</p>')
    assert.deepEqual(
      [stored.payload.content, stored.saved, stored.updatedAt > stored.syncedAt],
      ['<p>Body, and more</p>', true, true],
      'the newer edit is still waiting to be saved',
    )
  })

  test('moves reply edits displaced by another device’s reply to a draft of their own', async () => {
    const { rows, deleteElsewhere } = draftServer()
    rows.set('original000000000001', {
      name: 'original000000000001',
      owner: MEMBER,
      type: 'Comment',
      reference_name: DISCUSSION,
      content: '<p>My saved reply</p>',
    })
    rows.set('otherdevice000000001', {
      name: 'otherdevice000000001',
      owner: MEMBER,
      type: 'Comment',
      reference_name: DISCUSSION,
      content: '<p>Other device reply</p>',
    })
    // The server keeps one reply draft per discussion, so the other device's replaced ours.
    deleteElsewhere('original000000000001')
    local.set(
      'original000000000001',
      record({
        key: 'original000000000001',
        identity: REPLY,
        payload: { content: '<p>My saved reply with unsynced edits</p>' },
        saved: true,
        updatedAt: 3000,
        syncedAt: 2000,
      }),
    )

    assert.equal(await recoverOrphanedDrafts(), 1)

    const [replacement] = [...local.values()]
    assert.equal(local.size, 1)
    assert.notEqual(replacement.key, 'original000000000001')
    assert.equal(rows.get(replacement.key).content, '<p>My saved reply with unsynced edits</p>')
    assert.equal(rows.get('otherdevice000000001').content, '<p>Other device reply</p>')
    assert.ok(
      broadcasts.some(
        (c) => c.key === 'original000000000001' && c.replacementKey === replacement.key,
      ),
    )
  })

  test('drops a draft deleted elsewhere instead of bringing it back', async () => {
    const { rows, deleteElsewhere } = draftServer()
    rows.set(record().key, { name: record().key, owner: MEMBER, content: '<p>Body</p>' })
    deleteElsewhere(record().key)
    local.set(record().key, record({ saved: true, updatedAt: 3000, syncedAt: 2000 }))

    assert.equal(await recoverOrphanedDrafts(), 0)
    assert.equal(local.size, 0)
    assert.equal(rows.size, 0)
  })

  test('does not upload a draft deleted while its save waited for the lock', async () => {
    draftServer()
    local.set(record().key, record())
    let release
    const held = new Promise((resolve) => (release = resolve))
    const lock = withLock(`gp-draft:${record().key}`, () => held)

    const recovery = recoverOrphanedDrafts()
    await until(
      () => requests.some((r) => r.method === 'frappe.client.get_value'),
      'the save to queue',
    )
    await tick()
    await store.deleteDraftRecord(record().key)
    release()
    await lock

    assert.equal(await recovery, 0)
    assert.deepEqual(writes(), [])
  })
})

describe('deleting a draft', () => {
  test('deletes one never saved without asking the server', async () => {
    draftServer()
    local.set(record().key, record())
    await deleteDraft(record().key)
    assert.deepEqual(writes(), [])
    assert.equal(local.size, 0)
  })

  test('keeps the draft when the server refuses, so the delete can be tried again', async () => {
    const { rows } = draftServer()
    rows.set(record().key, { name: record().key, owner: MEMBER })
    local.set(record().key, record({ saved: true }))
    const remove = server.delete
    server.delete = async () => {
      throw Object.assign(new Error('Discard temporarily unavailable'), { type: 'ValidationError' })
    }

    await assert.rejects(deleteDraft(record().key), /temporarily unavailable/)
    assert.ok(local.has(record().key))

    server.delete = remove
    await deleteDraft(record().key)
    assert.deepEqual([local.size, rows.size], [0, 0])
  })

  test('counts a row already deleted elsewhere as deleted', async () => {
    draftServer()
    local.set(record().key, record({ saved: true }))
    await deleteDraft(record().key)
    assert.equal(local.size, 0)
  })
})

describe('a composer', () => {
  let composers = []
  afterEach(() => {
    for (const composer of composers.splice(0)) composer.dispose()
  })

  function open(options) {
    const composer = withScope(() => useDraftSync({ debounceMs: 1, ...options }))
    composers.push(composer)
    return composer
  }
  /**
   * Waits for the draft to load. A loaded server copy is stamped as synced at that moment, so
   * an edit made within the same millisecond would count as saved; a person's never is.
   */
  const opened = async (composer) => {
    await until(() => composer.data.value, 'the draft to load')
    await sleep(2)
  }
  const type = (composer, change) => {
    composer.data.value = { ...composer.data.value, ...change }
  }
  const discussionSeed = () => ({ title: '', content: '', project: 'space-1' })

  test('saves a new discussion under one name, including edits typed while it saved', async () => {
    const { rows } = draftServer()
    const created = []
    let finishInsert
    const insert = server.insert
    server.insert = (fields) =>
      new Promise((resolve) => (finishInsert = () => resolve(insert(fields))))

    const composer = open({
      identity: NEW_DISCUSSION,
      initialPayload: discussionSeed,
      onCreate: (name) => created.push(name),
    })
    await opened(composer)
    type(composer, { title: 'Roadmap', content: '<p>First edit.</p>' })
    await until(() => finishInsert, 'the first save')

    await sleep(2)
    type(composer, { content: '<p>First edit. Late edit.</p>' })
    await until(
      () => local.get(composer.name.value)?.payload.content.includes('Late'),
      'the local copy',
    )
    finishInsert()
    await until(
      () => rows.get(composer.name.value)?.content?.includes('Late'),
      'the late edit to save',
    )

    assert.deepEqual(created, [composer.name.value])
    assert.deepEqual([...rows.keys()], [composer.name.value])
    assert.equal(composer.dirty.value, false)
  })

  test('never auto-saves an emptied body over a stored one, but publishing sends it', async () => {
    const { rows } = draftServer()
    const name = record().key
    rows.set(name, {
      name,
      owner: MEMBER,
      type: 'Discussion',
      title: 'Plans',
      content: '<p>Body</p>',
      project: 'space-1',
    })
    local.set(name, record({ saved: true, syncedAt: 2000 }))

    const composer = open({
      identity: NEW_DISCUSSION,
      draftName: name,
      initialPayload: discussionSeed,
    })
    await opened(composer)
    // One stray select-all and delete empties the body; the title is still being edited.
    type(composer, { title: 'Plans, edited', content: '<p></p>' })
    await sleep(10)

    assert.deepEqual(writes(), [])
    assert.equal(local.get(name).payload.content, '<p>Body</p>')

    await composer.flush({ allowEmptyBody: true })
    assert.deepEqual([rows.get(name).title, rows.get(name).content], ['Plans, edited', '<p></p>'])
  })

  test('opens another member’s shared draft read-only and never saves a copy', async () => {
    const { rows } = draftServer()
    rows.set('shared00000000000001', {
      name: 'shared00000000000001',
      owner: MEMBER,
      type: 'Discussion',
      title: 'Shared',
      content: '<pre><code>const shared = true</code></pre>',
    })
    session.user = OTHER

    const composer = open({
      identity: NEW_DISCUSSION,
      draftName: 'shared00000000000001',
      initialPayload: discussionSeed,
    })
    await opened(composer)
    assert.equal(composer.owner.value, MEMBER)
    // The editor rewrites code blocks and images on first render: not an edit to save.
    type(composer, { content: '<pre><code class="language-js">const shared = true</code></pre>' })
    await sleep(10)
    await composer.flush()
    composer.dispose()

    assert.deepEqual(writes(), [])
    assert.equal(local.size, 0)
  })

  test('stays read-only when a shared draft cannot be loaded', async () => {
    draftServer()
    server.call = async () => {
      throw Object.assign(new Error('Internal Server Error'), { type: 'InternalServerError' })
    }

    const composer = open({
      identity: NEW_DISCUSSION,
      draftName: 'shared00000000000001',
      initialPayload: discussionSeed,
    })
    await opened(composer)
    assert.deepEqual([composer.loadFailed.value, composer.owner.value], [true, null])
    type(composer, { title: 'Typed into a draft that might not be mine' })
    await sleep(10)

    assert.deepEqual(writes(), [])
    assert.equal(local.size, 0)
  })

  test('drops a draft deleted in another tab, and says so', async () => {
    const { rows, deleteElsewhere } = draftServer()
    rows.set(record().key, {
      name: record().key,
      owner: MEMBER,
      type: 'Discussion',
      title: 'Plans',
      content: '<p>Body</p>',
    })
    local.set(record().key, record({ saved: true, syncedAt: 2000 }))
    const composer = open({
      identity: NEW_DISCUSSION,
      draftName: record().key,
      initialPayload: discussionSeed,
    })
    await opened(composer)

    deleteElsewhere(record().key)
    type(composer, { content: '<p>Body and more</p>' })
    await until(() => toasts.some((t) => /draft was deleted/.test(t.message)), 'the warning')

    assert.equal(local.has(record().key), false)
    assert.equal(rows.size, 0, 'the deleted name is not created again')
    assert.deepEqual([composer.data.value.title, composer.name.value === record().key], ['', false])
  })

  test('takes newer edits another tab moved to a new name over its older buffer', async () => {
    const { rows } = draftServer()
    rows.set('original000000000001', {
      name: 'original000000000001',
      owner: MEMBER,
      type: 'Comment',
      reference_name: DISCUSSION,
      content: '<p>My saved reply</p>',
    })
    const older = record({
      key: 'original000000000001',
      identity: REPLY,
      payload: { content: '<p>My saved reply with older unsynced edits</p>' },
      saved: true,
      updatedAt: 3000,
      syncedAt: 2000,
    })
    local.set(older.key, older)
    network.isOnline.value = false

    const composer = open({ identity: REPLY })
    await opened(composer)
    assert.equal(composer.data.value.content, older.payload.content)

    // Another tab stored newer text, then recovery moved it while this editor stayed open.
    local.set('replacement000000001', {
      ...older,
      key: 'replacement000000001',
      saved: false,
      updatedAt: older.updatedAt + 1,
      payload: { content: '<p>Newer edits saved by another tab</p>' },
    })
    local.delete(older.key)
    channel.postMessage({ key: older.key, replacementKey: 'replacement000000001' })

    await until(() => composer.name.value === 'replacement000000001', 'the replacement')
    assert.equal(composer.data.value.content, '<p>Newer edits saved by another tab</p>')
    assert.deepEqual([...local.keys()], ['replacement000000001'])
  })

  test('restores a reply’s draft, and posting the reply clears it', async () => {
    draftServer()
    local.set(
      'reply000000000000001',
      record({
        key: 'reply000000000000001',
        identity: REPLY,
        payload: { content: '<p>Half-written reply</p>' },
      }),
    )

    const composer = open({ identity: REPLY })
    await opened(composer)
    assert.deepEqual(
      [composer.restored.value, composer.data.value.content],
      [true, '<p>Half-written reply</p>'],
    )

    const posted = await composer.commit(async ({ draft }) => ({ comment: 'c1', draft }))

    assert.equal(posted.draft, 'reply000000000000001', 'the write names its draft to the server')
    assert.equal(local.size, 0)
    assert.equal(composer.data.value.content, '')
    assert.notEqual(composer.name.value, 'reply000000000000001', 'the next reply is a new draft')
  })

  // The server keeps one reply draft per discussion, so a reply started on another device
  // replaces the one saved here.
  function replyReplacedElsewhere() {
    const { rows, deleteElsewhere } = draftServer()
    const mine = { key: 'original000000000001', content: '<p>My saved reply</p>' }
    rows.set(mine.key, {
      name: mine.key,
      owner: MEMBER,
      type: 'Comment',
      reference_name: DISCUSSION,
      content: mine.content,
    })
    return {
      rows,
      name: mine.key,
      replace() {
        deleteElsewhere(mine.key)
        rows.set('otherdevice000000001', {
          name: 'otherdevice000000001',
          owner: MEMBER,
          type: 'Comment',
          reference_name: DISCUSSION,
          content: '<p>Other device reply</p>',
        })
      },
    }
  }

  test('opens a reply with the edits made here when another device replaced its draft', async () => {
    const { rows, name, replace } = replyReplacedElsewhere()
    replace()
    const typed = '<p>My saved reply with unsynced edits</p>'
    local.set(
      name,
      record({
        key: name,
        identity: REPLY,
        payload: { content: typed },
        saved: true,
        updatedAt: 3000,
        syncedAt: 2000,
      }),
    )

    const composer = open({ identity: REPLY })
    await opened(composer)

    assert.equal(composer.data.value.content, typed)
    assert.notEqual(composer.name.value, name, 'the deleted name is not used again')
    assert.deepEqual(
      [...local.values()].map((r) => r.payload.content),
      [typed],
    )
    assert.equal(rows.get('otherdevice000000001').content, '<p>Other device reply</p>')
  })

  test('keeps typing in an open reply whose draft another device replaced', async () => {
    const { rows, name, replace } = replyReplacedElsewhere()
    const composer = open({ identity: REPLY })
    await opened(composer)
    assert.equal(composer.name.value, name)

    replace()
    const typed = '<p>My saved reply, still being written</p>'
    type(composer, { content: typed })
    await until(() => rows.get(composer.name.value)?.content === typed, 'the reply to save')

    assert.notEqual(composer.name.value, name)
    assert.equal(composer.data.value.content, typed)
    assert.equal(rows.get('otherdevice000000001').content, '<p>Other device reply</p>')
  })

  test('opens the copy kept here, still editable, when the server cannot be asked', async () => {
    draftServer()
    local.set(record().key, record({ saved: true, syncedAt: 2000 }))
    server.call = async () => {
      throw Object.assign(new Error('Draft lookup failed'), { type: 'InternalServerError' })
    }

    const composer = open({
      identity: NEW_DISCUSSION,
      draftName: record().key,
      initialPayload: discussionSeed,
    })
    await opened(composer)
    assert.deepEqual([composer.loadFailed.value, composer.owner.value], [false, MEMBER])
    assert.equal(composer.data.value.content, '<p>Body</p>')

    type(composer, { content: '<p>Body, and more</p>' })
    await until(
      () => local.get(record().key)?.payload.content === '<p>Body, and more</p>',
      'the local copy',
    )
  })

  test('keeps the reply and its draft when posting it fails', async () => {
    const { rows } = draftServer()
    const composer = open({ identity: REPLY })
    await opened(composer)
    type(composer, { content: '<p>A long reply</p>' })
    await until(() => rows.size === 1, 'the draft to save')
    const name = composer.name.value

    await assert.rejects(
      composer.commit(async () => {
        throw new Error('Comment temporarily unavailable')
      }),
      /temporarily unavailable/,
    )

    assert.deepEqual(
      [composer.name.value, composer.data.value.content],
      [name, '<p>A long reply</p>'],
    )
    assert.equal(local.get(name).payload.content, '<p>A long reply</p>')
    assert.equal(rows.get(name).content, '<p>A long reply</p>')
  })

  test('takes no typing while the draft loads, and opens anyway when the lookup hangs', async () => {
    draftServer()
    let answer
    server.call = () => new Promise((resolve) => (answer = resolve))
    const composer = open({ identity: REPLY })
    await until(() => answer, 'the lookup to start')
    assert.deepEqual([composer.isLoading.value, composer.data.value], [true, null])

    deadlines.pop()()
    await opened(composer)
    assert.deepEqual([composer.isLoading.value, composer.owner.value], [false, MEMBER])
    type(composer, { content: '<p>Written while the lookup hung.</p>' })

    // The late answer does not reach in and replace what was typed meanwhile.
    answer({
      name: 'late',
      owner: MEMBER,
      type: 'Comment',
      reference_name: DISCUSSION,
      content: '<p>Late copy</p>',
    })
    await sleep(10)
    assert.equal(composer.data.value.content, '<p>Written while the lookup hung.</p>')
  })

  test('refuses to discard a saved draft offline, and keeps it', async () => {
    const { rows } = draftServer()
    rows.set('reply000000000000001', {
      name: 'reply000000000000001',
      owner: MEMBER,
      type: 'Comment',
      reference_name: DISCUSSION,
      content: '<p>Saved reply</p>',
    })
    local.set(
      'reply000000000000001',
      record({
        key: 'reply000000000000001',
        identity: REPLY,
        payload: { content: '<p>Saved reply</p>' },
        saved: true,
        syncedAt: 2000,
      }),
    )
    const composer = open({ identity: REPLY })
    await opened(composer)

    network.isOnline.value = false
    assert.equal(await composer.clear(), false)
    assert.ok(toasts.some((t) => t.message === "You're offline. Reconnect to do this."))
    assert.ok(local.has('reply000000000000001'))

    network.isOnline.value = true
    assert.equal(await composer.clear(), true)
    assert.deepEqual([local.size, rows.size], [0, 0])
  })
})
