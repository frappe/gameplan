<template>
  <PageHeaderMobile class="sm:hidden" title="Notifications" />
  <PageHeader class="hidden sm:flex">
    <Breadcrumbs :items="[{ label: 'Notifications', route: { name: 'Notifications' } }]" />
  </PageHeader>

  <div class="body-container pt-4 sm:pt-5">
    <div class="mb-3 flex items-center justify-between px-4 sm:px-3 gap-3">
      <TabButtons :options="tabOptions" v-model="activeTab" />
      <Button
        @click="confirmMarkAllAsRead"
        :loading="markAllAsRead.loading"
        v-if="canMarkAllAsRead"
      >
        Mark all as read
      </Button>
    </div>
  </PageHeader>

  <div class="body-container" :style="{ '--toolbar-height': `${toolbarHeight}px` }">
    <div
      ref="toolbarEl"
      class="sticky top-0 z-30 -mx-3 flex flex-wrap items-center gap-3 bg-surface-base px-7 pb-3 pt-4 sm:-mx-5 sm:flex-nowrap sm:px-8 sm:pt-5"
    >
      <TabButtons class="shrink-0" :options="tabOptions" v-model="activeTab" />
      <div
        v-if="reserveFilters"
        :class="!showFilters && 'invisible'"
        class="-mx-4 w-[calc(100%+2rem)] overflow-x-auto px-4 py-0.5 sm:mx-0 sm:ms-auto sm:w-auto sm:min-w-0 sm:px-0"
      >
        <NotificationFilters class="w-max" />
      </div>
    </div>

    <template v-if="isInitialLoading">
      <ListRowSkeleton
        v-for="index in skeletonRowCount"
        :key="index"
        :show-separator="index < skeletonRowCount"
        label="Loading notification"
      />
    </template>

    <LoadError
      v-else-if="activeList.error && !notifications?.length && !loadFailure"
      class="mx-4 sm:mx-3"
      :message="errorText(activeList.error, 'Could not load notifications.')"
      @retry="activeList.reload()"
    />

    <List
      v-else-if="notifications?.length"
      class="max-sm:list-gap-3 sm:list-gap-4 max-sm:list-row-px-4"
    >
      <ListRow
        v-for="notification in notifications"
        :key="notification.name"
        :route="notificationRoute(notification) ?? undefined"
        class="group h-[68px] sm:h-15"
        :class="!notification.read && 'w-[calc(100%-2.5rem)]'"
        @click="openNotification(notification)"
      >
        <ListCell>
          <ReactorAvatars v-if="reactors(notification).length" :users="reactors(notification)" />
          <UserAvatarWithHover
            size="2xl"
            :user="notification.from_user"
            v-else-if="notification.from_user && showAvatar(notification)"
          />
          <div
            class="grid size-10 place-items-center rounded-[8px] bg-surface-gray-2 group-hover:bg-surface-base"
            v-else
          >
            <!-- Reaction rows written before `reacted_by` existed carry only a count. -->
            <ReactionFaceIcon
              class="size-5 text-ink-gray-6"
              v-if="notification.type === 'Reaction'"
            />
            <span
              :class="[notificationIcon(notification), 'size-5 text-ink-gray-6']"
              aria-hidden="true"
              v-else
            />
          </div>
        </ListCell>
        <ListCell>
          <div class="min-w-0 flex-1">
            <div class="flex min-w-0 items-center">
              <div
                class="overflow-hidden text-ellipsis whitespace-nowrap leading-none text-ink-gray-8"
              >
                <span
                  class="overflow-hidden text-ellipsis whitespace-nowrap"
                  :class="
                    notification.read
                      ? 'text-md sm:text-base'
                      : 'text-md-medium sm:text-base-medium'
                  "
                >
                  {{ notification.message }}
                </span>
              </div>
            </div>

            <div class="mt-1.5 flex min-w-0 items-center justify-between">
              <div
                class="inline-flex items-center overflow-hidden text-ellipsis whitespace-nowrap text-md text-ink-gray-5 sm:text-base"
              >
                <div class="flex min-w-0 items-center" v-if="notificationTargetTitle(notification)">
                  <div class="truncate">
                    {{ notificationTargetTitle(notification) }}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </ListCell>
        <ListCell class="justify-end">
          <div>
            <!-- `modified` is when the row last had news: its insert, or the newest reaction
                 that re-lit it. Marking it read leaves `modified` alone (GPNotification.before_save),
                 so the time shown and the list order agree. -->
            <Tooltip :text="fullTimestamp(notification.modified)">
              <time
                class="block shrink-0 whitespace-nowrap text-end text-sm text-ink-gray-5"
                :datetime="notification.modified"
              >
                <span class="sm:hidden">{{ shortTimestamp(notification.modified) }}</span>
                <span class="hidden sm:inline">
                  {{ relativeTimestamp(notification.modified) }}
                </span>
              </time>
            </Tooltip>
            <div
              class="mt-1.5 hidden whitespace-nowrap text-end text-sm text-ink-gray-5 sm:block"
              v-if="notificationLocation(notification)"
            >
              {{ notificationLocation(notification) }}
            </div>
          </div>
        </ListCell>
        <!-- Sits in the 2.5rem gutter the unread row's reduced width leaves free.
             stop+prevent keep the click from bubbling into row navigation. -->
        <div class="absolute -right-10 top-1/2 z-10 -translate-y-1/2" v-if="!notification.read">
          <Tooltip text="Mark as read">
            <Button
              variant="subtle"
              icon="lucide-check"
              @click.stop.prevent="markAsRead(notification.name)"
            />
          </Tooltip>
        </div>
      </ListRow>
    </List>

    <OfflineContentFallback
      v-else-if="loadFailure"
      class="mx-auto mt-6 max-w-2xl px-6"
      v-bind="loadFailure"
      @retry="activeList.reload()"
    />

    <EmptyStateBox
      v-else
      class="mx-4 sm:mx-3"
      icon="lucide-bell-check"
      :title="emptyStateTitle"
      :description="emptyStateDescription"
    />
  </div>
