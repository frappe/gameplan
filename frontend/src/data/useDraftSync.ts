import { isAnonymousVisitor } from '@/utils/publicAccess'
/**
 * useDraftSync — keep an in-progress draft synced across reloads, tabs, and devices.
 *
 * Backed by {@link module:data/draftStore} (IndexedDB, instant + durable) in front of a
 * `GP Draft` row on the server (authoritative + cross-device). Every edit is written to
 * IndexedDB immediately and pushed to the server on a debounce. The server row is created
 * lazily on the first saveable change, so we never persist empty drafts.
 *
 * Two kinds of drafts, with opposite identity rules (see {@link DraftIdentity}):
 *  - Singleton (comment-in-progress, in-flight edit): one row per (user, type, mode, target).
 *    Two tabs editing the same thing share it — that is correct, not a collision.
 *  - Standalone (new discussion): each composition is its own row. Two tabs must NOT collide,
 *    so the local key is per-instance until the server assigns a unique name.
 */
import {
  ref,
  computed,
  watch,
  toRaw,
  toValue,
  nextTick,
  onScopeDispose,
  type MaybeRefOrGetter,
} from 'vue'
import { call, debounce, toast, dayjsLocal, useDoctype } from 'frappe-ui'
import { session } from './session'
import { createDraft, drafts } from './drafts'
import { isEditorContentEmpty } from '@/utils'
import { captureError } from '@/utils/errorReporting'
import {
  getDraftRecord,
  putDraftRecord,
  deleteDraftRecord,
  listDraftRecords,
  singletonKey,
  broadcastDraftChange,
  onDraftChange,
  type DraftIdentity,
  type DraftPayload,
  type DraftRecord,
} from './draftStore'

export type { DraftIdentity, DraftPayload } from './draftStore'

const FIND_DRAFT = 'gameplan.gameplan.doctype.gp_draft.gp_draft.find_my_draft'
const COMMIT_DRAFT = 'gameplan.gameplan.doctype.gp_draft.gp_draft.commit_draft'

/**
 * How long a composer waits for its stored copies before it opens blank.
 *
 * A lookup that REJECTS is caught and falls back. A lookup that never settles is not:
 * `fetch` has no timeout of its own, and an IndexedDB request blocked by another tab's
 * version change fires neither handler. `data` would stay null forever, and a composer
 * gated on it would sit inert with no way to write or post a comment at all.
 */
const RESOLVE_TIMEOUT_MS = 8000

/** Resolves to null after `ms`. Raced against a lookup to bound how long it can hang. */
function timeout(ms: number): Promise<null> {
  return new Promise((resolve) => setTimeout(() => resolve(null), ms))
}

export interface UseDraftSyncOptions {
  /** What this draft is for. May be reactive. */
  identity: MaybeRefOrGetter<DraftIdentity>
  /** For standalone drafts, the server name bound to the URL (e.g. `?draft=`). Read on load
   *  to resume an existing draft; the composable sets it when it creates the row. */
  draftName?: MaybeRefOrGetter<string | null>
  /** When false, the composable is dormant: no load, no persistence. Flipping it true (e.g.
   *  when an inline editor opens) triggers the initial load + restore. Defaults to true. */
  enabled?: MaybeRefOrGetter<boolean>
  /** Debounce for the server push. IndexedDB writes are always immediate. Defaults to 500ms. */
  debounceMs?: number
  /** Gate persistence on meaningful content. Defaults to "title or body is non-empty". */
  canSave?: (payload: DraftPayload) => boolean
  /** Seed `data` when no stored draft is found (e.g. the live document for an edit). */
  initialPayload?: () => DraftPayload
  /** Called once when the server row is created — lets standalone callers sync the URL. */
  onCreate?: (serverName: string) => void
  /** How a failed server push is reported. 'toast' (the default) shows one toast per failure
   *  streak; 'inline' leaves it to the caller, which reads `lastError`. */
  saveErrors?: 'toast' | 'inline'
}

function hasContent(payload: DraftPayload): boolean {
  return !isEditorContentEmpty(payload.content) || (payload.title ?? '').trim().length > 0
}

