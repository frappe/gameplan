import { computed, MaybeRefOrGetter, ref, toValue, watch } from 'vue'
import { call, dialog, toast, useCall, useDoctype, useList } from 'frappe-ui'
import { GPProject, GPMember } from '@/types/doctypes'
import { communities } from './communities'
import { reloadDiscussionLists } from './discussions'
import { getProjectUnreadCount, markSpacesAsRead } from './unreadCount'
import { useSessionUser } from './users'
import { canManageSpace, canMoveContentToSpace, isGuest } from '@/utils/permissions'
import { readOnlyMode } from './readOnlyMode'
import { isMemberAccess } from '@/utils/visibility'
import { isAnonymousVisitor, publicListUrl } from '@/utils/publicAccess'
import { errorText } from '@/utils'

interface Member extends Pick<GPMember, 'user'> {}

export interface Space extends Pick<
  GPProject,
  | 'name'
  | 'title'
  | 'icon'
  | 'team'
  | 'archived_at'
  | 'visibility'
  | 'modified'
  | 'tasks_count'
  | 'discussions_count'
> {
  team_title: string
  members: Member[]
}

export let spaces = useList<Space>({
  doctype: 'GP Project',
  url: publicListUrl('GP Project'),
  fields: [
    'name',
    'title',
    'icon',
    'team',
    'archived_at',
    'visibility',
    'modified',
    'discussions_count',
    // Anonymous lists cannot read task counts or joined community titles.
    ...(!isAnonymousVisitor() ? (['tasks_count', 'team.title as team_title'] as const) : []),
    { members: ['user'] },
  ],
  initialData: [],
  orderBy: 'title asc',
  limit: isAnonymousVisitor() ? 1000 : 99999,
  cacheKey: 'spaces',
  transform(data) {
    for (let space of data) {
      space.name = space.name.toString()
    }
    return data
  },
  immediate: true,
})

// Anonymous visitors read from gameplan.public_lists.spaces, which clamps pages to 1,000.
// Load remaining pages sequentially so links, sidebars, and searches cover all public spaces.
if (isAnonymousVisitor()) {
  watch(
    () => [spaces.isFinished, spaces.hasNextPage] as const,
    ([isFinished, hasNextPage]) => {
      if (isFinished && hasNextPage && !spaces.loading && !spaces.error) {
        spaces.next()
      }
    },
  )
}
/**
 * A failed request leaves the list empty, which reads the same as a community with no
 * spaces. Callers check this before saying a space is missing or that there are none.
 * Cached rows still count as loaded when only a refresh fails.
 */
export const spacesStatus = computed<'loading' | 'ready' | 'failed'>(() => {
  if (spaces.data?.length) return 'ready'
  if (spaces.error) return 'failed'
  return spaces.isFinished ? 'ready' : 'loading'
})

/**
 * The error from a Community or Space list that failed with no rows to show, else null.
 * Lookups in an empty list say "not found", so check this before saying so.
 */
export const communityDataError = computed<unknown>(() => {
  if (spacesStatus.value === 'failed') return spaces.error
  if (communities.error && !communities.data?.length) return communities.error
  return null
})

export function reloadCommunityData() {
  return Promise.all([communities.reload(), spaces.reload()])
}

export function useSpace(name: MaybeRefOrGetter<string | undefined>) {
  return computed(() => {
    let _name = toValue(name)
    if (!_name) return null
    return getSpace(_name)
  })
}

/**
 * Shared gates for the space-action menus (the options dropdown and the discussions-header
 * menu). Kept in one place so a permission-rule change can't leave the two menus disagreeing
 * about who may edit vs. manage a space. `canEditSpace` only says the space is writable at all
 * (live, and not read-only mode); `canManageAccess` mirrors the backend `can_manage_space`;
 * `canEditSettings` is both, and gates everything that writes GP Project itself (rename, change
 * community, merge, archive, delete); `canChangeMembership` gates joining and leaving, and
 * `canMoveDiscussions` the bulk move. The last two are neither edits nor admin actions, and both
 * are closed to guests.
 *
 * They are kept off `canEditSpace` because a guest may edit content in a space they were
 * granted while being unable to do either of these. For membership, `get_joined_spaces` unions
 * GP Member rows with GP Guest Access rows, so a granted space looks "joined" to a guest while
 * `leave_spaces` only touches member rows; for the move, the backend refuses it outright.
 * Either way, offering the control produces a button that can never do anything.
 */