</template>
<script setup lang="ts">
import { computed, onScopeDispose, ref } from 'vue'
import { watchDebounced } from '@vueuse/core'
import type { RouteLocationRaw } from 'vue-router'
import {
  PageHeader,
  PageHeaderMobile,
  TabButtons,
  Tooltip,
  Breadcrumbs,
  dayjs,
  dayjsLocal,
  usePageMeta,
  useCall,
  useList,
  dialog,
} from 'frappe-ui'
import { List, ListRow, ListCell } from 'frappe-ui/list'
import EmptyStateBox from '@/components/EmptyStateBox.vue'
import LoadError from '@/components/LoadError.vue'
import ListRowSkeleton from '@/components/ListRowSkeleton.vue'
import LoadError from '@/components/LoadError.vue'
import OfflineContentFallback from '@/components/OfflineContentFallback.vue'
import ReactionFaceIcon from '@/components/ReactionFaceIcon.vue'
import ReactorAvatars from '@/components/ReactorAvatars.vue'
import UserAvatarWithHover from '@/components/UserAvatarWithHover.vue'
import { getCommunity } from '@/data/communities'
import { onRemoteNotificationChange, unreadNotifications } from '@/data/notifications'
import { getSpace } from '@/data/spaces'
import { useLoadFailure } from '@/data/loadFailure'
import { isOnline } from '@/data/online'
import { refuseOffline } from '@/data/offline/requests'
import NotificationFilters from '@/components/NotificationFilters.vue'
import NotificationListRow from '@/components/NotificationListRow.vue'
import { dayLabel, errorText } from '@/utils'
import {
  hasActiveNotificationFilters,
  notificationDateBounds,
  notificationFilters,
  notificationListFilters,
} from '@/data/notificationFilters'
import {
  type NotificationRow,
  notificationLocation,
  onRemoteNotificationChange,
  rememberNotificationRows,
  unreadNotifications,
} from '@/data/notifications'
import { useSessionUser } from '@/data/users'
import type { GPNotification } from '@/types/doctypes'
import { errorText, fullTimestamp, plainInstant, relativeTimestamp } from '@/utils'

