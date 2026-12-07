import { computed, reactive, readonly, ref, watch } from 'vue'
import { call, frappeRequest, useCall } from 'frappe-ui'
import { del, get, update } from 'idb-keyval'
import { cacheFor } from './offline/cache'
import { isNetworkError, onReconnect } from './online'
import router from '@/router'
import { setCommunityOrder } from './communityOrder'
import { loadPinnedSpaces } from './pinnedSpaces'
import { loadQuickReactionSlots } from './reactionPreferences'
import {
  loadSidebarPreferences,
  type SidebarBadgeStyle,
  type SpaceSidebarSort,
} from './sidebarPreferences'
import { session } from './session'
import { onSocketEvent } from '@/socket'
import { isAnonymousVisitor } from '@/utils/publicAccess'
import { sessionUserFromCookie } from '@/utils/sessionCookie'
import { usePager } from './usePager'

export type EmailDigestFrequency = 'Off' | 'Weekly'
export type EmailDigestDayOfWeek =
  | 'Monday'
  | 'Tuesday'
  | 'Wednesday'
  | 'Thursday'
  | 'Friday'
  | 'Saturday'
  | 'Sunday'

let restrictionExpiryTimer: ReturnType<typeof setTimeout> | undefined

let usersByName = reactive<Record<string, UserInfo>>({})

export interface UserInfo {
  /** The person's first favourite badge, while badges are on. */
  favorite_badges?: import('./badges').FavoriteBadge[]
  banned_communities?: string[]
  community_restrictions?: { community: string; reason: string; expires_at?: string }[]
  name: string
  email: string
  enabled: number
  user_image: string
  full_name: string
  user_type: string
  creation: string
  user_profile: string
  image_background_color: string
  is_image_background_removed: number
  discussions_count_3m: number
  comments_count_3m: number
  community_order?: unknown
  pinned_spaces?: unknown
  quick_reaction_emojis?: unknown
  sidebar_badge_style?: SidebarBadgeStyle
  show_all_discussions?: 0 | 1
  space_sidebar_sort?: SpaceSidebarSort
  hide_inactive_spaces?: 0 | 1
  email_digest_frequency?: EmailDigestFrequency
  email_digest_day_of_week?: EmailDigestDayOfWeek
  email_digest_last_sent_on?: string
  bio: string
  role: 'Gameplan Admin' | 'Gameplan Member' | 'Gameplan Guest'
  isGuest?: boolean
  isNotGuest?: boolean
  isDisabled?: boolean
  /**
   * True for a record `useUser` invented because the id is not in the store — either the
   * user has not been fetched yet, or is not a Gameplan user at all (`get_user_info` only
   * returns users holding a Gameplan role). Its `full_name` is a guess (the local part of
   * the email), so callers with a better name of their own should prefer theirs.
   */
  isPlaceholder?: boolean
}

function mergeUserInfo(user: UserInfo) {
  user.isGuest = user.role === 'Gameplan Guest'
  user.isNotGuest = !user.isGuest
  user.isDisabled = user.enabled === 0
  // Set explicitly (not just left undefined) so merging a real record over a placeholder
  // already in the store clears the flag — `Object.assign` only copies keys it has.
  user.isPlaceholder = false
  const existing = usersByName[user.name]
  if (existing) {
    Object.assign(existing, user)
  } else {
    usersByName[user.name] = user
  }
  if (user.name === session.user) {
    clearTimeout(restrictionExpiryTimer)
    const deadlines = (user.community_restrictions || [])
      .flatMap((r) => (r.expires_at ? [Date.parse(r.expires_at)] : []))
      .filter((d) => d > Date.now())
    if (deadlines.length)
      restrictionExpiryTimer = setTimeout(
        () => refreshOwnRestrictions(),
        Math.min(Math.min(...deadlines) - Date.now() + 100, 2147483647),
      )
    setCommunityOrder(user.community_order)
    loadPinnedSpaces(user.pinned_spaces, user.user_profile)
    loadQuickReactionSlots(user.quick_reaction_emojis, user.user_profile)
    loadSidebarPreferences(user)
  }
}