/** The `GP Draft` fields this module reads off a fetched row. */
interface ServerDraftDoc {
  modified?: string
  name: string
  owner?: string
  content?: string
  title?: string
  project?: string | null
}

/** Where a draft starts from once its stored copies have been looked up and compared. */
export interface ResolvedDraft {
  payload: DraftPayload
  /** The `GP Draft` row these edits belong to, or null when no row exists yet. */
  serverName: string | null
  /** Who the draft belongs to, or null while unknown. Unknown, or anyone but the session
   *  user, makes it read-only. */
  owner: string | null
  /** The IndexedDB key the winning record came from, so a re-key can delete its predecessor. */
  localKey: string | null
  updatedAt: number
  syncedAt: number | null
  /** A stored draft with content was found, rather than a blank start. */
  restored: boolean
  /** The winning copy is not in IndexedDB yet and has to be written there. */
  needsLocalWrite: boolean
}

/**
 * Decide where a composer starts: the local copy, the server row, or a blank seed.
 *
 * Pure, so the precedence rules are readable and checkable on their own. The rules:
 *
 *  - A local record that belongs to someone else does not exist. The IndexedDB store is
 *    origin-wide, so on a shared browser profile a record under this deterministic key may
 *    have been written by a previously logged-in user. Restoring it would surface their
 *    draft and sync our edits onto their server row. Records written before the `user`
 *    field existed are indistinguishable from another account's, so they go too. One that
 *    reached the server still comes back through `server`.
 *  - Un-pushed local edits beat the server copy: they are newer by definition.
 *  - A draft is readable by anyone holding its name (a shared `?draft=` URL), but only its
 *    owner can write it. A foreign server draft wins over everything else and opens
 *    read-only: the reader never gets a buffer of their own to save.
 *  - A named draft that neither copy vouches for has an unknown owner, so it stays
 *    read-only. Assuming the reader owns it would let them type into someone else's row.
 */
export function reconcileDraft(input: {
  local: DraftRecord | null
  server: ServerDraftDoc | null
  seed: DraftPayload
  /** Null while the session is still resolving; every stored copy is then foreign. */
  sessionUser: string | null
  serverName: string | null
}): ResolvedDraft {
  const { server, seed, sessionUser } = input
  const local = input.local?.user === sessionUser ? input.local : null
  const base = {
    owner: sessionUser,
    localKey: null,
    restored: false,
    needsLocalWrite: false,
  }

  if (server?.owner && server.owner !== sessionUser) {
    const payload = payloadFromDoc(server, seed)
    return {
      ...base,
      payload,
      serverName: server.name,
      owner: server.owner,
      updatedAt: 0,
      syncedAt: null,
      restored: hasContent(payload),
    }
  }

  if (local && local.updatedAt > (local.syncedAt ?? 0)) {
    return {
      ...base,
      payload: local.payload,
      serverName: local.serverName ?? server?.name ?? input.serverName,
      localKey: local.key,
      updatedAt: local.updatedAt,
      syncedAt: local.syncedAt,
      restored: hasContent(local.payload),
    }
  }

  if (server) {
    const payload = payloadFromDoc(server, seed)
    const now = Date.now()
    return {
      ...base,
      payload,
      serverName: server.name,
      updatedAt: now,
      syncedAt: now,
      restored: hasContent(payload),
      needsLocalWrite: true,
    }
  }

  if (local) {
    return {
      ...base,
      payload: local.payload,
      serverName: local.serverName ?? null,
      localKey: local.key,
      updatedAt: local.updatedAt,
      syncedAt: local.syncedAt,
      restored: hasContent(local.payload),
    }
  }

  return {
    ...base,
    payload: seed,
    serverName: input.serverName,
    owner: input.serverName ? null : sessionUser,
    updatedAt: 0,
    syncedAt: null,
  }
}

/** Read a server row into a payload shaped like the composer's own: a composer with no
 *  title field must not grow one, or it would push an empty title over a real one. */
function payloadFromDoc(doc: ServerDraftDoc, seed: DraftPayload): DraftPayload {
  const payload: DraftPayload = { content: doc.content ?? '' }
  if ('title' in seed) payload.title = doc.title ?? ''
  if ('project' in seed) payload.project = doc.project ?? null
  return payload
}