type ActiveTab = 'Unread' | 'Read'

type NotificationRow = GPNotification

const activeTab = ref<ActiveTab>('Unread')
const sessionUser = useSessionUser()

const notificationFields: (keyof NotificationRow)[] = [
  'name',
  'from_user',
  'reacted_by',
  'message',
  'read',
  'type',
  // When the row last had news. The list is ordered by it and shows it.
  'modified',
  'comment',
  'discussion',
  'poll',
  'task',
  'project',
  'team',
]

const filtersChangedSinceLoad = ref(false)
watch(notificationFilters, () => (filtersChangedSinceLoad.value = true), { deep: true })

const FILTERS_FROM = 5
const readNotificationCount = useCall<number, { doctype: string; filters: string }>({
  url: '/api/v2/method/frappe.client.get_count',
  params: {
    doctype: 'GP Notification',
    filters: JSON.stringify({ to_user: sessionUser.name, read: 1 }),
  },
  cacheKey: ['Read Notification Count', sessionUser.name],
})
function hasEnoughForFilters(count: number | null | undefined) {
  return hasActiveNotificationFilters.value || (count ?? FILTERS_FROM) >= FILTERS_FROM
}
const showFilters = computed(() =>
  hasEnoughForFilters(
    activeTab.value === 'Unread' ? unreadNotifications.data : readNotificationCount.data,
  ),
)
const reserveFilters = computed(
  () =>
    hasEnoughForFilters(unreadNotifications.data) ||
    hasEnoughForFilters(readNotificationCount.data),
)

const unreadNotificationList = useNotificationList(0, 'Unread Notifications')
const readNotificationList = useNotificationList(1, 'Read Notifications')

// The rail badge and these lists read the same state, so they have to move together.
// Without this the badge would count a notification raised (or cleared from another tab)
// while this page is open, and the list beneath it would keep showing something else.
// `onRemoteNotificationChange` hands over only the events reporting a count this tab is not
// already showing, so its own writes — which reload these lists themselves — do not come
// back around as a second reload.
onScopeDispose(
  onRemoteNotificationChange(() => {
    unreadNotificationList.reload()
    readNotificationList.reload()
  }),
)

const loadedNotifications = computed<NotificationRow[]>(() => [
  ...(unreadNotificationList.data ?? []),
  ...(readNotificationList.data ?? []),
])

const discussionTitles = useLinkedTitles('GP Discussion', () =>
  linkedIds(loadedNotifications.value, 'discussion'),
)
const pollTitles = useLinkedTitles('GP Poll', () => linkedIds(loadedNotifications.value, 'poll'))
const taskTitles = useLinkedTitles('GP Task', () => linkedIds(loadedNotifications.value, 'task'))

const markAllAsRead = useCall({
  // `useCall` takes the URL verbatim (unlike the legacy `resources` API, it does not
  // expand a dotted method path), so a relative one would POST to /g/<method> — which
  // the SPA route answers with its own HTML, 200 and all, marking nothing read.
  url: '/api/v2/method/gameplan.api.mark_all_notifications_as_read',
  method: 'POST',
  immediate: false,
  onSuccess() {
    unreadNotifications.reload()
    unreadNotificationList.reload()
    readNotificationList.reload()
  },
})

const canMarkAllAsRead = computed(
  () => activeTab.value === 'Unread' && Boolean(unreadNotificationList.data?.length),
)

const tabOptions: { value: ActiveTab; label: ActiveTab }[] = [
  { value: 'Unread', label: 'Unread' },
  { value: 'Read', label: 'Read' },
]

