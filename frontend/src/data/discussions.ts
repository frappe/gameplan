import { type MaybeRefOrGetter, ref, watch } from 'vue'
import { revalidateOnReconnect } from '@/data/offline/resources'
import { type CacheKey, UseListOptions, useCall, useDoc, useList } from 'frappe-ui'
import { useDocumentVisibility } from '@vueuse/core'
import { isAnonymousVisitor } from '@/utils/publicAccess'
import { GPDiscussion } from '@/types/doctypes'
import type { FeedType } from './discussionFeeds'
import { createSharedDoc } from './sharedDoc'

// Reload the feed when the tab is re-activated after sitting in the background
// for at least this long, so new posts show up without a manual refresh.
const STALE_RELOAD_THRESHOLD = 2 * 60 * 1000

const reloadSignal = ref(0)

/**
 * Reload every mounted discussion feed.
 *
 * A row's read state comes from the list response, not from the unread-count store, so an
 * action taken outside a feed (marking a whole community read from the sidebar) leaves the
 * rows looking unread until they refetch. Callers used to reach into `DiscussionList` through
 * a template ref, which only works while the action lives on the same page as the list.
 */
export function reloadDiscussionLists() {
  reloadSignal.value++
}

export interface Discussion extends GPDiscussion {
  project_title: string
  last_post_at: string
  unread: number
  last_comment_content?: string
  last_poll_title?: string
  bookmark?: string
  bookmarked_comment?: string | null
  bookmarked_post_by?: string
  bookmarked_post_content?: string
  bookmarked_post_at?: string
}

export const FEED_LIMIT = 50
export const discussionFeedKey = (name: CacheKey) => ['Discussions', name]
export const pinnedFeedKey = (name: CacheKey) => ['pinned', name]
// Community pins also appear in their own Space.
export const pinScopes = (space: boolean) => (space ? ['Space', 'Category'] : ['Category'])

export interface DiscussionFeedRow {
  project?: string | number
  team?: string
  last_post_at?: string
  pinned_at?: string | null
  pin_scope?: string
}

export type { FeedType }

const FEED_TYPES: FeedType[] = ['recent', 'unread', 'participating']

/**
 * Where each feed caches its rows. Shared with offline downloads, which fills the same
 * entries so a Space the device has never opened still lists its discussions offline.
 */
export const spaceFeedKey = (spaceId: string | number, feedType: FeedType = 'recent') =>
  `SpaceDiscussions-${spaceId}-${feedType}`
export const communityFeedKey = (communityId: string, feedType: FeedType = 'recent') =>
  `Discussions-${communityId}-${feedType}`

export interface DiscussionFeed {
  key: string
  space?: string
  community?: string
  pinned: boolean
  filtered?: boolean
}

/** Scope and pin rules of a cached feed, shared by online feeds and downloads. */
export function feedScope(key: unknown): Omit<DiscussionFeed, 'key'> | null {
  const inner = Array.isArray(key) ? key[1] : key
  const pinned = Array.isArray(inner) && inner[0] === 'pinned'
  const name = pinned ? inner[1] : inner
  if (typeof name !== 'string') return null
  const space = new RegExp(`^SpaceDiscussions-(.+)-(${FEED_TYPES.join('|')})$`).exec(name)
  if (space) return { space: space[1], pinned, filtered: space[2] !== 'recent' }
  const community = new RegExp(`^Discussions-(.+)-(${FEED_TYPES.join('|')})$`).exec(name)
  return community ? { community: community[1], pinned, filtered: community[2] !== 'recent' } : null
}

export type UseDiscussionOptions = Pick<
  UseListOptions<Discussion>,
  'cacheKey' | 'filters' | 'limit' | 'start' | 'orderBy' | 'immediate'
>

export function useDiscussions(options: UseDiscussionOptions) {
  // Track when the list was last fetched so we only reload a stale feed.
  let lastLoadedAt = Date.now()

  const discussions = useList<Discussion>({
    url: '/api/v2/method/gameplan.gameplan.doctype.gp_discussion.api.get_discussions',
    doctype: 'GP Discussion',
    cacheKey:
      !isAnonymousVisitor() && options.cacheKey ? discussionFeedKey(options.cacheKey) : undefined,
    filters: options.filters,
    limit: options.limit || FEED_LIMIT,
    start: options.start,
    orderBy: options.orderBy,
    immediate: options.immediate ?? true,
    onSuccess() {
      lastLoadedAt = Date.now()
    },
  })

  const visibility = useDocumentVisibility()
  watch(visibility, (state) => {
    if (state !== 'visible') return
    // Skip if it never loaded, is mid-fetch, or was refreshed recently.
    if (discussions.loading || !discussions.data) return
    if (Date.now() - lastLoadedAt < STALE_RELOAD_THRESHOLD) return
    discussions.reload()
  })

  // Only feeds that have already loaded need a refresh; an untouched one fetches on demand.
  watch(reloadSignal, () => {
    if (!discussions.data) return
    discussions.reload()
  })

  return discussions
}

interface DiscussionDoc extends GPDiscussion {
  last_unread_comment: string
  last_unread_poll: string
  is_bookmarked: boolean
  is_following: boolean
  views: number
  highlighted_reply: {
    name: string
    owner: string
    content: string
    highlighted_by: string
    highlighted_at: string
  } | null
}

interface DiscussionMethods {
  closeDiscussion: () => void
  reopenDiscussion: () => void
  pinDiscussion: (data: { pin_scope: 'Category' | 'Space' }) => void
  unpinDiscussion: () => void
  addBookmark: () => void
  removeBookmark: () => void
  moveToProject: (data: { project: string }) => void
  setFollowing: (data: { following: boolean }) => { is_following: boolean }
  highlightComment: (data: { comment: string }) => void
  unhighlightComment: (data: { comment: string }) => void
}

// One document per discussion, shared across mounts (see sharedDoc).
const sharedDiscussion = createSharedDoc((name: string) => {
  const discussion = useDoc<DiscussionDoc, DiscussionMethods>({
    doctype: 'GP Discussion',
    name,
    methods: {
      closeDiscussion: 'close_discussion',
      reopenDiscussion: 'reopen_discussion',
      pinDiscussion: 'pin_discussion',
      unpinDiscussion: 'unpin_discussion',
      addBookmark: 'add_bookmark',
      removeBookmark: 'remove_bookmark',
      moveToProject: 'move_to_project',
      setFollowing: 'set_following',
      highlightComment: 'highlight_comment',
      unhighlightComment: 'unhighlight_comment',
    },
  })
  // Read markers belong to the reader, so they skip the write check: a banned member can
  // still mark a discussion read.
  return Object.assign(discussion, {
    trackVisit: useCall({
      url: '/api/method/gameplan.api.set_discussion_read_state',
      method: 'POST',
      immediate: false,
      params: () => ({ discussion: name }),
    }),
    markAsUnread: useCall({
      url: '/api/method/gameplan.api.set_discussion_read_state',
      method: 'POST',
      immediate: false,
      params: () => ({ discussion: name, unread: true }),
    }),
  })
})

/** The discussion behind `name`, followed as that id changes. It reloads on reconnect while
 *  the caller is mounted. */
export function useDiscussion(name: MaybeRefOrGetter<string>) {
  return revalidateOnReconnect(sharedDiscussion(name))
}
