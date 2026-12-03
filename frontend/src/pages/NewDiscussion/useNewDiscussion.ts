import { ref, computed, onMounted, provide, inject, watch, type InjectionKey } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { call, dialog, dayjs, dayjsLocal, getConfig, toast } from 'frappe-ui'
import { useOwnedRouteWrites } from '@/composables/useOwnedRouteWrites'
import { useDraftSync } from '@/data/useDraftSync'
import { hasContent } from '@/data/draftStore'
import { drafts } from '@/data/drafts'
import { useGroupedSpaceOptions } from '@/data/groupedSpaces'
import { canPostInSpace, getSpace } from '@/data/spaces'
import { refuseOffline } from '@/data/offline/requests'
import { useSessionUser, useUser } from '@/data/users'
import { tags } from '@/data/tags'
import type { GPDiscussion } from '@/types/doctypes'
import { errorText, hasPendingUpload, isEditorContentEmpty } from '@/utils'
import { isPollDraftReady, pollDraftInContent } from '@/components/PollBlock/poll-draft'
import { captureError } from '@/utils/errorReporting'
import { createRequestKey } from '@/utils/requestKey'
import { confirmDelete } from '@/utils/confirmDelete'
import { usePostingLimit } from '@/data/postingLimits'

const PUBLISH_DRAFT = 'gameplan.gameplan.doctype.gp_draft.gp_draft.publish_draft'
const SCHEDULE_DRAFT = 'gameplan.gameplan.doctype.gp_draft.gp_draft.schedule_draft'
const UNSCHEDULE_DRAFT = 'gameplan.gameplan.doctype.gp_draft.gp_draft.unschedule_draft'
const SERVER_DATETIME = 'YYYY-MM-DD HH:mm:ss'

function toSiteTime(localDateTime: string) {
  const systemTimezone = getConfig('systemTimezone')
  if (!systemTimezone) return dayjs(localDateTime).format(SERVER_DATETIME)
  const localTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone
  return dayjs.tz(localDateTime, localTimezone).tz(systemTimezone).format(SERVER_DATETIME)
}
const LOADING_STATUS_DELAY_MS = 200
const PUBLISH_FAILED = 'Could not publish. Your draft is saved.'
const UNSYNCED_DRAFT =
  'Could not save your draft to the server. Check your connection and try again.'
const FLUSH_ATTEMPTS = 3

/** A failed publish, schedule or unschedule. `retry` repeats a publish; the others are
 *  retried from the menu they started in. */
export interface SubmitError {
  message: string
  retry?: () => void
}