const notifications = computed(() =>
  activeTab.value === 'Unread' ? unreadNotificationList.data : readNotificationList.data,
)

// Same guard as DiscussionList: without it the fetch's empty window renders the
// "You're caught up" box, which contradicts the unread badge that brought the user here.
// A cached list (`cacheKey`) fills `data` before the request settles, so the skeleton
// only shows on a genuinely cold load.
const skeletonRowCount = 3
const activeList = computed(() =>
  activeTab.value === 'Unread' ? unreadNotificationList : readNotificationList,
)
const isInitialLoading = computed(() => activeList.value.loading && !activeList.value.data?.length)
const loadFailure = useLoadFailure(activeList, 'notifications')

const emptyStateTitle = computed(() =>
  activeTab.value === 'Unread' ? "You're caught up" : 'No read notifications',
)

const emptyStateDescription = computed(() =>
  activeTab.value === 'Unread'
    ? 'New notifications will show up here.'
    : 'Notifications you have handled will collect here.',
)

function openNotification(notification: NotificationRow) {
  // Still navigate offline to whatever is cached; the read flag waits until the next visit.
  if (!notification.read && isOnline.value && notificationRoute(notification)) {
    markAsRead(notification.name)
  }
}

function markAsRead(name: string) {
  if (refuseOffline()) return
  // No `unreadNotificationList.reload()` here: `setValue` already re-runs its own list on
  // success. Asking for it twice aborted the first request, which left the abort error
  // parked in the list's `error` ref.
  unreadNotificationList.setValue.submit({ name, read: 1 }).then(() => {
    // The badge reload is what makes the echo of this write recognisable: once it lands,
    // the badge holds the same count the echo reports and the echo is dropped.
    unreadNotifications.reload()
    readNotificationList.reload()
  })
}

function notificationRoute(notification: NotificationRow): RouteLocationRaw | null {
  if (notification.discussion) {
    return {
      name: 'Discussion',
      params: {
        communityId: notification.team,
        spaceId: notification.project,
        postId: notification.discussion,
      },
      query: notification.poll
        ? { poll: notification.poll }
        : notification.comment
          ? { comment: notification.comment }
          : undefined,
    }
  }
  if (notification.task) {
    return {
      name: 'SpaceTask',
      params: {
        communityId: notification.team,
        spaceId: notification.project,
        taskId: notification.task,
      },
      query: notification.comment ? { comment: notification.comment } : undefined,
    }
  }
  return null
}

function notificationIcon(notification: NotificationRow) {
  if (notification.type === 'Rich Quote') return 'lucide-text-quote'
  return 'lucide-at-sign'
}

function notificationTargetTitle(notification: NotificationRow) {
  if (notification.poll) return pollTitles.value.get(String(notification.poll))
  if (notification.discussion) return discussionTitles.value.get(String(notification.discussion))
  if (notification.task) return taskTitles.value.get(String(notification.task))
  return null
}

function notificationLocation(notification: NotificationRow) {
  const community = notification.team ? getCommunity(notification.team)?.title : null
  const space = notification.project ? getSpace(notification.project)?.title : null
  return [community, space].filter(Boolean).join(' / ')
}

function linkedIds(notifications: NotificationRow[], field: 'discussion' | 'poll' | 'task') {
  // Sorted because order is meaningless to an `in` filter but not to `useList`, which
  // refetches whenever the request URL changes. Marking a notification read reorders the
  // list without changing which documents it points at; sorting keeps that a no-op.
  return [...new Set(notifications.map((row) => row[field]).filter(Boolean))].map(String).sort()
}

