<template>
  <div class="h-full touch-pan-y">
    <template v-if="isInitialLoading">
      <ListRowSkeleton
        v-for="index in skeletonRowCount"
        :key="index"
        :show-separator="index < skeletonRowCount"
        label="Loading discussion"
      />
    </template>

    <!-- Pinned rows lead the list, marked by a pin icon rather than a heading. -->
    <List :selectable="selectable" v-model:selection="selectedDiscussions" :class="listClass">
      <DiscussionRow
        v-for="discussion of visiblePinnedDiscussions"
        :key="'pinned-' + discussion.name"
        :discussion="discussion"
        :showSpaceName="!filters || !filters.project"
        :showCommunityName="showCommunity"
        pinned
      />
      <DiscussionRow
        v-for="discussion of visibleDiscussions"
        :key="rowKey(discussion)"
        :discussion="discussion"
        :showSpaceName="!filters || !filters.project"
        :showCommunityName="showCommunity"
        :showCreatedAt="isSortedByCreation"
        :removable="removableBookmarks"
        @remove="removeBookmarkRow(discussion)"
      />
    </List>
    <div class="px-2 sm:px-0">
      <OfflineContentFallback
        v-if="loadFailure"
        class="mx-auto mt-6 max-w-2xl px-6"
        v-bind="loadFailure"
        @retry="retryLoad"
      />
      <LoadError
        v-else-if="discussions.error && !discussions.data"
        class="mx-3"
        :message="errorText(discussions.error, 'Could not load discussions.')"
        @retry="retryLoad"
      />
      <!-- A page past the end of the feed: the feed has discussions, just not this many. -->
      <EmptyStateBox
        class="mx-3"
        v-else-if="pageStart > 0 && !discussions.loading && discussions.data && isEmpty"
        title="No more discussions"
      >
        <Button
          class="mt-4"
          variant="subtle"
          label="Back to page 1"
          :href="firstPageHref"
          target="_self"
        />
      </EmptyStateBox>
      <EmptyStateBox
        class="mx-3"
        v-else-if="!discussions.loading && discussions.data && isEmpty"
        v-bind="emptyState"
      />
      <PublicPager
        v-if="anonymous"
        class="mb-6"
        :previous="pageStart > 0 && !isEmpty"
        :next="discussions.hasNextPage && !isEmpty"
      />
      <div class="flex items-center justify-center p-3" v-else-if="showLoadMoreButton">
        <Button label="Load more" :loading="discussions.loading" @click="loadMore" />
      </div>
      <p v-else-if="offlineEnd" class="p-3 text-center text-p-sm text-ink-gray-5">
        Older discussions need a connection
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, toValue, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { toast, type OrderBy } from 'frappe-ui'
import { List } from 'frappe-ui/list'
import {
  type Discussion,
  UseDiscussionOptions,
  useDiscussions,
  pinScopes,
  pinnedFeedKey,
  FEED_LIMIT,
} from '@/data/discussions'
import { removeBookmark, restoreBookmark } from '@/data/bookmarks'
import { errorText } from '@/utils'
import LoadError from './LoadError.vue'
import DiscussionRow from './DiscussionRow.vue'
import ListRowSkeleton from './ListRowSkeleton.vue'
import EmptyStateBox, { type EmptyState } from './EmptyStateBox.vue'
import OfflineContentFallback from './OfflineContentFallback.vue'
import { useLoadFailure } from '@/data/loadFailure'
import { feedEmptyStates } from '@/data/discussionFeeds'
import { isOnline } from '@/data/online'
import { offlineFeedRows } from '@/data/offlineDownloads'
import PublicPager from './Public/PublicPager.vue'
import { isAnonymousVisitor, publicPageStart, PUBLIC_PAGE_SIZE } from '@/utils/publicAccess'

interface Props {
  filters: UseDiscussionOptions['filters']
  orderBy?: UseDiscussionOptions['orderBy']
  cacheKey?: string
  showPinned?: boolean
  selectable?: boolean
  // Name each row's community too, for lists that mix communities. A space name
  // alone is ambiguous there.
  showCommunity?: boolean
  emptyState?: EmptyState
  // Bookmark rows get a hover button that removes the bookmark, with Undo.
  removableBookmarks?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  showPinned: true,
  selectable: false,
  showCommunity: false,
  removableBookmarks: false,
  emptyState: () => feedEmptyStates.recent,
})

const selectedDiscussions = defineModel<string[]>('selectedDiscussions', { default: () => [] })

// Match the hand-rolled DiscussionRow geometry: 12px gap + 16px row padding
// on mobile, 16px gap + the default 12px padding on desktop.
const listClass = 'max-sm:list-gap-3 sm:list-gap-4 max-sm:list-row-px-4'