export function useSpacePermissions(spaceId: MaybeRefOrGetter<string | undefined>) {
  const space = useSpace(spaceId)
  const sessionUser = useSessionUser()
  const isArchived = computed(() => Boolean(space.value?.archived_at))
  const isGuestUser = computed(() => isGuest(sessionUser))
  const canEditSpace = computed(() => !readOnlyMode && !isArchived.value)
  const canManageAccess = computed(() => !readOnlyMode && canManageSpace(space.value, sessionUser))
  const canUnarchive = computed(
    () =>
      canManageAccess.value &&
      Boolean(space.value) &&
      canMoveContentToSpace(null, { ...space.value!, archived_at: undefined }, sessionUser),
  )
  // Renaming a space, moving it, merging it, archiving or deleting it are all writes
  // on GP Project, which the backend gates with can_manage_space. canEditSpace only
  // says the space is writable at all (not archived, not read-only), so it is never
  // enough on its own — every member can read a public space they do not manage.
  const canEditSettings = computed(() => canEditSpace.value && canManageAccess.value)
  const canChangeMembership = computed(() => canEditSpace.value && !isGuestUser.value)
  const canMoveDiscussions = computed(() => canEditSpace.value && !isGuestUser.value)
  return {
    space,
    isArchived,
    canEditSpace,
    canEditSettings,
    canManageAccess,
    canUnarchive,
    canChangeMembership,
    canMoveDiscussions,
  }
}

/**
 * Can a new discussion be started in this space? The backend refuses posts in an archived
 * space, and read-only mode blocks every write, so both are filtered out before a space is
 * ever offered as a target.
 *
 * Membership is not part of the test, for guests or anyone else, because read access and
 * post access are the same thing. Backend `can_create_content` lets a guest start a
 * discussion in any space they can view, and a guest's spaces list holds only the spaces
 * they were granted. Pages and tasks stay closed to guests; they are gated separately.
 */
export function canPostInSpace(space: Space | null | undefined) {
  return Boolean(space && !readOnlyMode && !space.archived_at)
}

export function getSpace(name: string) {
  return spaces.data?.find((space) => space.name.toString() === name.toString()) ?? null
}

const spaceRequests = new Map<string, Promise<Space | null>>()

export async function fetchSpace(name: string): Promise<Space | null> {
  const existing = getSpace(name)
  if (existing) return existing

  const key = String(name)
  const inFlight = spaceRequests.get(key)
  if (inFlight) return inFlight

  const request = (async () => {
    try {
      let doc: Space | undefined
      if (isAnonymousVisitor()) {
        const response = await fetch(`/api/v2/document/GP%20Project/${encodeURIComponent(name)}`)
        if (!response.ok) return null
        doc = (await response.json()).data
      } else {
        doc = await call<Space>('frappe.client.get', { doctype: 'GP Project', name })
      }
      if (!doc?.name) return null
      doc.name = doc.name.toString()
      if (!doc.members) doc.members = []
      if (spaces.data && !spaces.data.some((s) => s.name.toString() === doc.name.toString())) {
        spaces.data.push(doc)
      }
      return doc
    } catch {
      return null
    }
  })()

  spaceRequests.set(key, request)
  request.finally(() => {
    window.setTimeout(() => spaceRequests.delete(key), 1000)
  })
  return request
}

export const joinedSpaces = useCall<string[]>({
  url: '/api/v2/method/GP Project/get_joined_spaces',
  cacheKey: 'joinedSpaces',
  initialData: [],
  // Nobody signed in has joined anything.
  immediate: !isAnonymousVisitor(),
})

export function getSpaceUnreadCount(spaceId: string) {
  return getProjectUnreadCount(spaceId)
}