/**
 * Titles of the discussions, polls, and tasks the notifications point at.
 *
 * These used to be joined into the notification query itself
 * (`discussion.title as discussion_title`), which silently emptied the whole
 * list: frappe's list API LEFT JOINs the linked doctype but puts that doctype's
 * permission condition in the outer WHERE (`LinkTableField.apply_join` in
 * frappe/database/query.py), so a row whose link is NULL fails the condition and
 * disappears. Asking for multiple nullable linked titles therefore dropped
 * valid rows. This is fixed on upstream `develop` and `version-16-hotfix`, but
 * not `version-16`; keep the separate queries until the hotfix merges forward
 * and this bench moves to a frappe version that carries it.
 */
function useLinkedTitles(doctype: 'GP Discussion' | 'GP Poll' | 'GP Task', ids: () => string[]) {
  // `queryIds` only ever holds a settled, non-empty id set, and that is what the lookup is
  // keyed on. The unread and read lists resolve a beat apart, so the ids arrive in more than
  // one step: fetching on each step fired a query for the empty set on mount and then a
  // second query that aborted the first, and `useList` reports an aborted fetch as an error.
  const queryIds = ref<string[]>([])
  watchDebounced(
    computed(ids),
    (settledIds) => {
      if (settledIds.length) queryIds.value = settledIds
    },
    { debounce: 150 },
  )

  const list = useList<{ name: string; title: string }>({
    doctype,
    fields: ['name', 'title'],
    filters: () => ({ name: ['in', queryIds.value] }),
    limit: 100,
    // Nothing to look up until the notifications land; the first id set starts the request,
    // and an id set that repeats leaves the request URL unchanged, so it does not refetch.
    immediate: false,
  })
  return computed(() => new Map((list.data ?? []).map((doc) => [String(doc.name), doc.title])))
}

function shortTimestamp(timestamp: string) {
  const time = dayjsLocal(timestamp)
  const instant = plainInstant(time)
  const now = dayjs()
  const minutes = now.diff(instant, 'minute')
  if (minutes < 1) return 'now'
  if (minutes < 60) return `${minutes}m`

  const hours = now.diff(instant, 'hour')
  if (hours < 24) return `${hours}h`

  const days = now.diff(instant, 'day')
  if (days < 7) return `${days}d`
  if (days < 365) return time.format('D MMM')
  return time.format('D MMM YY')
}

function showAvatar(notification: NotificationRow) {
  return Boolean(notification.from_user && notification.type !== 'Reaction')
}

/** The people who reacted, newest first. The list API returns the JSON field as text. */
function reactors(notification: NotificationRow): string[] {
  const stored: unknown = notification.reacted_by
  const value: unknown = typeof stored === 'string' && stored ? JSON.parse(stored) : stored
  if (!Array.isArray(value)) return []
  return value.filter((user): user is string => typeof user === 'string')
}

function confirmMarkAllAsRead() {
  // The badge count, not the list: the list stops at 100 rows.
  const count = Math.max(unreadNotifications.data ?? 0, unreadNotificationList.data?.length ?? 0)
  dialog.confirm({
    title: 'Mark all as read?',
    message: `${
      count === 1 ? 'The unread notification' : `All ${count} unread notifications`
    } will move to Read.`,
    confirmLabel: 'Mark all as read',
    onConfirm: async () => {
      await markAllAsRead.submit()
    },
  })
}

function useNotificationList(read: 0 | 1, cacheKey: string) {
  return useList<NotificationRow>({
    doctype: 'GP Notification',
    filters: () => ({ to_user: sessionUser.name, read }),
    fields: notificationFields,
    // `modified desc`, not `creation desc`: a reaction notification is a single row that
    // gets re-lit in place, and `modified` is the time of its newest reaction.
    orderBy: 'modified desc',
    // The page has no pagination control, so the window has to be wide enough to hold a
    // realistic backlog. `useList.reload()` refetches at the current offset and appends,
    // which makes a "load more" button unsafe on a list that mark-as-read reloads.
    limit: 100,
    cacheKey,
  })
}

unreadNotifications.reload()
usePageMeta(() => ({ title: 'Notifications' }))
</script>