const anonymous = isAnonymousVisitor()
const route = useRoute()
const router = useRouter()
// Fixed for this list's life: parents key the list by `?page`, so a new page mounts a new list.
const pageStart = publicPageStart(route.query.page)
// Past the first page pinned rows do not lead, and sit in their date position instead,
// as on the server-rendered page.
const showPinned = props.showPinned && pageStart === 0
const firstPageHref = router.resolve({ path: route.path }).href

const discussions = useDiscussions({
  filters: props.filters,
  orderBy: props.orderBy,
  cacheKey: props.cacheKey,
  start: pageStart,
  limit: anonymous ? PUBLIC_PAGE_SIZE : undefined,
})

const pinnedDiscussions = useDiscussions({
  filters: () => {
    const baseFilters = toValue(props.filters)

    return {
      ...baseFilters,
      pinned_at: ['is', 'set'],
      pin_scope: ['in', pinScopes(Boolean(baseFilters?.project))],
    }
  },
  orderBy: 'pinned_at desc' as OrderBy,
  limit: 99999,
  cacheKey: props.cacheKey ? pinnedFeedKey(props.cacheKey) : undefined,
  immediate: showPinned,
})

// Offline, the next page cannot be fetched, so "Load more" shows the next downloaded
// discussions instead. Only in the order downloads are kept, newest activity first.
const offlineRows = ref<Discussion[]>([])
const offlineEnd = ref(false)

const filters = computed(() => toValue(props.filters))
const skeletonRowCount = 3
const isInitialLoading = computed(() => discussions.loading && !discussions.data?.length)
const loadFailure = useLoadFailure(discussions, 'discussions')
const showLoadMoreButton = computed(
  () => discussions.hasNextPage && !isEmpty.value && !loadFailure.value && !offlineEnd.value,
)
const isSortedByCreation = computed(() => toValue(props.orderBy) === 'creation desc')

// Held back until the first page arrives, so they do not sit above the skeleton rows.
const visiblePinnedDiscussions = computed(() =>
  isInitialLoading.value ? [] : pinnedDiscussions.data || [],
)
const pinnedNames = computed(() => new Set(visiblePinnedDiscussions.value.map((d) => d.name)))
const isEmpty = computed(
  () => visiblePinnedDiscussions.value.length === 0 && visibleDiscussions.value.length === 0,
)

// Rows removed here hide at once; the list reloads once the server agrees. A pinned
// discussion already leads the list, so it is not shown again in its date position.
const removedRowKeys = ref(new Set<string>())
const visibleDiscussions = computed(() =>
  [...(discussions.data || []), ...offlineRows.value].filter(
    (discussion) =>
      !removedRowKeys.value.has(rowKey(discussion)) && !pinnedNames.value.has(discussion.name),
  ),
)

watch(isOnline, (online) => {
  if (!online) return
  offlineRows.value = []
  offlineEnd.value = false
})

async function loadMore() {
  if (isOnline.value) return discussions.next()
  const order = toValue(props.orderBy) ?? 'last_post_at desc'
  const shown = new Set(visibleDiscussions.value.map((discussion) => discussion.name))
  const rows =
    props.cacheKey && order === 'last_post_at desc'
      ? (await offlineFeedRows(props.cacheKey)).filter((row) => !shown.has(row.name))
      : []
  if (rows.length <= FEED_LIMIT) offlineEnd.value = true
  offlineRows.value = [...offlineRows.value, ...rows.slice(0, FEED_LIMIT)]
}

// The pinned list fails with the main one on a failed first load, so retry both.
function retryLoad() {
  discussions.reload()
  if (showPinned) pinnedDiscussions.reload()
}

function rowKey(discussion: Discussion) {
  return discussion.bookmark || discussion.name
}

function removeBookmarkRow(discussion: Discussion) {
  const key = rowKey(discussion)
  setRowRemoved(key, true)
  removeBookmark(discussion)
    .then(() => {
      discussions.reload()
      toast.success('Bookmark removed', {
        action: { label: 'Undo', onClick: () => undoRemoveBookmark(discussion, key) },
      })
    })
    .catch((error: unknown) => {
      setRowRemoved(key, false)
      toast.error(errorText(error, 'Could not remove the bookmark.'))
    })
}

function undoRemoveBookmark(discussion: Discussion, key: string) {
  restoreBookmark(discussion)
    .then(() => {
      setRowRemoved(key, false)
      discussions.reload()
    })
    .catch((error: unknown) => toast.error(errorText(error, 'Could not restore the bookmark.')))
}

function setRowRemoved(key: string, removed: boolean) {
  const keys = new Set(removedRowKeys.value)
  if (removed) keys.add(key)
  else keys.delete(key)
  removedRowKeys.value = keys
}

defineExpose({ discussions, pinnedDiscussions })
</script>
