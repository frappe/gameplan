import { useCall } from 'frappe-ui'
import { useDebounceFn } from '@vueuse/core'
import { onSocketEvent, onSocketReconnect, runEach } from '@/socket'
import { isAnonymousVisitor } from '@/utils/publicAccess'
import { onReconnect } from './online'
import type { RouteLocationRaw } from 'vue-router'
import type { NotificationChange } from '@/socket'
import type { GPNotification } from '@/types/doctypes'
import type { BadgeTier } from './badges'
import { getCommunity } from './communities'
import { getSpace } from './spaces'

export let unreadNotifications = useCall({
  cacheKey: 'Unread Notifications Count',
  url: '/api/v2/method/gameplan.api.unread_notifications',
  initialData: 0,
  immediate: !isAnonymousVisitor(),
})

// Shared store: refresh the badge on reconnect even if its last load succeeded.
onReconnect(() => unreadNotifications.loading || unreadNotifications.reload())

const listeners = new Set<() => void>()

/**
 * Run `handler` when this user's unread notifications changed into something this tab is
 * not already showing — a new notification, or one read or cleared elsewhere. Returns an
 * unsubscribe function.
 *
 * The backend signals this user on every change, from any tab or device, this one
 * included. An event this tab caused is pure duplication: the tab has already reloaded
 * itself, so acting on the echo doubles the requests per click and aborts the reload still
 * in flight, which frappe-ui's fetch wrapper reports as an AbortError.
 *
 * The echo is told apart by *what it reports*, not by when it arrives: the event carries
 * the user's current unread count (see gameplan/realtime.py), and an event naming the
 * count the badge already shows says nothing this tab does not know. A clock cannot decide
 * this — clicking a notification marks it read here and, one navigation later, has
 * `track_visit` clear the rest of that thread on the server, so a window wide enough to
 * cover the echo swallowed that real change and left the badge too high.
 *
 * Losing an event whose count matches by coincidence — one notification read elsewhere
 * while another arrives — is the whole cost, and it leaves the badge correct and only the
 * open list stale until the next change.
 */
export function onRemoteNotificationChange(handler: () => void) {
  listeners.add(handler)
  return () => {
    listeners.delete(handler)
  }
}

const refreshNotifications = useDebounceFn(() => {
  if (isAnonymousVisitor()) return
  // Reloaded rather than taken from the event: `data` is a computed inside useCall, and a
  // single fetched count keeps the badge and the lists reading the same server state.
  unreadNotifications.reload()
  runEach(listeners, 'Notification change listener')
}, 500)

// Filter before debouncing so an ordinary echo cannot discard a forced moderation refresh.
onSocketEvent('gameplan:notification_count_changed', ({ count, force_refresh }) => {
  if (isAnonymousVisitor() || (!force_refresh && count === unreadNotifications.data)) return
  refreshNotifications()
})
function rowIsNews(notification: NotificationChange | null) {
  if (!notification) return false
  const seen = lastSeen.get(notification.name)
  return !seen || seen.event_count !== notification.event_count || seen.read !== notification.read
}

// One subscription, so every listener acts on the same set of events. Deciding per listener
// would race: whichever ran first would reload the badge and change the answer for the rest.
onSocketEvent(
  'gameplan:notification_changed',
  useDebounceFn(({ count, notification }) => {
    if (isAnonymousVisitor()) return
    const countMoved = count !== unreadNotifications.data
    if (!countMoved && !rowIsNews(notification)) return
    // Reloaded rather than taken from the event: `data` is a computed inside useCall, and a
    // single fetched count keeps the badge and the lists reading the same server state.
    if (countMoved) unreadNotifications.reload()
    for (const handler of [...listeners]) {
      try {
        handler()
      } catch (error) {
        // One bad listener must not skip the rest.
        console.error('Notification change listener failed', error)
      }
    }
  }, 500),
)

export type NotificationRow = Pick<
  GPNotification,
  | 'name'
  | 'type'
  | 'message'
  | 'from_user'
  | 'discussion'
  | 'comment'
  | 'poll'
  | 'task'
  | 'project'
  | 'team'
  | 'read'
  | 'event_count'
  | 'reacted_by'
  | 'badge'
> & {
  last_event_at: string
  /** Added by the server to Badge rows, for the medallion. */
  badge_family?: string
  badge_tier?: BadgeTier
  badge_title?: string
}

export function notificationRoute(
  notification: Omit<NotificationRow, 'read' | 'last_event_at' | 'message' | 'event_count'>,
): RouteLocationRaw | null {
  if (notification.type === 'Trust Level') return { name: 'MySubmissions' }
  if (notification.type === 'Badge') return { name: 'Badges' }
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
  if (notification.project && notification.team) {
    return {
      name: 'Space',
      params: { communityId: notification.team, spaceId: notification.project },
    }
  }
  if (notification.team) {
    return { name: 'Discussions', params: { communityId: notification.team } }
  }
  return null
}

export function notificationIcon(notification: { type?: string }) {
  if (notification.type === 'Rich Quote') return 'lucide-text-quote'
  if (notification.type === 'Comment') return 'lucide-message-circle'
  if (notification.type === 'New Discussion') return 'lucide-message-square-plus'
  if (notification.type === 'Added') return 'lucide-user-plus'
  if (notification.type === 'Moved') return 'lucide-corner-up-right'
  if (notification.type === 'Poll Vote') return 'lucide-bar-chart-2'
  if (notification.type === 'Trust Level') return 'lucide-award'
  if (notification.type === 'Moderation') return 'lucide-shield'
  if (notification.type === 'Badge') return 'lucide-medal'
  return 'lucide-at-sign'
}

export function notificationLocation(notification: {
  team?: string | null
  project?: string | number | null
}) {
  const community = notification.team ? getCommunity(notification.team)?.title : null
  const space = notification.project ? getSpace(String(notification.project))?.title : null
  return [community, space].filter(Boolean).join(' / ')
}

// Open lists catch up after reconnect when the unread count changed while disconnected.
onSocketReconnect(async () => {
  if (isAnonymousVisitor()) return
  const countBefore = unreadNotifications.data
  await unreadNotifications.reload()
  if (unreadNotifications.data !== countBefore) runEach(listeners, 'Notification change listener')
})