export function useNewDiscussion() {
  const route = useRoute()
  const router = useRouter()
  const sessionUser = useSessionUser()

  // The canonical composer route carries the community; the legacy route does not.
  const communityId = computed(() => optionalParam(route.params.communityId))

  const {
    remaining: postingWait,
    message: postingMessage,
    refresh: refreshPostingLimit,
  } = usePostingLimit('discussion')
  const publicationError = ref('')
  const errorMessage = ref<string | null>(null)
  const submitError = ref<SubmitError | null>(null)
  const publishing = ref(false)
  const submissionKey = createRequestKey()
  const isPublishingSuccessfully = ref(false)
  const isDeletingDraft = ref(false)
  const hasInteracted = ref(false)

  // Bound to the URL so a reload — or a draft opened from the Drafts list — resumes the
  // same row. The composable assigns this (via onCreate) the moment it creates the draft,
  // which is what keeps two new-discussion tabs from sharing one row.
  const draftName = computed(() => (route.query.draft as string) || null)

  const draft = useDraftSync({
    saveErrors: 'inline',
    identity: { type: 'Discussion', mode: 'New' },
    draftName,
    canSave: hasContent,
    initialPayload: () => ({
      title: '',
      content: '',
      project: (route.query.spaceId as string) || null,
    }),
    onCreate: (name) => syncDraftToRoute(name),
  })

  const draftData = draft.data
  const draftLoadFailed = draft.loadFailed
  const retryDraftLoad = () => draft.reload()
  // The composer shows an alert from a failed autosave until a save succeeds.
  const saveFailed = computed(() => Boolean(draft.lastError.value))
  const retrySave = async () => {
    await draft.flush()
  }

  const scheduledAt = ref<string | null>(null)
  const scheduling = ref(false)
  let scheduleVersion = 0
  watch(
    () => (draft.saved.value ? draft.name.value : null),
    async (name) => {
      const version = ++scheduleVersion
      if (!name) {
        publicationError.value = ''
        scheduledAt.value = null
        return
      }
      scheduledAt.value = drafts.data?.find((row) => row.name === name)?.scheduled_at || null
      try {
        const row = await call<{ scheduled_at: string | null; publication_error: string } | null>(
          'frappe.client.get_value',
          {
            doctype: 'GP Draft',
            filters: { name },
            fieldname: ['scheduled_at', 'publication_error'],
          },
        )
        if (version === scheduleVersion) {
          scheduledAt.value = row?.scheduled_at || null
          publicationError.value = row?.publication_error || ''
        }
      } catch (error) {
        captureError(error, { action: 'read-draft-schedule', draft: name })
      }
    },
    { immediate: true },
  )
  const scheduledAtLabel = computed(() =>
    scheduledAt.value ? dayjsLocal(scheduledAt.value).format('ddd D MMM, h:mm A') : '',
  )

  // A shared `?draft=` link can open someone else's draft. It stays theirs: the composer
  // shows it read-only, with no Publish or Delete. Null while the owner is unknown, which
  // is equally read-only, so neither control flashes before the draft resolves.
  const author = computed(() => (draft.owner.value ? useUser(draft.owner.value) : null))
  const isDraftLoading = draft.isLoading
  const isComposerEditable = computed(
    () => author.value?.name === sessionUser.name && !isDraftLoading.value,
  )
  const showDraftLoadingStatus = ref(false)

  // Writable view of the draft's space, falling back to the route while the draft resolves.
  // The picker holds its place in the layout throughout that wait, so it has to show the
  // space the URL already names rather than flipping from "Select Space" to it on arrival.
  const selectedSpace = computed({
    get: () => draftData.value?.project ?? routeQueryString(route.query.spaceId),
    set: (value: string | null) => {
      if (draftData.value) draftData.value.project = value
    },
  })

  // A poll written into the post needs a question and two options, as in a reply.
  const pollDraft = computed(() => pollDraftInContent(draftData.value?.content))
  const pollReady = computed(() => !pollDraft.value || isPollDraftReady(pollDraft.value))
  const uploading = computed(() => hasPendingUpload(draftData.value?.content))
  const canPublish = computed(() =>
    Boolean(
      draftData.value?.project &&
      canPostInSpace(getSpace(draftData.value.project)) &&
      draftData.value.title?.trim() &&
      pollReady.value,
    ),
  )

  // Keep fast IndexedDB/server restores visually quiet, but expose a real status when a
  // request is slow enough that the temporarily disabled composer needs explanation.
  watch(
    isDraftLoading,
    (loading, _wasLoading, onCleanup) => {
      showDraftLoadingStatus.value = false
      if (!loading) return

      const timer = window.setTimeout(() => {
        showDraftLoadingStatus.value = isDraftLoading.value
      }, LOADING_STATUS_DELAY_MS)
      onCleanup(() => window.clearTimeout(timer))
    },
    { immediate: true },
  )

  // Use the same posting rules for the composer, Space pages, and the space dialog.
  const spaceOptions = useGroupedSpaceOptions({ filterFn: canPostInSpace })

  // Typing the composer URL is the one way into it without going through the dialog, so
  // this is where a user with nothing to pick lands. An empty picker says nothing; the
  // shared empty state says why.
  const hasSpaceToPostIn = computed(() => spaceOptions.value.length > 0)

  const immediateSave = () => draft.flush()

  // The composer stays mounted behind the settings overlay, where the URL is /settings/*
  // and every composer param reads as empty. A route sync issued then would navigate off
  // /settings and close the dialog, so the syncs below wait until the composer owns the
  // URL again. Waiting rather than skipping matters most for the draft name: it is written
  // to the URL exactly once, and a draft with no ?draft= link is stranded after a reload.
  const runWhenOwned = useOwnedRouteWrites(
    () => route.name === 'NewDiscussion' || route.name === 'LegacyNewDiscussion',
  )

  function syncDraftToRoute(name: string) {
    runWhenOwned(() => {
      // A deferred sync could land after the composer moved on to a different draft; never
      // point the URL at a draft this composer no longer holds.
      if (draft.name.value !== name) return
      if (communityId.value) {
        router.replace({
          name: 'NewDiscussion',
          params: { communityId: communityId.value },
          query: draftRouteQuery(name, draftData.value?.project),
        })
      } else {
        router.replace({
          name: 'LegacyNewDiscussion',
          query: draftRouteQuery(name, draftData.value?.project),
        })
      }
    })
  }

  // Keep the URL in step with the draft's space. Only ever called through runWhenOwned,
  // which is what makes it safe for these to rewrite the route unconditionally.
  function syncRouteToDraft() {
    if (!normalizeDraftRoute()) syncSelectedSpaceToRoute(draftData.value?.project)
  }

  // A draft whose space belongs to another community than the route's — opened on the
  // legacy route, or moved to a space elsewhere — is moved onto that community's route.
  // Drafts with no resolvable community stay where they are.
  function normalizeDraftRoute() {
    const project = draftData.value?.project
    if (!project) return false
    const targetCommunityId = getSpace(project)?.team
    if (!targetCommunityId || targetCommunityId === communityId.value) return false
    router.replace({
      name: 'NewDiscussion',
      params: { communityId: targetCommunityId },
      query: draftRouteQuery(draft.saved.value ? draft.name.value : draftName.value, project),
    })
    return true
  }

  function syncSelectedSpaceToRoute(spaceId: string | null | undefined) {
    if (routeQueryString(route.query.spaceId) === (spaceId || null)) return

    const query = { ...route.query }
    if (spaceId) {
      query.spaceId = spaceId
    } else {
      delete query.spaceId
    }
    router.replace({ query })
  }

  // Validation
  const validateDraft = (checkProject = true): boolean => {
    if (!hasInteracted.value) return true // Don't validate until user has interacted
    // Nothing has been typed yet if the draft is still resolving, so there is nothing to
    // complain about.
    if (!draftData.value) return true

    errorMessage.value = null
    if (!draftData.value.title) {
      errorMessage.value = 'Please enter title.'
      return false
    }
    if (checkProject && !draftData.value.project) {
      errorMessage.value = 'Please select a space.'
      return false
    }
    return true
  }

  // Event handlers
  const handleTitleInput = (e: Event) => {
    const target = e.target as HTMLTextAreaElement
    if (!draftData.value) return
    draftData.value.title = target.value
    // Height autosizing is handled by useTextareaAutosize in DiscussionBody.vue.
    hasInteracted.value = true
  }

  const handleTitleBlur = () => {
    hasInteracted.value = true
    immediateSave()
  }

  const handleSpaceChange = () => {
    hasInteracted.value = true
    immediateSave()
  }

  // publish_draft builds the discussion from the SERVER row, so a draft that is still dirty
  // after a flush would be published minus whatever failed to push — most often as an empty
  // body. A push only covers the snapshot it was built from, so an edit that lands while it
  // is in flight (a keystroke, an image upload finishing) leaves the draft dirty even though
  // nothing failed: flush again for those instead of telling the author to check a
  // connection that is fine. A push that actually threw stops us on the first attempt.
  async function flushUntilPushed(): Promise<boolean> {
    for (let attempt = 0; attempt < FLUSH_ATTEMPTS; attempt++) {
      await draft.flush({ allowEmptyBody: true })
      if (!draft.saved.value || !draft.dirty.value) return true
      if (draft.lastError.value) return false
    }
    return false
  }

  // Publish: flush the latest content, then turn the draft into a discussion. The draft
  // row is deleted server-side by publish, so we only forget the local copy afterwards.
  async function publish() {
    hasInteracted.value = true
    submitError.value = null
    // Offline the draft stays; publishing waits for the connection.
    if (refuseOffline()) return
    if (postingWait.value || !validateDraft(true) || uploading.value) return

    publishing.value = true
    try {
      if (!(await flushUntilPushed())) {
        captureError(draft.lastError.value ?? new Error('Draft still unsynced after flush'), {
          action: 'publish-discussion-unsynced-draft',
          draft: draft.name.value,
        })
        submitError.value = { message: UNSYNCED_DRAFT, retry: publish }
        publishing.value = false
        return
      }

      let discussionId: string | undefined
      let queued = false
      const draftRowName = draft.saved.value ? draft.name.value : null
      if (draftRowName) {
        isPublishingSuccessfully.value = true
        const result = await call<string | { doctype: string; name: string }>(PUBLISH_DRAFT, {
          name: draftRowName,
        })
        queued = typeof result === 'object' && result.doctype === 'GP Submission'
        discussionId = typeof result === 'object' ? result.name : result
      } else {
        // No server row (e.g. the flush failed) — publish directly so nothing is lost.
        isPublishingSuccessfully.value = true
        const doc = await call<{ doctype: string; name: string }>('gameplan.approvals.submit', {
          doctype: 'GP Discussion',
          request_key: submissionKey,
          title: draftData.value?.title,
          content: draftData.value?.content,
          project: String(draftData.value?.project || ''),
        })
        queued = doc?.doctype === 'GP Submission'
        discussionId = doc?.name
      }

      // Nothing to navigate to. Say so and keep the draft: leaving `publishing` on would
      // spin the button forever, and forgetting the draft would drop the only copy left.
      if (!discussionId) {
        captureError(new Error('Publishing returned no discussion'), {
          action: 'publish-discussion-no-id',
          draft: draft.name.value,
        })
        submitError.value = { message: PUBLISH_FAILED, retry: publish }
        publishing.value = false
        return
      }

      await draft.forget()
      // publish_draft deletes the row server-side, so the doctype APIs never saw it go —
      // drop it from the drafts list here.
      if (draftRowName) drafts.removeRow(draftRowName)

      if (queued) {
        toast.success('Submitted for moderator approval.')
        await router.replace({ name: 'MySubmissions' })
        return
      }
      const spaceId = draftData.value?.project
      const targetCommunityId = communityId.value || (spaceId ? getSpace(spaceId)?.team : null)
      await router.replace({
        name: 'Discussion',
        params: { communityId: targetCommunityId, spaceId, postId: discussionId },
      })
      tags.reload()
    } catch (error) {
      captureError(error, { action: 'publish-discussion', draft: draft.name.value })
      submitError.value = { message: errorText(error, PUBLISH_FAILED), retry: publish }
      publishing.value = false
    } finally {
      refreshPostingLimit()
      isPublishingSuccessfully.value = false
    }
  }

  async function scheduleDraft(localDateTime: string) {
    if (refuseOffline()) return false
    hasInteracted.value = true
    submitError.value = null
    if (!validateDraft(true)) return false
    scheduling.value = true
    try {
      if (!(await flushUntilPushed()) || !draft.saved.value) {
        submitError.value = { message: UNSYNCED_DRAFT }
        return false
      }
      const name = draft.name.value
      const serverTime = toSiteTime(localDateTime)
      await call(SCHEDULE_DRAFT, { name, scheduled_at: serverTime })
      scheduleVersion++
      publicationError.value = ''
      scheduledAt.value = serverTime
      toast.success(`Scheduled for ${scheduledAtLabel.value}`)
      drafts.reload()
      await router.replace({ name: 'Drafts' })
      return true
    } catch (error) {
      captureError(error, { action: 'schedule-discussion', draft: draft.name.value })
      submitError.value = { message: errorText(error, 'Could not schedule this post.') }
      return false
    } finally {
      scheduling.value = false
    }
  }

  async function unscheduleDraft() {
    if (refuseOffline()) return
    if (!draft.saved.value) return
    scheduling.value = true
    try {
      await call(UNSCHEDULE_DRAFT, { name: draft.name.value })
      scheduleVersion++
      scheduledAt.value = null
      toast.success('Schedule removed. Your draft is still in Drafts.')
      drafts.reload()
    } catch (error) {
      captureError(error, { action: 'unschedule-discussion', draft: draft.name.value })
      submitError.value = { message: errorText(error, 'Could not remove the schedule.') }
    } finally {
      scheduling.value = false
    }
  }

  async function deleteDraft() {
    if (!draftData.value || !hasContent(draftData.value)) {
      await clearAndLeave().catch(() => toast.error('Could not delete the draft'))
      return
    }

    confirmDelete({
      worksOffline: true,
      title: 'Delete this draft?',
      message: "The draft will be deleted. This can't be undone.",
      // A refusal shows in the dialog, and the draft is kept.
      onDelete: clearAndLeave,
    })
  }

  async function clearAndLeave() {
    isDeletingDraft.value = true
    let cleared = false
    try {
      // Offline, a draft on the server is kept, and the toast says why.
      cleared = await draft.clear()
    } finally {
      if (!cleared) isDeletingDraft.value = false
    }
    if (cleared) leaveDraft()
  }

  function leaveDraft() {
    router.replace({ name: 'Drafts' })
  }

  function initialize() {
    onMounted(() => {
      // Once when the draft opens, and again whenever its space changes: both move a
      // legacy-route draft onto the canonical scoped route once its space is known.
      watch(
        () => [draftData.value, draftData.value?.project],
        () => {
          if (!draftData.value) return
          runWhenOwned(syncRouteToDraft)
        },
        { immediate: true },
      )
    })

    // Frictionless leave: drafts auto-save, so navigating away just flushes any pending
    // change instead of prompting. Explicit Delete still removes the draft.
    onBeforeRouteLeave(async () => {
      if (isDeletingDraft.value || isPublishingSuccessfully.value) return true
      if (draft.dirty.value) {
        try {
          await draft.flush()
        } catch (error) {
          captureError(error, { action: 'draft-flush-on-leave', draft: draft.name.value })
        }
      }
      return true
    })
  }

  return {
    // Data
    postingWait,
    postingMessage,
    publicationError,
    draftData,
    selectedSpace,
    canPublish,
    pollReady,
    isPersisted: draft.saved,
    uploading,
    submitError,
    errorMessage,
    sessionUser,
    author,
    spaceOptions,
    hasSpaceToPostIn,

    // State
    isDraftLoading,
    draftLoadFailed,
    saveFailed,
    retrySave,
    isComposerEditable,
    showDraftLoadingStatus,
    publishing,
    isPublishingSuccessfully,
    isDeletingDraft,
    scheduledAt,
    scheduledAtLabel,
    scheduling,

    // Actions
    publish,
    scheduleDraft,
    unscheduleDraft,
    deleteDraft,
    retryDraftLoad,
    handleTitleInput,
    handleTitleBlur,
    handleSpaceChange,

    // Lifecycle
    initialize,
  }
}

function optionalParam(value: string | string[] | undefined): string | undefined {
  const resolved = Array.isArray(value) ? value[0] : value
  return resolved || undefined
}

function routeQueryString(value: unknown): string | null {
  const resolved = Array.isArray(value) ? value[0] : value
  return typeof resolved === 'string' && resolved.length > 0 ? resolved : null
}

function draftRouteQuery(draftName: string | null | undefined, spaceId: string | null | undefined) {
  return {
    draft: draftName || undefined,
    spaceId: spaceId || undefined,
  }
}

export type NewDiscussionContext = ReturnType<typeof useNewDiscussion>
export const NewDiscussionKey: InjectionKey<NewDiscussionContext> = Symbol('NewDiscussion')

export function provideNewDiscussion() {
  const context = useNewDiscussion()
  provide(NewDiscussionKey, context)
  return context
}

export function useNewDiscussionContext() {
  const context = inject(NewDiscussionKey)
  if (!context) {
    throw new Error('useNewDiscussionContext must be used within a NewDiscussion component')
  }
  return context
}