export let sessionUserInfo = useCall<UserInfo[], { user: string | null }>({
  url: '/api/v2/method/gameplan.api.get_user_info',
  params: () => ({ user: sessionUserFromCookie() }),
  cacheKey: 'SessionUser',
  initialData: [],
  transform(data) {
    for (let user of data) {
      mergeUserInfo(user)
    }
    sessionUserReplied.value = true
    return data
  },
  onError(error) {
    if (error && error.type === 'AuthenticationError') {
      let { pathname, search, hash } = window.location
      window.location.href = '/login?redirect-to=' + encodeURIComponent(pathname + search + hash)
    }
  },
  immediate: false,
})

const firstFetchSettled = ref(false)
// Set when a reply lands, after its rows are merged. `sessionUserInfo.isFinished` can turn true first.
const sessionUserReplied = ref(false)

/**
 * True once the signed-in user's record is in the store, or will not come: the request
 * failed, or its reply did not include them. Administrator has no Gameplan role, so
 * `get_user_info` never returns them and they stay a placeholder.
 */
export function isSessionUserSettled() {
  return (
    !useSessionUser().isPlaceholder || Boolean(sessionUserInfo.error) || sessionUserReplied.value
  )
}

/**
 * True once the first `get_user_info` request has SETTLED — succeeded or failed — and
 * never false again. It is `sessionUserInfo.isFinished`, latched.
 *
 * Anything that renders the app shell must gate on this and NOT on `sessionUserInfo.isFinished`
 * directly. `isFinished` only means "no request in flight", so it flips back to false on
 * every reload of the session user. Gating on it unmounts the whole layout and any open
 * dialog for the length of that refetch: the app visibly blanks out. A refetch must never
 * unmount anything.
 *
 * Settle, not success, is deliberate. A failed load (500, offline, permission error) has
 * to leave the app mounted and degraded, the way `isFinished` did. Latching on success
 * only would leave the shell unmounted forever after one bad response — a permanently
 * blank page, which is worse than the bug being fixed here.
 */
export const usersReady = readonly(firstFetchSettled)

/**
 * Start the app without the user list, for someone who is not signed in. `get_user_info`
 * is closed to them; the authors on a public page are looked up one by one instead (see
 * `requestPublicProfile`).
 */
export function settleUsersWithoutFetching() {
  firstFetchSettled.value = true
}

// Latched from `isFinished` rather than from the onSuccess/onError hooks so it cannot
// drift from what "the request has settled" means: onSuccess is skipped for a response
// with no body, which would strand the flag at false. Never stopped, by design — this
// module lives as long as the app.
watch(
  () => sessionUserInfo.isFinished,
  (isFinished) => {
    if (isFinished) firstFetchSettled.value = true
  },
  { immediate: true },
)

// A profile edit changes what everyone else renders (avatar, name, role), so the backend
// broadcasts the changed profile to every session, and only users loaded here are refetched.
// Skipped until the first session user fetch has settled.
onSocketEvent('gameplan:users_changed', (payload) => {
  if (!usersReady.value || isAnonymousVisitor()) return
  for (const user of Object.values(usersByName)) {
    if (!user.isPlaceholder && user.user_profile === payload.profile) refetchUser(user.name)
  }
})

export function updateUserInfo(user: UserInfo) {
  mergeUserInfo(user)
}

const requestedUsers = new Set<string>()
const pendingUsers = new Set<string>()
let userBatchTimer: number | null = null

function requestUser(name: string) {
  if (requestedUsers.has(name)) return
  requestedUsers.add(name)
  pendingUsers.add(name)
  userBatchTimer ??= window.setTimeout(fetchPendingUsers, 0)
}

export function refetchUser(name: string) {
  requestedUsers.delete(name)
  requestUser(name)
}

async function fetchPendingUsers() {
  userBatchTimer = null
  const names = [...pendingUsers].slice(0, 100)
  names.forEach((name) => pendingUsers.delete(name))
  if (pendingUsers.size) userBatchTimer = window.setTimeout(fetchPendingUsers, 0)
  const owner = sessionUserFromCookie()
  try {
    const rows = await call<UserInfo[]>('gameplan.api.get_user_info', { users: names })
    rows.forEach(mergeUserInfo)
    if (owner && sessionUserFromCookie() === owner) rememberUsers(owner, rows)
  } catch (error) {
    names.forEach((name) => requestedUsers.delete(name))
    if (owner && isNetworkError(error)) recallUsers(owner, names)
    else console.error('Could not load users', error)
  }
}