let instanceCounter = 0

export function useDraftSync(options: UseDraftSyncOptions) {
  const { identity, debounceMs = 500, canSave = hasContent, initialPayload, onCreate } = options

  // Per instance, not module-level: these hold the in-flight request, and two composers
  // writing different drafts at once would share one URL and one response.
  const draftDoc = useDoctype('GP Draft')

  /**
   * The composer's buffer, or null until the draft has been resolved.
   *
   * Null rather than a seeded payload on purpose. There is nothing to type into before the
   * stored copies have been looked up, so an edit made in that window cannot exist and
   * cannot be overwritten when the lookup lands. Callers get the same guarantee from the
   * type: an editor bound to `data.content` does not compile until they have handled the
   * null, which is the check every composer has to make anyway.
   */
  const data = ref<DraftPayload | null>(null)
  const saving = ref(false)
  const restored = ref(false)
  // The error from the most recent failed push, cleared by the next success. Callers show
  // it while it is set, and publish() reports it when the draft is still unsynced.
  const lastError = ref<unknown>(null)
  const serverName = ref<string | null>(toValue(options.draftName ?? null))

  // Last local edit vs last successful push, on THIS device. Drives reconciliation
  // without comparing clocks across machines.
  const updatedAt = ref(0)
  const syncedAt = ref<number | null>(null)
  const dirty = computed(() => updatedAt.value > (syncedAt.value ?? 0))

  // Standalone drafts get a per-instance local key so two tabs never share IndexedDB
  // state before a unique server name exists.
  const instanceId = `local-${Date.now()}-${++instanceCounter}`

  // The user who owns this draft, captured when the composer opens. Stamped on every local
  // write so a same-browser account switch can't relabel this composer's draft as the new
  // user (the global session.user can change while this instance is still alive).
  const draftOwner = session.user
  // Who the open draft belongs to, or null while unknown. A new composition is ours from
  // the start; a draft opened by name is not known to be ours until the lookup says so.
  // Until then, and for anyone else's shared draft, it is read-only: nothing may save it.
  const owner = ref<string | null>(serverName.value ? null : draftOwner)
  const readOnly = computed(() => owner.value === null || owner.value !== draftOwner)
  // A named draft resolves to no owner only when neither its server row nor a local copy
  // could be read, so this is the failed load.
  const loadFailed = computed(() => data.value !== null && owner.value === null)
  const isSingleton = computed(() => {
    const id = toValue(identity)
    return id.mode === 'Edit' || Boolean(id.referenceName)
  })
  const key = computed(() => {
    const id = toValue(identity)
    if (isSingleton.value) return singletonKey(id)
    return serverName.value
      ? `Discussion::New::${serverName.value}`
      : `Discussion::New::${instanceId}`
  })

  const isEnabled = () => !isAnonymousVisitor() && toValue(options.enabled ?? true)
  const isLoading = computed(() => isEnabled() && data.value === null)

  const seed = (): DraftPayload => (initialPayload ? initialPayload() : { content: '' })

  // Whether the copy last stored or loaded here has a body. Once it does, auto-save never
  // replaces it with an empty one: a single stray undo or select-all + delete would
  // otherwise overwrite a long draft with nothing. Publishing still sends what is on screen.
  let hasStoredBody = false
  function rememberStoredBody(payload: DraftPayload) {
    hasStoredBody = !isEditorContentEmpty(payload.content)
  }

  function isSaveable(payload: DraftPayload, { allowEmptyBody = false } = {}) {
    if (!canSave(payload)) return false
    return allowEmptyBody || !hasStoredBody || !isEditorContentEmpty(payload.content)
  }

  // Suppress the change-watcher while we write a payload the user did not type: a sibling
  // tab's copy, or the blank buffer left behind by a finished draft.
  const applying = ref(false)
  function applyPayload(payload: DraftPayload) {
    applying.value = true
    data.value = payload
    rememberStoredBody(payload)
    nextTick(() => {
      applying.value = false
    })
  }

  function identityFields() {
    const id = toValue(identity)
    const fields: Record<string, unknown> = { type: id.type, mode: id.mode }
    if (id.referenceName) {
      fields.reference_doctype = id.referenceDoctype
      fields.reference_name = id.referenceName
    }
    return fields
  }

  function payloadFields(payload: DraftPayload) {
    const fields: Record<string, unknown> = { content: payload.content ?? '' }
    if (payload.title !== undefined) fields.title = payload.title ?? ''
    if (payload.project !== undefined) fields.project = payload.project || null
    return fields
  }

  let previousKey: string | null = null
  async function persistLocal() {
    if (!data.value) return
    const record: DraftRecord = {
      key: key.value,
      identity: toValue(identity),
      payload: { ...data.value },
      serverName: serverName.value,
      updatedAt: updatedAt.value,
      syncedAt: syncedAt.value,
      user: draftOwner,
    }
    await putDraftRecord(record)
    rememberStoredBody(record.payload)
    if (previousKey && previousKey !== record.key) {
      await deleteDraftRecord(previousKey)
    }
    previousKey = record.key
    broadcastDraftChange(record.key)
  }

  let activePush: Promise<void> | null = null

  async function persistToServer(options: { allowEmptyBody?: boolean } = {}) {
    const payload = data.value
    if (!payload || readOnly.value || !isEnabled() || !dirty.value) return
    if (!isSaveable(payload, options)) return
    // Snapshot what we are about to send, and the edit clock it belongs to, BEFORE the
    // request goes out. Marking the draft synced as of the response time would mark every
    // keystroke typed while the request was in flight as already pushed — those edits go
    // permanently un-synced, and publishing (which builds the discussion from the server
    // row, not the local buffer) then produces a post with an empty body.
    const pushedAt = updatedAt.value
    const fields = payloadFields(payload)
    saving.value = true
    try {
      if (serverName.value) {
        // setValue writes through the doctype, so the drafts list picks up the new
        // title/content on its own — no refetch.
        const updated = await draftDoc.setValue.submit({ name: serverName.value, ...fields })
        if (!updated) throw new Error('Could not save the draft')
      } else {
        const doc = await createDraft({ ...identityFields(), ...fields })
        serverName.value = doc.name
        onCreate?.(doc.name)
      }
      syncedAt.value = Math.max(syncedAt.value ?? 0, pushedAt)
      // The buffer may have changed while the request was out; do not store an emptied body.
      if (data.value && isSaveable(data.value, options)) await persistLocal()
      lastError.value = null
    } catch (error) {
      // Keep the local copy; the next edit (or unmount flush) retries. Standalone
      // new-discussion drafts that never land here are adopted later by
      // recoverOrphanedDrafts(), so a missed push no longer strands a draft locally.
      captureError(error, { action: 'draft-push', draft: serverName.value })
      // Toast once per failure streak, so a silently failing save can't quietly lose
      // server-side persistence. Reset on the next success above.
      if (options.saveErrors !== 'inline' && !lastError.value) {
        toast.error("Couldn't save your draft. Your changes are kept here and saving will retry.")
      }
      lastError.value = error
    } finally {
      saving.value = false
    }
  }

  // Chain behind an in-flight push rather than joining it: that request was built from an
  // older snapshot, so returning its promise would report edits made since as pushed. The
  // chained run is free when nothing changed — persistToServer() bails on `!dirty`.
  function pushToServer(options: { allowEmptyBody?: boolean } = {}): Promise<void> {
    if (isAnonymousVisitor()) return Promise.resolve()
    const next = (activePush ?? Promise.resolve()).then(() => persistToServer(options))
    const push = next.finally(() => {
      if (activePush === push) activePush = null
    })
    activePush = push
    return push
  }

  const debouncedPush = debounce(() => pushToServer(), debounceMs)

  /**
   * Latches on the first edit the person makes, and never clears.
   *
   * Comparing the buffer against the content it started with cannot stand in for this:
   * typing and then deleting it again leaves a buffer identical to the blank one, which
   * is indistinguishable from never having typed at all. Only the late-adopt path below
   * reads it, and only to decline.
   */
  const touched = ref(false)

  watch(
    () => [data.value?.title, data.value?.content, data.value?.project],
    () => {
      // A read-only draft still changes under the editor, which normalizes some content
      // (images, code blocks) on first render. That is not an edit to save.
      if (!data.value || applying.value || readOnly.value || !isEnabled()) return
      touched.value = true
      updatedAt.value = Date.now()
      if (!isSaveable(data.value)) return
      void persistLocal()
      debouncedPush()
    },
  )

  async function fetchServerDraft(): Promise<ServerDraftDoc | null> {
    if (isAnonymousVisitor()) return null
    try {
      if (serverName.value) {
        // Without the row its owner is unknown, so the draft opens read-only and
        // `loadFailed` turns true. The composer shows that inline, with Retry.
        return await call('frappe.client.get', { doctype: 'GP Draft', name: serverName.value })
      }
      if (isSingleton.value) {
        const id = toValue(identity)
        return await call<ServerDraftDoc | null>(FIND_DRAFT, {
          type: id.type,
          mode: id.mode,
          reference_doctype: id.referenceDoctype,
          reference_name: id.referenceName,
        })
      }
    } catch (error) {
      // The composer stays usable on a failed lookup, so this is invisible without a report.
      captureError(error, { action: 'draft-load', draft: serverName.value })
    }
    return null
  }

  /** Read both stored copies and reconcile them into a starting point. Never rejects. */
  async function lookupDraft(): Promise<ResolvedDraft> {
    try {
      const [local, server] = await Promise.all([getDraftRecord(key.value), fetchServerDraft()])
      return reconcileDraft({
        local: local ?? null,
        server,
        seed: seed(),
        sessionUser: session.user,
        serverName: serverName.value,
      })
    } catch (error) {
      // A composer that cannot reach its draft still has to open, empty and editable.
      captureError(error, { action: 'draft-load', draft: serverName.value })
      return blankStart()
    }
  }

  /** Where a composer starts when nothing was found, or nothing could be looked up. */
  function blankStart(): ResolvedDraft {
    return reconcileDraft({
      local: null,
      server: null,
      seed: seed(),
      sessionUser: session.user,
      serverName: serverName.value,
    })
  }

  /** Install a resolved draft as the composer's buffer. `quietly` suppresses the change
   *  watcher, for a buffer the user did not type. */
  async function adopt(resolved: ResolvedDraft, { quietly = false } = {}) {
    serverName.value = resolved.serverName
    owner.value = resolved.owner
    updatedAt.value = resolved.updatedAt
    syncedAt.value = resolved.syncedAt
    restored.value = resolved.restored
    previousKey = resolved.localKey
    rememberStoredBody(resolved.payload)
    if (quietly) applyPayload(resolved.payload)
    else data.value = resolved.payload
    if (resolved.needsLocalWrite) await persistLocal()
  }

  /**
   * Look up the stored copies, reconcile them, and hand the composer its buffer.
   *
   * The buffer is created FROM the result rather than written INTO beforehand, so there is
   * no window in which the lookup and the person typing both own `data`. Runs once; the
   * in-flight promise is shared so a second caller waits rather than starting a second
   * lookup — and it is bounded, so a lookup that hangs cannot strand the composer.
   */
  let opening: Promise<void> | null = null
  function open(): Promise<void> {
    if (data.value) return Promise.resolve()
    if (opening) return opening
    opening = (async () => {
      const pending = lookupDraft()
      const resolved = await Promise.race([pending, timeout(RESOLVE_TIMEOUT_MS)])
      if (resolved) {
        await adopt(resolved)
        return
      }
      // Past the deadline with the lookup still outstanding. Open blank and editable rather
      // than leave the composer inert, and take the result later if it lands on a buffer
      // nobody has touched. The blank goes in quietly so opening the composer does not
      // itself count as an edit; from here `touched` belongs to the person typing.
      captureError(new Error('Draft lookup timed out'), {
        action: 'draft-load',
        draft: serverName.value,
      })
      const blank = blankStart()
      await adopt(blank, { quietly: true })
      void pending.then((late) => {
        // Identity as well as `touched`, because a buffer swapped out wholesale — by a
        // sibling tab, or by a finished draft — is not this one to overwrite either.
        // `toRaw`, because the ref hands back a reactive proxy, never the object it was given.
        if (touched.value || toRaw(data.value) !== blank.payload) return
        return adopt(late, { quietly: true })
      })
    })()
    return opening
  }

  /** Look the draft up again after a failed load. */
  function reload(): Promise<void> {
    if (!loadFailed.value) return Promise.resolve()
    opening = null
    data.value = null
    return open()
  }

  watch(
    () => isEnabled(),
    (enabled) => {
      if (enabled) void open()
    },
    { immediate: true },
  )

  // Keep sibling tabs of the same draft coherent — but never clobber un-pushed edits
  // typed in this tab.
  const unsubscribe = onDraftChange(async (changedKey) => {
    if (changedKey !== key.value || dirty.value || !data.value) return
    const record = await getDraftRecord(key.value)
    // Same owner guard as reconcileDraft: on a shared browser another account's tab can write
    // deterministic key, and we must not pull their content into this editor.
    if (record && record.user === session.user) {
      applyPayload(record.payload)
      serverName.value = record.serverName ?? serverName.value
      updatedAt.value = record.updatedAt
      syncedAt.value = record.syncedAt
    }
  })

  function reset() {
    debouncedPush.cancel?.()
    serverName.value = null
    owner.value = draftOwner
    updatedAt.value = 0
    syncedAt.value = null
    restored.value = false
    previousKey = null
    applyPayload(seed())
  }

  /** Drop the local copy and reset, leaving the server untouched. Use after a finalize
   *  that already removed the server row (e.g. publish). */
  async function forget() {
    const localKey = key.value
    reset()
    await deleteDraftRecord(localKey)
    broadcastDraftChange(localKey)
  }

  /** Force any pending change to the server now (creating the row if needed). Chains behind
   *  an in-flight push, so on return the server row reflects the local buffer — unless
   *  `dirty` is still true, which means the push failed or would have emptied a stored body.
   *  Pass `allowEmptyBody` when the person has confirmed what is on screen, e.g. publish. */
  async function flush(options: { allowEmptyBody?: boolean } = {}) {
    await open()
    debouncedPush.cancel?.()
    await pushToServer(options)
    return serverName.value
  }

  /** Discard the draft entirely: delete the server row (if any) and the local copy. */
  async function clear() {
    debouncedPush.cancel?.()
    if (activePush) await activePush
    const name = serverName.value
    await forget()
    if (name) {
      try {
        // Deleting through the doctype drops the row from every GP Draft list, so the
        // drafts page and the rail count follow without a refetch.
        const deleted = await draftDoc.delete.submit({ name })
        if (!deleted) throw new Error('Could not delete the draft')
      } catch (error) {
        console.error('Failed to delete draft', error)
      }
    }
  }

  /** Finalize an edit/comment draft after its content has been saved onto the target:
   *  migrate attachments server-side, delete the row, drop the local copy. */
  async function commit() {
    debouncedPush.cancel?.()
    if (activePush) await activePush
    const name = serverName.value
    const id = toValue(identity)
    const localKey = key.value
    reset()
    await deleteDraftRecord(localKey)
    broadcastDraftChange(localKey)
    if (name && id.referenceDoctype && id.referenceName) {
      try {
        await call(COMMIT_DRAFT, {
          name,
          reference_doctype: id.referenceDoctype,
          reference_name: id.referenceName,
        })
        // commit_draft deletes the row server-side, so drop it from the list here — the
        // doctype APIs never saw the write.
        drafts.removeRow(name)
      } catch (error) {
        console.error('Failed to commit draft', error)
      }
    } else if (name) {
      // No target to migrate into (shouldn't happen for singletons) — just delete.
      try {
        const deleted = await draftDoc.delete.submit({ name })
        if (!deleted) throw new Error('Could not delete the draft')
      } catch (error) {
        console.error('Failed to delete draft', error)
      }
    }
  }

  onScopeDispose(() => {
    unsubscribe()
    // Best-effort: push un-synced edits as we leave so nothing is lost on navigation.
    if (dirty.value && data.value && isSaveable(data.value)) void pushToServer()
  })

  return {
    /** The composer's buffer, or null until the draft has been resolved. */
    data,
    isLoading,
    /** The draft could not be read, so it is open read-only. `reload` tries again. */
    loadFailed,
    reload,
    /** There are local edits not yet pushed to the server. */
    dirty,
    /** Why the last push failed, or null if the last one succeeded. */
    lastError,
    /** A pre-existing draft was found and restored on load. */
    restored,
    serverName,
    /** Who the draft belongs to, or null while unknown. Unless it is the session user, the
     *  draft is read-only and never saved. */
    owner,
    flush,
    clear,
    commit,
    forget,
  }
}