export function trackSpaceVisit(spaceId: string) {
  return spaceVisitApi.runMethod.submit({
    method: 'track_visits',
    params: { spaces: [spaceId] },
  })
}

const spaceDoctype = useDoctype<GPProject>('GP Project')
// Mount-time visit tracking can overlap a menu action. Keep it off spaceDoctype's single
// shared runMethod request so the two calls cannot cross-resolve each other's state.
const spaceVisitApi = useDoctype<GPProject>('GP Project')

export function hasJoined(spaceId: MaybeRefOrGetter<string>) {
  return joinedSpaces.data?.includes(toValue(spaceId))
}

export function joinSpace(space: Space) {
  return spaceDoctype.runMethod
    .submit({
      method: 'join_spaces',
      params: { spaces: [space.name] },
    })
    .then(() => {
      joinedSpaces.reload()
    })
}

export function leaveSpace(space: Space) {
  return spaceDoctype.runMethod
    .submit({
      method: 'leave_spaces',
      params: { spaces: [space.name] },
    })
    .then(() => {
      joinedSpaces.reload()
    })
}

/**
 * Ask before leaving. Leaving a public space is reversible from the space itself, but a
 * private space's view permission *is* its membership (backend `can_view_space`), so the
 * moment you leave you can no longer see the space — or the Join action on it. Getting back
 * in needs another member (or a global admin) to add you, which is worth a warning up front.
 */
export function confirmLeaveSpace(space: Space) {
  dialog.confirm({
    title: `Leave "${space.title}"?`,
    message: isMemberAccess(space.visibility)
      ? "Only its members can see this space. You won't be able to rejoin unless a member adds you back."
      : 'You can rejoin at any time.',
    confirmLabel: 'Leave',
    onConfirm: () => leaveSpace(space),
  })
}

/**
 * The space just archived from its own page. The sidebar drops archived spaces, so it keeps
 * this one, dimmed, until the person leaves the page; otherwise the page they are on has no
 * row in the sidebar. Space.vue clears it when that page goes away.
 */
const lingeringArchivedSpaceId = ref<string | null>(null)

export function isLingeringArchivedSpace(spaceId: string) {
  return lingeringArchivedSpaceId.value === spaceId
}

export function forgetArchivedSpace(spaceId: string) {
  if (isLingeringArchivedSpace(spaceId)) lingeringArchivedSpaceId.value = null
}

// Pass `fromSpacePage` only from the space's own page, which is what clears the dimmed row.
export function archiveSpace(space: Space, { fromSpacePage = false } = {}) {
  dialog.confirm({
    title: `Archive ${space.title}?`,
    message: 'The space becomes read-only, and its discussions no longer show in feeds.',
    confirmLabel: 'Archive',
    onConfirm: async () => {
      await spaceDoctype.runDocMethod.submit({ method: 'archive', name: space.name })
      if (fromSpacePage) lingeringArchivedSpaceId.value = space.name
      toast.success('Space archived', {
        action: { label: 'Undo', onClick: () => undoArchiveSpace(space) },
      })
    },
  })
}

export function unarchiveSpace(space: Space) {
  return spaceDoctype.runDocMethod.submit({
    method: 'unarchive',
    name: space.name,
  })
}

export function markAllAsRead(spaceIds: string[], groupTitle: string) {
  dialog.confirm({
    title: `Mark all discussions in ${groupTitle} as read?`,
    message: 'Their unread counts will be cleared.',
    confirmLabel: 'Mark all as read',
    onConfirm: async () => {
      await markSpacesAsRead(spaceIds)
      // The rows carry their own read state, so an open Unread feed would keep them.
      reloadDiscussionLists()
    },
  })
}

function undoArchiveSpace(space: Space) {
  unarchiveSpace(space).catch((error: unknown) =>
    toast.error(errorText(error, `Could not unarchive ${space.title}.`)),
  )
}

export function isDocMethodLoading(docname: string, method: string) {
  return spaceDoctype.runDocMethod.isLoading(docname, method)
}

export function isMethodLoading(method: string) {
  return spaceDoctype.runMethod.isLoading(method)
}