const REMEMBERED_USERS = ['Remembered users']
const REMEMBER_AT_MOST = 5000
const recalledUsers = new Set<string>()

export async function rememberUsers(owner: string, rows: UserInfo[]) {
  if (!rows.length) return
  await update<string>(cacheFor(owner).callKey(REMEMBERED_USERS), (stored) => {
    const users: Record<string, UserInfo> = stored ? JSON.parse(stored) : {}
    for (const row of rows) {
      delete users[row.name]
      users[row.name] = row
    }
    const names = Object.keys(users)
    names.slice(0, names.length - REMEMBER_AT_MOST).forEach((name) => delete users[name])
    return JSON.stringify(users)
  }).catch(() => {})
}

async function recallUsers(owner: string, names: string[]) {
  const stored = await get<string>(cacheFor(owner).callKey(REMEMBERED_USERS)).catch(() => null)
  if (!stored || sessionUserFromCookie() !== owner) return
  const users: Record<string, UserInfo> = JSON.parse(stored)
  for (const name of names) {
    if (name === session.user || !users[name] || !usersByName[name]?.isPlaceholder) continue
    mergeUserInfo({ ...users[name] })
    recalledUsers.add(name)
  }
}

onReconnect(() => {
  recalledUsers.forEach(refetchUser)
  recalledUsers.clear()
})

del(cacheFor().callKey(['Users'])).catch(() => {})

export interface UserSearchParams {
  query?: string
  start?: number
  limit?: number
  order_by?: 'relevance' | 'full_name' | 'creation' | 'role' | 'trust_level'
  descending?: boolean
  include_guests?: boolean
  include_disabled?: boolean
  community?: string
  exclude_community?: string
  exclude_space?: string | number
}

export async function searchUsers(params: UserSearchParams = {}): Promise<UserInfo[]> {
  const owner = sessionUserFromCookie()
  const rows = await call<UserInfo[]>('gameplan.api.search_users', params)
  rows.forEach(mergeUserInfo)
  if (owner && sessionUserFromCookie() === owner) rememberUsers(owner, rows)
  return rows.map((row) => usersByName[row.name])
}

export function useUserSearch(params: () => UserSearchParams | null, wait = 250) {
  const pager = usePager<UserInfo>(
    (start) => {
      const value = params()
      if (!value) return Promise.resolve([])
      if (isAnonymousVisitor() && start > 0) return Promise.resolve([])
      const rows = isAnonymousVisitor()
        ? searchPublicAuthors(value.query || '')
        : searchUsers({ ...value, start })
      return rows.catch((error) => {
        console.error('Could not search users', error)
        throw error
      })
    },
    () => params()?.limit ?? 20,
    wait,
  )

  function reload() {
    if (params()) pager.reload()
    else pager.cancel()
  }

  function next() {
    if (params()) pager.next()
  }

  watch(params, reload, { immediate: true, deep: true })
  return {
    results: pager.rows,
    loading: pager.loading,
    error: pager.error,
    hasNextPage: pager.hasNextPage,
    reload,
    next,
  }
}

const memberCountCall = useCall<number>({
  url: '/api/v2/method/gameplan.api.get_member_count',
  cacheKey: 'MemberCount',
  immediate: false,
})

/** How many people the People page lists: enabled accounts, guests excluded. */
export const memberCount = computed(() => memberCountCall.data ?? 0)

export function loadMemberCount() {
  memberCountCall.reload()
}

// Shared so `useUser('')` is referentially stable across renders, and never lands in
// `usersByName` (its key would be the empty string and the next unknown actor would
// inherit whatever the last one merged into it).
const unknownUser = getPlaceholderUser('', 'Unknown')

/**
 * Resolve a user id to its `UserInfo`, or to a placeholder (`isPlaceholder`) when the id
 * is not in the store — the user list is still loading, or the user is not in it at all.
 *
 * "The session user" is what *calling it with no arguments* means, plus the explicit
 * `'sessionUser'` sentinel. Any id that is actually passed resolves to that id, and an
 * empty, `null` or `undefined` one resolves to the shared Unknown placeholder — never to
 * the session user. That is why the sentinel is an arity check and not a parameter
 * default: a default also fires for an explicitly passed `undefined`, which is how the
 * viewer's own name ended up rendered as the actor on someone else's activity whenever
 * the actor field came back empty.
 */