export type DraftSync = ReturnType<typeof useDraftSync>

/**
 * Adopt new drafts that are stranded in IndexedDB with no server row. A draft only reaches
 * the (server-backed) Drafts list once its `GP Draft` row is created on the first
 * successful push. If that push never lands — offline, a server hiccup, or the composer
 * closing inside the debounce window — the draft lives on only locally and never appears in
 * the list. This covers both orphan shapes:
 *  - Standalone new discussions: keyed per-instance, so a later session never reconstructs
 *    the key to retry the push.
 *  - Comment replies: keyed deterministically (singleton), so a revisit would retry — but
 *    only if the user reopens that exact discussion. Until then the draft is invisible.
 *
 * This sweep is the safety net: it finds those orphans (mode New, no serverName, has
 * content), creates their rows, and lines the local record up with the new server name.
 * Returns how many drafts were recovered.
 */
export async function recoverOrphanedDrafts(): Promise<number> {
  // Hold a same-origin lock for the whole sweep so two tabs can't recover the same IndexedDB
  // orphan at once. The dedup for comment replies is a find-then-insert (find_my_draft, then
  // client.insert) with no DB-level uniqueness, and standalone discussion orphans skip the find
  // entirely — so concurrent tabs could each insert and produce duplicate GP Draft rows. The lock
  // serializes tabs; within one tab the orphans still recover concurrently. Browsers without the
  // Web Locks API just run the sweep directly (the original, single-tab-racy behavior).
  return runExclusive('gp-draft-recovery', sweepOrphanedDrafts)
}