export function useUser(...args: [] | [email: string | null | undefined]): UserInfo {
  let email = args.length === 0 ? session.user : args[0]
  if (email === 'sessionUser') {
    email = session.user
  }
  if (!email) return unknownUser
  if (!usersByName[email]) {
    usersByName[email] = getPlaceholderUser(email, email.split('@')[0])
  }
  if (usersByName[email].isPlaceholder) {
    if (isAnonymousVisitor()) requestPublicProfile(email)
    else if (session.isLoggedIn) requestUser(email)
  }
  return usersByName[email]
}

// For someone who is not signed in, a user id is a profile handle (the server never sends
// them an email address). Each handle seen is looked up once, batched per tick, and the
// name and avatar merged into its placeholder. A handle the server will not describe (its
// owner wrote nothing public) keeps the placeholder.
const requestedHandles = new Set<string>()
const pendingHandles = new Set<string>()
let publicProfileTimer: number | null = null

function requestPublicProfile(handle: string) {
  if (requestedHandles.has(handle)) return
  requestedHandles.add(handle)
  pendingHandles.add(handle)
  publicProfileTimer ??= window.setTimeout(fetchPublicProfiles, 0)
}

interface PublicProfile {
  handle: string
  full_name: string
  image: string | null
  image_background_color: string | null
  is_image_background_removed: number
}

async function fetchPublicProfiles() {
  publicProfileTimer = null
  // Match the server's 100-profile cap without dropping the rest of a long thread.
  const handles = [...pendingHandles].slice(0, 100)
  handles.forEach((handle) => pendingHandles.delete(handle))
  await fetchPublicProfileBatch(handles)
  if (pendingHandles.size) publicProfileTimer ??= window.setTimeout(fetchPublicProfiles, 0)
}

function applyPublicProfiles(profiles: PublicProfile[]) {
  return profiles.map((profile) => {
    requestedHandles.add(profile.handle)
    return Object.assign(usersByName[profile.handle] ?? useUser(profile.handle), {
      full_name: profile.full_name,
      user_image: profile.image || '',
      image_background_color: profile.image_background_color || '',
      is_image_background_removed: profile.is_image_background_removed || 0,
      user_profile: profile.handle,
      enabled: 1,
      isPlaceholder: false,
    })
  })
}

async function searchPublicAuthors(query: string) {
  const profiles = await frappeRequest<PublicProfile[]>({
    url: 'gameplan.public_search.authors',
    method: 'GET',
    params: { query },
  })
  return applyPublicProfiles(profiles)
}

async function fetchPublicProfileBatch(handles: string[]) {
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const profiles = await call<PublicProfile[]>('gameplan.api.get_public_user_info', { handles })
      applyPublicProfiles(profiles)
      return
    } catch (error) {
      if (attempt === 2) {
        handles.forEach((handle) => requestedHandles.delete(handle))
        console.error('Could not load public profiles', error)
      } else {
        await new Promise((resolve) => window.setTimeout(resolve, 1000 * (attempt + 1)))
      }
    }
  }
}

function getPlaceholderUser(email: string, full_name: string) {
  return {
    name: email,
    email: email,
    full_name: full_name,
    isPlaceholder: true,
    user_image: '',
    role: 'Gameplan Member',
    enabled: 1,
    user_profile: '',
    image_background_color: '',
    is_image_background_removed: 0,
    user_type: 'Website User',
  } as UserInfo
}

export function useSessionUser() {
  return useUser('sessionUser')
}

export function isGameplanAdmin(user: UserInfo = useSessionUser()) {
  return user.name === 'Administrator' || user.role === 'Gameplan Admin'
}

async function refreshOwnRestrictions() {
  if (!session.user || session.user === 'Guest') return
  try {
    const restrictions = await call<NonNullable<UserInfo['community_restrictions']>>(
      'gameplan.restriction_queries.my_bans',
    )
    const user = useSessionUser()
    mergeUserInfo({
      ...user,
      community_restrictions: restrictions,
      banned_communities: restrictions.map((r) => r.community),
    })
  } catch (error) {
    console.warn('Could not refresh account restrictions', error)
  }
}
onSocketEvent('gameplan:restrictions_changed', refreshOwnRestrictions)
window.addEventListener('focus', refreshOwnRestrictions)