async function sweepOrphanedDrafts(): Promise<number> {
  const records = await listDraftRecords()
  // Each orphan has an independent key, so recover them concurrently. Serializing would let
  // one record's server calls (parent lookup, insert) delay every record after it — enough,
  // with a few stale orphans queued ahead, to miss a freshly created draft's first render.
  const results = await Promise.all(records.map((record) => recoverOrphanedDraft(record)))
  return results.filter(Boolean).length
}

/** Run `fn` while holding a same-origin exclusive lock, so only one tab runs it at a time.
 *  Falls back to running directly where the Web Locks API is unavailable. */
async function runExclusive<T>(name: string, fn: () => Promise<T>): Promise<T> {
  if (typeof navigator !== 'undefined' && navigator.locks) {
    return navigator.locks.request(name, fn) as Promise<T>
  }
  return fn()
}

/** Adopt a single stranded local draft into a server row. Returns whether it was recovered. */
async function recoverOrphanedDraft(record: DraftRecord): Promise<boolean> {
  const id = record.identity
  // The IndexedDB store is origin-wide, so on a shared browser profile it can hold drafts
  // authored by a previously logged-in user. Never adopt those as the current user — inserting
  // them would surface another account's private content under this one. Records written before
  // the `user` field exists are treated as not-mine and skipped.
  if (record.user !== session.user) return false

  // Only brand-new drafts can be orphaned: an Edit draft already has a server doc, and a
  // record carrying a serverName already created its row.
  if (id.mode !== 'New' || record.serverName || !hasContent(record.payload)) return false

  const isStandaloneDiscussion = id.type === 'Discussion' && !id.referenceName
  const isCommentReply = id.type === 'Comment' && Boolean(id.referenceName)
  if (!isStandaloneDiscussion && !isCommentReply) return false

  // A reply whose parent discussion was deleted or moved out of reach can't be routed to:
  // get_my_drafts drops it because the parent won't resolve. Recovering it anyway would create
  // an orphan row and mark the local draft "recovered" so it never retries or shows. Skip it
  // unless the parent still resolves under the current user's permissions.
  if (isCommentReply && !(await parentDocResolves(id.referenceDoctype, id.referenceName))) {
    return false
  }

  // Symmetric guard for standalone discussions: if the draft is pinned to a space the user can no
  // longer access, recovering it inserts a row that get_my_drafts then hides (its permission-checked
  // project query won't return that space) — the draft would be marked "recovered" yet never appear.
  if (
    isStandaloneDiscussion &&
    record.payload.project &&
    !(await parentDocResolves('GP Project', record.payload.project))
  ) {
    return false
  }

  try {
    // The payload we persist back: usually the local buffer, but server content if a newer server
    // row wins below. Kept in a local so we never mutate the input record.
    let payload = record.payload
    // Comment drafts have a deterministic server identity (type + mode + reference), so a prior
    // recovery may have inserted the row before crashing ahead of the local update. Adopt that
    // existing row instead of inserting a duplicate. Standalone discussions have no such key, so
    // a tiny insert-then-crash window remains (unchanged, pre-existing).
    let doc: ServerDraftDoc | null = isCommentReply
      ? await call<ServerDraftDoc | null>(FIND_DRAFT, {
          type: id.type,
          mode: id.mode,
          reference_doctype: id.referenceDoctype,
          reference_name: id.referenceName,
        })
      : null

    if (!doc) {
      const fields: Record<string, unknown> = { content: payload.content ?? '' }
      if (payload.title !== undefined) fields.title = payload.title ?? ''
      if (payload.project !== undefined) fields.project = payload.project || null
      if (isCommentReply) {
        fields.reference_doctype = id.referenceDoctype
        fields.reference_name = id.referenceName
      }

      doc = await createDraft({ type: id.type, mode: id.mode, ...fields })
    } else {
      // A server row already exists for this singleton (created on another tab/device). Only push
      // our local orphan over it when the content differs AND our last local edit is newer than the
      // server's `modified` — otherwise recovery would clobber a fresher server copy with a stale
      // local buffer. dayjsLocal normalizes the server's system-tz timestamp to a comparable epoch.
      // When the server wins, adopt its content locally so the re-keyed record shows the current copy.
      const localContent = payload.content ?? ''
      const serverContent = doc.content ?? ''
      if (localContent !== serverContent) {
        const localIsNewer = record.updatedAt > dayjsLocal(doc.modified).valueOf()
        if (localIsNewer) {
          await useDoctype('GP Draft').setValue.submit({ name: doc.name, content: localContent })
        } else {
          payload = { ...payload, content: serverContent }
        }
      }
    }

    // Standalone discussion drafts re-key from their per-instance id to the server name;
    // comment replies keep their deterministic singleton key and only gain a serverName.
    const newKey = isCommentReply ? singletonKey(id) : `Discussion::New::${doc.name}`
    await putDraftRecord({
      ...record,
      payload,
      key: newKey,
      serverName: doc.name,
      syncedAt: Date.now(),
    })
    if (newKey !== record.key) await deleteDraftRecord(record.key)
    broadcastDraftChange(newKey)
    return true
  } catch (error) {
    captureError(error, { action: 'draft-recovery', draft: record.serverName })
    return false
  }
}

/** Whether a referenced document still exists and is readable by the current user.
 *  get_value is permission-checked, so a deleted doc or one in a now-inaccessible space
 *  comes back empty — exactly the cases where recovering a reply draft would strand it. */
async function parentDocResolves(
  doctype: string | null | undefined,
  name: string | null | undefined,
): Promise<boolean> {
  if (!doctype || !name) return false
  try {
    const res = await call<{ name?: string } | null>('frappe.client.get_value', {
      doctype,
      filters: { name },
      fieldname: 'name',
    })
    return Boolean(res?.name)
  } catch {
    return false
  }
}
