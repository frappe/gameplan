import {
  createRouter,
  createWebHistory,
  loadRouteLocation,
  type RouteLocationNormalized,
  type RouteLocationRaw,
  type RouteRecordRaw,
} from 'vue-router'
import { until } from '@vueuse/core'
import { call } from 'frappe-ui'
import { session } from './data/session'
import { isSessionUserSettled, sessionUserInfo, useSessionUser, usersReady } from './data/users'
import { isGlobalAdmin } from './utils/permissions'
import { communities, getCommunity } from './data/communities'
import { spaces, getSpace, fetchSpace } from './data/spaces'
import type { Space } from './data/spaces'
import { communityState } from './data/communityState'
import { isFeedType, type FeedType } from './data/discussionFeeds'
import { currentShowAllDiscussions } from './data/sidebarPreferences'
import { tasksAndPagesEnabled } from './data/tasksAndPages'
import { settingsBackgroundPath } from './components/Settings'
import { isAnonymousVisitor, loginUrl, publicAccessEnabled } from './utils/publicAccess'
import {
  isLeavingOverlay,
  isSettingsRoute,
  leaveOverlayFor,
  recordOverlayBase,
  resolveOverlayBase,
} from './components/Settings/overlayHistory'
import { shellScrollContainer } from 'frappe-ui'
import { isNetworkError } from './data/offline/requests'
import { isOnline } from './data/online'
import { navigationTarget } from './utils/navigationTarget'
import { siteSettings } from './data/siteSettings'

declare const __FRONTEND_ROUTE__: string

type ResourceLike = {
  isFinished?: boolean
  data?: unknown
  error?: unknown
  cacheLoaded?: Promise<unknown>
}

type RouteParamValue = string | string[]
type ContentRouteDescriptor = {
  doctype: 'GP Discussion' | 'GP Page' | 'GP Task'
  documentParam: 'postId' | 'pageId' | 'taskId'
  routeName: 'Discussion' | 'SpacePage' | 'SpaceTask'
  slugParam?: 'slug'
}
type ProjectContentDoc = {
  name: string
  project?: string
  slug?: string
}

const projectContentDocRequests = new Map<string, Promise<ProjectContentDoc | null | undefined>>()

// Redirect-style guards still need a component record so Vue Router matches them consistently.
const RouteGuard = { render: () => null }

function routeParam(value: RouteParamValue): string {
  return Array.isArray(value) ? (value[0] ?? '') : value
}

function optionalRouteParam(value: RouteParamValue | undefined): string | undefined {
  if (!value) return undefined

  const resolvedValue = routeParam(value)
  return resolvedValue || undefined
}

/** A space's Pages and Tasks lists open only while GP Settings switches them on. */
function requireTasksAndPages(to: RouteLocationNormalized): RouteLocationRaw | undefined {
  if (tasksAndPagesEnabled.value) return
  const { communityId, spaceId } = to.params
  return { name: 'SpaceDiscussions', params: { communityId, spaceId }, replace: true }
}

function redirectOldSpacesRoute(to: RouteLocationNormalized): RouteLocationRaw {
  const queryTeamId = to.query.teamId
  const communityId = Array.isArray(queryTeamId) ? queryTeamId[0] : queryTeamId

  if (typeof communityId === 'string' && communityId) {
    return { name: 'Discussions', params: { communityId }, query: {} }
  }

  return getHomeRoute()
}

/**
 * `/:teamId` is the legacy single-segment community URL. It matches anything, so a stale
 * link such as `/g/teams` (the app lived at `/teams` before it moved to `/g`) used to be
 * read as a community id and land on the 404 page. Only redirect when the community really
 * exists; send everything else home.
 */
async function redirectLegacyTeamRoute(to: RouteLocationNormalized): Promise<RouteLocationRaw> {
  await ensureCommunityDataLoaded()

  const communityId = routeParam(to.params.teamId)
  if (!communityId || !getCommunity(communityId)) {
    return getHomeRoute()
  }

  return { name: 'Discussions', params: { communityId } }
}

/**
 * With the All Discussions preference off, `/discussions` stays a compatibility entry
 * point that opens the same feed in the current community.
 */
async function redirectToCommunityFeed(feedType: FeedType): Promise<RouteLocationRaw> {
  await ensureCommunityDataLoaded()

  if (!communityState.id) {
    return getHomeRoute()
  }

  if (feedType === 'recent') {
    return { name: 'Discussions', params: { communityId: communityState.id } }
  }

  return { name: 'DiscussionsTab', params: { communityId: communityState.id, feedType } }
}

const routes: RouteRecordRaw[] = [
  {
    path: '/',
    alias: '',
    component: () => import('@/pages/Teams.vue'),
    meta: { public: true },
    async beforeEnter() {
      await ensureCommunityDataLoaded()
      if (!isAnonymousVisitor()) return getHomeRoute()
    },
  },
  {
    path: '/home',
    name: 'Home',
    component: () => import('@/pages/MobileHome.vue'),
    meta: { prefetch: true },
    async beforeEnter() {
      await ensureCommunityDataLoaded()

      if (isMobileViewport() && communityState.id) {
        return
      }

      return getDesktopHomeRoute()
    },
  },
  {
    path: '/community',
    component: RouteGuard,
    async beforeEnter() {
      await ensureCommunityDataLoaded()
      return getHomeRoute()
    },
  },
  {
    path: '/community/:communityId/moderation',
    name: 'CommunityModeration',
    redirect: (to) => ({
      name: 'Moderation',
      query: { ...to.query, community: routeParam(to.params.communityId) },
    }),
  },
  {
    path: '/moderation',
    name: 'Moderation',
    component: () => import('@/pages/Moderation.vue'),
    beforeEnter: (to) =>
      to.query.scope !== 'site' || {
        name: 'AdminSettings',
        query: {
          tab:
            { 'posting-limits': 'posting', 'trust-levels': 'trust-levels' }[String(to.query.tab)] ||
            'account-restrictions',
        },
      },
  },
  {
    path: '/admin-settings',
    name: 'AdminSettings',
    component: () => import('@/pages/AdminSettings.vue'),
    beforeEnter: () => isGlobalAdmin(useSessionUser()) || { name: 'NotFound' },
  },
  {
    path: '/community/:communityId',
    redirect: (to) => ({
      name: 'Discussions',
      params: { communityId: routeParam(to.params.communityId) },
    }),
  },
  {
    // Legacy path: the community menu is now a bottom sheet on the discussions header.
    path: '/community/:communityId/menu',
    redirect: (to) => ({
      name: 'Discussions',
      params: { communityId: routeParam(to.params.communityId) },
    }),
  },
  {
    name: 'Discussions',
    path: '/community/:communityId/discussions',
    component: () => import('@/pages/Discussions.vue'),
    props: true,
    // Signed-out visitors get a read-only community forum here. The resolver still
    // requires the community to be in the public list, and its feed is restricted to
    // Anonymous spaces by the server.
    meta: { communityScope: true, public: true, prefetch: true },
  },
  {
    name: 'DiscussionsTab',
    path: '/community/:communityId/discussions/:feedType',
    component: () => import('@/pages/Discussions.vue'),
    props: true,
    meta: { communityScope: true },
    beforeEnter(to) {
      const feedType = routeParam(to.params.feedType)

      if (feedType === 'bookmarks') {
        return { name: 'Bookmarks' }
      }

      if (isFeedType(feedType)) {
        return
      }

      return {
        name: 'DiscussionsTab',
        params: { communityId: routeParam(to.params.communityId), feedType: 'recent' },
        replace: true,
      }
    },
  },
  {
    name: 'AllDiscussions',
    path: '/discussions',
    component: () => import('@/pages/AllDiscussions.vue'),
    meta: { prefetch: true },
    async beforeEnter() {
      if (currentShowAllDiscussions.value) return
      return redirectToCommunityFeed('recent')
    },
  },
  {
    name: 'AllDiscussionsTab',
    path: '/discussions/:feedType',
    component: () => import('@/pages/AllDiscussions.vue'),
    props: true,
    async beforeEnter(to) {
      const feedType = routeParam(to.params.feedType)
      if (feedType === 'bookmarks') {
        return { name: 'Bookmarks' }
      }

      const validFeedType = isFeedType(feedType) ? feedType : 'recent'
      if (!currentShowAllDiscussions.value) {
        return redirectToCommunityFeed(validFeedType)
      }

      if (validFeedType === 'recent') {
        return { name: 'AllDiscussions', replace: true }
      }
    },
  },
  {
    name: 'Bookmarks',
    path: '/bookmarks',
    component: () => import('@/pages/Bookmarks.vue'),
    meta: { prefetch: true },
  },
  {
    name: 'Badges',
    path: '/badges',
    component: () => import('@/pages/Badges.vue'),
  },
  {
    name: 'Badge',
    path: '/badges/:badgeId',
    component: () => import('@/pages/Badge.vue'),
    props: true,
    // Who holds a badge is for admins.
    beforeEnter: () => isGlobalAdmin(useSessionUser()) || { name: 'Badges' },
  },
  {
    name: 'MySubmissions',
    path: '/submissions',
    component: () => import('@/pages/MySubmissions.vue'),
  },
  {
    name: 'Drafts',
    path: '/drafts',
    component: () => import('@/pages/Drafts.vue'),
    meta: { prefetch: true },
  },
  {
    name: 'MyTasks',
    path: '/tasks',
    component: () => import('@/pages/MyTasks.vue'),
  },
  {
    name: 'Task',
    path: '/task/:taskId',
    component: () => import('@/pages/Task.vue'),
    props: true,
  },
  {
    name: 'MyPages',
    path: '/pages',
    component: () => import('@/pages/MyPages.vue'),
  },
  {
    name: 'Page',
    path: '/page/:pageId/:slug?',
    component: () => import('@/pages/Page.vue'),
    props: true,
    meta: { hideMobileNav: true },
  },
  {
    path: '/people',
    name: 'People',
    component: () => import('@/pages/People.vue'),
    meta: { prefetch: true },
  },
  {
    path: '/search',
    name: 'Search',
    component: () => import('@/pages/Search.vue'),
    meta: { public: true, prefetch: true },
    beforeEnter: () => siteSettings.search_enabled || { name: 'NotFound' },
  },
  {
    path: '/onboarding',
    name: 'Onboarding',
    component: () => import('@/pages/Onboarding.vue'),
    async beforeEnter() {
      await ensureCommunityDataLoaded()

      if (hasAnyData()) {
        return getHomeRoute()
      }
    },
  },
  {
    path: '/no-communities',
    name: 'NoCommunities',
    component: () => import('@/pages/NoCommunities.vue'),
  },
  {
    // gameplan.api.accept_invitation sends dead invitation links here.
    path: '/invitation-invalid',
    name: 'InvitationInvalid',
    component: () => import('@/pages/InvitationInvalid.vue'),
    meta: { public: true },
  },
  {
    path: '/guidelines',
    name: 'Guidelines',
    component: () => import('@/pages/Guidelines.vue'),
    meta: { public: true },
  },
  {
    path: '/404',
    name: 'NotFound',
    component: () => import('@/pages/NotFound.vue'),
    meta: { communitySidebar: true },
  },
  {
    path: '/offline-unavailable',
    name: 'OfflineUnavailable',
    component: () => import('@/pages/OfflineUnavailable.vue'),
  },
  {
    path: '/list',
    name: 'Teams',
    component: () => import('@/pages/Teams.vue'),
  },
  {
    path: '/spaces',
    redirect: redirectOldSpacesRoute,
  },
  {
    name: 'Space',
    path: '/community/:communityId/space/:spaceId',
    component: () => import('@/pages/Space.vue'),
    redirect: { name: 'SpaceDiscussions' },
    props: true,
    meta: { communityScope: true, public: true, prefetch: true },
    children: [
      {
        name: 'SpaceDiscussions',
        path: 'discussions',
        component: () => import('@/pages/SpaceDiscussions.vue'),
        props: true,
        meta: { communityScope: true, public: true, prefetch: true },
      },
      {
        name: 'SpaceDiscussionsTab',
        path: 'discussions/:feedType',
        component: () => import('@/pages/SpaceDiscussions.vue'),
        props: true,
        meta: { communityScope: true },
        beforeEnter(to) {
          if (isFeedType(routeParam(to.params.feedType))) return
          const { communityId, spaceId } = to.params
          return { name: 'SpaceDiscussions', params: { communityId, spaceId }, replace: true }
        },
      },
      // Pages and Tasks are deprecated. Their tabs show only while GP Settings switches
      // them on. Otherwise these lists, and old links to them, land on the space's
      // discussions. A single page or task still opens at its own URL either way.
      {
        name: 'SpacePages',
        path: 'pages',
        component: () => import('@/pages/SpacePages.vue'),
        props: true,
        meta: { communityScope: true },
        beforeEnter: requireTasksAndPages,
      },
      {
        name: 'SpacePage',
        path: 'pages/:pageId/:slug?',
        component: () => import('@/pages/Page.vue'),
        props: true,
        meta: { hideHeader: true, communityScope: true, hideMobileNav: true },
      },
      {
        name: 'SpaceTasks',
        path: 'tasks',
        component: () => import('@/pages/SpaceTasks.vue'),
        props: true,
        meta: { communityScope: true },
        beforeEnter: requireTasksAndPages,
      },
      {
        name: 'SpaceTask',
        path: 'tasks/:taskId',
        component: () => import('@/pages/Task.vue'),
        props: true,
        meta: { hideHeader: true, communityScope: true },
      },
    ],
  },
  {
    name: 'Discussion',
    path: '/community/:communityId/space/:spaceId/discussion/:postId/:slug?',
    component: () => import('@/pages/SpaceDiscussion.vue'),
    props: true,
    meta: { communityScope: true, hideMobileNav: true, public: true, prefetch: 'last' },
  },
  {
    name: 'NewDiscussion',
    path: '/community/:communityId/new-discussion',
    component: () => import('@/pages/NewDiscussion/NewDiscussion.vue'),
    meta: { communityScope: true, hideMobileNav: true },
  },
  {
    name: 'LegacyNewDiscussion',
    path: '/new-discussion',
    component: () => import('@/pages/NewDiscussion/NewDiscussion.vue'),
    meta: { hideMobileNav: true },
  },
  {
    name: 'NewSpace',
    path: '/community/:communityId/new-space',
    component: () => import('@/pages/NewSpace.vue'),
    props: true,
    meta: { communityScope: true },
  },
  {
    path: '/people/:personId',
    name: 'PersonProfile',
    component: () => import('@/pages/PersonProfile.vue'),
    meta: { prefetch: true },
    props: true,
    beforeEnter(to) {
      if (to.name === 'PersonProfile') {
        return { name: 'PersonProfileProfile', params: to.params }
      }
    },
    children: [
      {
        name: 'PersonProfileProfile',
        path: '',
        component: () => import('@/pages/PersonProfileProfile.vue'),
        meta: { prefetch: true },
      },
      {
        // The About tab is now a card in the profile grid.
        path: 'about',
        redirect: (to) => ({ name: 'PersonProfileProfile', params: to.params }),
      },
      {
        name: 'PersonProfilePosts',
        path: 'posts',
        component: () => import('@/pages/PersonProfilePosts.vue'),
      },
      {
        name: 'PersonProfileReplies',
        path: 'replies',
        component: () => import('@/pages/PersonProfileReplies.vue'),
      },
      {
        name: 'PersonProfileBadges',
        path: 'badges',
        component: () => import('@/pages/PersonProfileBadges.vue'),
      },
      {
        name: 'PersonProfileBookmarks',
        path: 'bookmarks',
        redirect: { name: 'Bookmarks' },
      },
    ],
  },
  {
    path: '/profile/customize',
    name: 'ProfileCustomize',
    component: () => import('@/pages/ProfileCustomize.vue'),
  },
  {
    path: '/notifications',
    name: 'Notifications',
    component: () => import('@/pages/Notifications.vue'),
    meta: { prefetch: true },
  },
  {
    path: '/messages',
    name: 'Messages',
    component: () => import('@/pages/Messages.vue'),
  },
  {
    path: '/messages/:conversationId',
    name: 'Conversation',
    component: () => import('@/pages/Messages.vue'),
    props: true,
    meta: { hideMobileNav: true },
  },
  {
    // On desktop settings is an overlay: the URL changes to /settings/:tab but the
    // dialog renders above whatever page it was opened from (see
    // settingsBackgroundPath + the beforeEach short-circuit below), and SettingsPage
    // never mounts because App.vue swaps the router-view to the background page.
    // On phones there is no dialog — these routes render SettingsPage as an ordinary
    // full-screen page.
    path: '/settings',
    meta: { settingsOverlay: true },
    redirect: { name: 'SettingsTab', params: { tab: 'profile' } },
    children: [
      {
        // Nested route for a single community's spaces/members inside the
        // Communities tab, so it gets its own URL and "back" returns to the
        // communities list. `:view` defaults to spaces when omitted.
        path: 'communities/:communityId/:view(spaces|members)?',
        name: 'SettingsCommunity',
        component: () => import('@/pages/SettingsPage.vue'),
        meta: { settingsOverlay: true },
      },
      {
        path: 'users',
        redirect: { name: 'AdminSettings', query: { tab: 'users' } },
      },
      {
        path: ':tab',
        name: 'SettingsTab',
        component: () => import('@/pages/SettingsPage.vue'),
        meta: { settingsOverlay: true },
      },
    ],
  },
  {
    path: '/more',
    name: 'More',
    component: () => import('@/pages/MoreMenu.vue'),
    meta: { prefetch: true },
  },
  {
    // Mobile's way into the offline settings (desktop has them in Settings > Preferences).
    path: '/offline',
    name: 'OfflineSettings',
    component: () => import('@/pages/OfflineSettingsPage.vue'),
  },
  // Keep old shared space links working while moving canonical URLs under `/community/:communityId/...`.
  {
    path: '/space/:spaceId',
    component: RouteGuard,
    meta: { public: true },
    async beforeEnter(to) {
      const space = await findSpace(routeParam(to.params.spaceId))

      if (!space?.team) {
        return { name: 'NotFound' }
      }

      return {
        name: 'Space',
        params: {
          communityId: space.team,
          spaceId: space.name,
        },
      }
    },
  },
  {
    path: '/space/:spaceId/discussions',
    component: RouteGuard,
    meta: { public: true },
    async beforeEnter(to) {
      const space = await findSpace(routeParam(to.params.spaceId))

      if (!space?.team) {
        return { name: 'NotFound' }
      }

      return {
        name: 'SpaceDiscussions',
        params: {
          communityId: space.team,
          spaceId: space.name,
        },
      }
    },
  },
  {
    path: '/space/:spaceId/pages',
    component: RouteGuard,
    async beforeEnter(to) {
      const space = await findSpace(routeParam(to.params.spaceId))

      if (!space?.team) {
        return { name: 'NotFound' }
      }

      return {
        name: 'SpacePages',
        params: {
          communityId: space.team,
          spaceId: space.name,
        },
        hash: to.hash,
      }
    },
  },
  {
    path: '/space/:spaceId/pages/:pageId/:slug?',
    component: RouteGuard,
    async beforeEnter(to) {
      const space = await findSpace(routeParam(to.params.spaceId))

      if (!space?.team) {
        return { name: 'NotFound' }
      }

      return {
        name: 'SpacePage',
        params: {
          communityId: space.team,
          spaceId: space.name,
          pageId: routeParam(to.params.pageId),
          slug: optionalRouteParam(to.params.slug),
        },
        query: to.query,
        hash: to.hash,
      }
    },
  },
  {
    path: '/space/:spaceId/tasks',
    component: RouteGuard,
    async beforeEnter(to) {
      const space = await findSpace(routeParam(to.params.spaceId))

      if (!space?.team) {
        return { name: 'NotFound' }
      }

      return {
        name: 'SpaceTasks',
        params: {
          communityId: space.team,
          spaceId: space.name,
        },
      }
    },
  },
  {
    path: '/space/:spaceId/tasks/:taskId',
    component: RouteGuard,
    async beforeEnter(to) {
      const space = await findSpace(routeParam(to.params.spaceId))

      if (!space?.team) {
        return { name: 'NotFound' }
      }

      return {
        name: 'SpaceTask',
        params: {
          communityId: space.team,
          spaceId: space.name,
          taskId: routeParam(to.params.taskId),
        },
        query: to.query,
      }
    },
  },
  {
    path: '/space/:spaceId/discussion/:postId/:slug?',
    component: RouteGuard,
    meta: { public: true },
    async beforeEnter(to) {
      const space = await findSpace(routeParam(to.params.spaceId))

      if (!space?.team) {
        return { name: 'NotFound' }
      }

      return {
        name: 'Discussion',
        params: {
          communityId: space.team,
          spaceId: space.name,
          postId: routeParam(to.params.postId),
          slug: optionalRouteParam(to.params.slug),
        },
        query: to.query,
        hash: to.hash,
      }
    },
  },
  {
    path: '/:teamId',
    name: 'TeamLayout',
    redirect: (to) => ({ name: 'Team', params: { teamId: routeParam(to.params.teamId) } }),
    props: true,
    children: [
      {
        name: 'Team',
        path: '',
        component: RouteGuard,
        props: true,
        beforeEnter: redirectLegacyTeamRoute,
      },
      {
        name: 'TeamDiscussions',
        path: 'discussions',
        component: RouteGuard,
        beforeEnter: redirectLegacyTeamRoute,
      },
      {
        name: 'ProjectLayout',
        path: 'projects/:projectId',
        props: true,
        redirect: { name: 'Project' },
        children: [
          {
            name: 'Project',
            path: '',
            redirect: { name: 'ProjectOverview' },
            props: true,
            children: [
              {
                name: 'ProjectOverview',
                path: '',
                redirect: (to) => ({
                  name: 'Space',
                  params: {
                    communityId: routeParam(to.params.teamId),
                    spaceId: routeParam(to.params.projectId),
                  },
                }),
              },
              {
                name: 'ProjectDiscussions',
                path: 'discussions',
                redirect: (to) => ({
                  name: 'SpaceDiscussions',
                  params: {
                    communityId: routeParam(to.params.teamId),
                    spaceId: routeParam(to.params.projectId),
                  },
                }),
              },
              {
                name: 'ProjectDiscussion',
                path: 'discussion/:postId/:slug?',
                redirect: (to) => ({
                  name: 'Discussion',
                  params: {
                    communityId: routeParam(to.params.teamId),
                    spaceId: routeParam(to.params.projectId),
                    postId: routeParam(to.params.postId),
                    slug: optionalRouteParam(to.params.slug),
                  },
                  query: to.query,
                  hash: to.hash,
                }),
              },
              {
                name: 'ProjectDiscussionNew',
                path: 'discussions/new',
                redirect: (to) => ({
                  name: 'NewDiscussion',
                  params: {
                    communityId: routeParam(to.params.teamId),
                  },
                  query: {
                    ...to.query,
                    spaceId: routeParam(to.params.projectId),
                  },
                }),
              },
              {
                name: 'ProjectTasks',
                path: 'tasks',
                redirect: (to) => ({
                  name: 'SpaceTasks',
                  params: {
                    communityId: routeParam(to.params.teamId),
                    spaceId: routeParam(to.params.projectId),
                  },
                }),
              },
              {
                name: 'ProjectTaskDetail',
                path: 'task/:taskId',
                meta: { fullWidth: true },
                redirect: (to) => ({
                  name: 'SpaceTask',
                  params: {
                    communityId: routeParam(to.params.teamId),
                    spaceId: routeParam(to.params.projectId),
                    taskId: routeParam(to.params.taskId),
                  },
                  query: to.query,
                }),
              },
              {
                name: 'ProjectPages',
                path: 'pages',
                redirect: (to) => ({
                  name: 'SpacePages',
                  params: {
                    communityId: routeParam(to.params.teamId),
                    spaceId: routeParam(to.params.projectId),
                  },
                  hash: to.hash,
                }),
              },
              {
                name: 'ProjectPage',
                path: 'pages/:pageId/:slug?',
                meta: { fullWidth: true, hideHeader: true },
                redirect: (to) => ({
                  name: 'SpacePage',
                  params: {
                    communityId: routeParam(to.params.teamId),
                    spaceId: routeParam(to.params.projectId),
                    pageId: routeParam(to.params.pageId),
                    slug: optionalRouteParam(to.params.slug),
                  },
                  query: to.query,
                  hash: to.hash,
                }),
              },
            ],
          },
        ],
      },
    ],
  },
  {
    path: '/:pathMatch(.*)*',
    redirect: { name: 'NotFound' },
  },
]

const router = createRouter({
  history: createWebHistory(__FRONTEND_ROUTE__ + '/'),
  routes,
})

const scrollPositions: Record<string, number> = {}

function saveAndRestoreScrollPosition(to: RouteLocationNormalized, from: RouteLocationNormalized) {
  let scrollContainer = shellScrollContainer.value
  if (scrollContainer) {
    scrollPositions[from.path] = scrollContainer.scrollTop
  }
  if (scrollPositions[to.path] !== undefined && to.path !== from.path) {
    setTimeout(() => {
      shellScrollContainer.value?.scrollTo({ top: scrollPositions[to.path] })
    }, 0)
  }
}

// Browsers cache a failed dynamic import for the life of the page and never re-fetch it, so a
// route or component chunk that failed to download while offline keeps failing after the network
// returns. Only a real page load clears that, so once online, navigate for real instead.
// `vite:preloadError` fires for every lazy chunk (routes and defineAsyncComponent alike).
let chunkLoadFailed = false
window.addEventListener('vite:preloadError', () => {
  chunkLoadFailed = true
})

// Once per link: a chunk the server keeps refusing would otherwise reload the page forever.
const RELOADED_KEY = 'gameplan:reloaded-for-chunk'

/** Loads `to` for real; false when that was already tried for this link. */
function loadPage(to: RouteLocationNormalized) {
  const href = router.resolve(to.fullPath).href
  if (sessionStorage.getItem(RELOADED_KEY) === href) return false
  sessionStorage.setItem(RELOADED_KEY, href)
  window.location.assign(href)
  return true
}

router.afterEach((to, _from, failure) => {
  navigationTarget.value = null
  if (!failure) sessionStorage.removeItem(RELOADED_KEY)
  if (!failure && isSettingsRoute(to)) recordOverlayBase()
})

router.onError((_error, to) => {
  navigationTarget.value = null
  if (chunkLoadFailed && isOnline.value) loadPage(to)
})

router.beforeEach(async (to, from) => {
  if (chunkLoadFailed && isOnline.value && loadPage(to)) return false

  // Set before anything below awaits, so navigation lights up the clicked item at once.
  // The settings dialog opens over the current page, which stays the active one.
  if (!isSettingsRoute(to)) navigationTarget.value = to
  // The router downloads a page's code only after every guard has finished, and the
  // guards below wait for the boot data on a cold load. Start the download now, so the
  // two arrive together: about half a second sooner on a 3G connection.
  loadRouteLocation(to).catch(() => {})
  saveAndRestoreScrollPosition(to, from)

  // `meta.public` marks a page anonymous visitors may read, which still needs the guards
  // below. Only the invitation error page, and the guidelines for a signed-out visitor
  // while public access is off, stand outside the app and skip them.
  if (to.name === 'InvitationInvalid') return true
  if (to.name === 'Guidelines' && !session.isLoggedIn && !publicAccessEnabled()) return true

  if (to.name === 'Login' && session.isLoggedIn) {
    return { name: 'Home' }
  }

  if (to.name !== 'Login' && !session.isLoggedIn && !isPublicRoute(to)) {
    return sendToLogin(to)
  }

  // The server resolves a linked reply's page before the public thread loads.
  if (
    !session.isLoggedIn &&
    from.matched.length &&
    to.name === 'Discussion' &&
    !to.query.page &&
    ((to.query.comment && to.query.comment !== 'first_post') || to.query.poll)
  ) {
    window.location.href = router.resolve(to).href
    return false
  }

  if (!session.isLoggedIn && to.name !== 'Login') {
    // Reading a public space without signing in. Whatever this visitor cannot see, they
    // are asked to log in for, the way Discourse does it: the page may well exist for
    // someone signed in, and "not found" would be the wrong answer.
    const result = await resolveRoute(to, from)
    return result && typeof result === 'object' && 'name' in result && result.name === 'NotFound'
      ? sendToLogin(to)
      : result
  }

  return resolveRoute(to, from)
})

/**
 * A route someone who is not signed in may open: every record it matches says so with
 * `meta.public`, and the site has public access switched on. An allowlist on purpose; a
 * route nobody marked stays behind the login.
 */
function isPublicRoute(to: RouteLocationNormalized) {
  return (
    publicAccessEnabled() &&
    to.matched.length > 0 &&
    to.matched.every((record) => record.meta?.public === true)
  )
}

function sendToLogin(to: RouteLocationNormalized) {
  // `href` carries the router base (/g), so login returns the visitor to this page.
  window.location.href = loginUrl(router.resolve(to.fullPath).href)
  return { name: 'Login' }
}

async function resolveRoute(
  to: RouteLocationNormalized,
  from: RouteLocationNormalized,
): Promise<RouteLocationRaw | false | undefined> {
  // Wait only for the first load. Gating on `sessionUserInfo.isFinished` would also block every
  // navigation behind a background reload of the session user (see `usersReady`).
  if (!usersReady.value) {
    try {
      await sessionUserInfo.promise
    } catch (error) {
      console.error('Error loading users', error)
    }
  }

  await ensureCommunityDataLoaded()

  if (isLeavingOverlay(to, from)) {
    leaveOverlayFor(to)
    return false
  }

  // Settings overlay: don't run the community-scope/canonical logic below, which
  // would tear down the page the dialog is layered over. Just remember which page
  // that is so App.vue can keep rendering it behind the dialog.
  if (isSettingsRoute(to)) {
    const base = resolveOverlayBase(to, from)
    if (from.matched.length === 0) {
      // Cold load or reload: render Home behind the dialog, even when the record names
      // another page. A page mounted now reads /settings from useRoute() instead of its
      // own URL, so it would stay wrong after closing. Closing mounts the real page.
      const home = router.resolve(getHomeRoute())
      const communityId = home.params.communityId
      if (communityId) communityState.scope(routeParam(communityId))
      settingsBackgroundPath.value = home.fullPath
    } else if (base && !isSettingsRoute(from)) {
      settingsBackgroundPath.value = base.path
    }
    return
  }
  let isCommunityScopedRoute = to.matched.some((route) => route.meta?.communityScope)
  if (!isCommunityScopedRoute) {
    communityState.scope(null)
  }

  if (['/', '/community'].includes(to.path)) {
    if (to.path === '/' && isAnonymousVisitor() && publicAccessEnabled()) return
    return getHomeRoute()
  }

  const canonicalContentRoute = await getCanonicalContentRoute(to, from)
  if (canonicalContentRoute) {
    return canonicalContentRoute
  }

  if (!isCommunityScopedRoute) {
    return
  }

  let communityId = routeParam(to.params.communityId)

  // A missing space is not redirected: Space.vue and SpaceDiscussion.vue show "Space not
  // found" in place, under the community's sidebar, once the community below checks out.
  let space = to.params.spaceId ? await findSpace(routeParam(to.params.spaceId)) : null

  if (space?.team && space.team !== communityId) {
    return redirectCurrentRouteToCommunity(to, space.team)
  }

  let community = getCommunity(communityId)

  // Invalid community URLs should fail loudly instead of silently switching shell state.
  // Public communities are visible even when the user has not joined them, so route validity
  // cannot be tied to the active sidebar community list.
  if (!community) {
    return notFound(to, 'community')
  }

  if (community.archived_at) {
    return { name: 'NotFound' }
  }

  communityState.scope(communityId)
}

// Keep the settings background until navigation commits, including cancelled transitions.
router.afterEach((to, _from, failure) => {
  if (!failure && !to.matched.some((record) => record.meta?.settingsOverlay)) {
    settingsBackgroundPath.value = null
  }
})

// Discard metadata from the previous server-rendered page during app navigation.
router.afterEach((to, from) => {
  if (!from.matched.length) return
  document.querySelectorAll('[data-public-seo]').forEach((element) => element.remove())
  const indexable =
    isAnonymousVisitor() &&
    (to.path === '/' || ['Discussions', 'SpaceDiscussions', 'Discussion'].includes(String(to.name)))
  const robots = document.createElement('meta')
  robots.name = 'robots'
  robots.content = indexable && publicAccessEnabled() ? 'index, follow' : 'noindex, follow'
  robots.setAttribute('data-public-seo', '')
  document.head.append(robots)
  if (indexable && publicAccessEnabled()) {
    const canonical = document.createElement('link')
    canonical.rel = 'canonical'
    const path = router.resolve({
      ...to,
      query: to.query.page ? { page: to.query.page } : {},
      hash: '',
    }).href
    canonical.href = new URL(path, window.location.origin).href
    canonical.setAttribute('data-public-seo', '')
    document.head.append(canonical)
  }
})

export default router

/**
 * Each page's code is a separate download, so the first visit to a page used to wait
 * for it with nothing changing on screen: about 700 ms on a 3G connection. Fetch the
 * common pages while the browser is idle, so that switching to one only has to render.
 * Skipped when the person has asked their browser to save data.
 */
export function prefetchPages() {
  const connection = (navigator as Navigator & { connection?: { saveData?: boolean } }).connection
  if (connection?.saveData) return

  // Routes marked `prefetch: 'last'` go after the rest: the discussion page carries the
  // editor, about 1 MB before compression.
  const prefetched = router.getRoutes().filter((route) => route.meta.prefetch)
  const ordered = [
    ...prefetched.filter((route) => route.meta.prefetch !== 'last'),
    ...prefetched.filter((route) => route.meta.prefetch === 'last'),
  ]
  const loaders = ordered.flatMap((record) => {
    return Object.values(record.components ?? {}).filter(
      (component): component is () => Promise<unknown> => typeof component === 'function',
    )
  })

  const whenIdle = (callback: () => void) =>
    'requestIdleCallback' in window
      ? window.requestIdleCallback(callback, { timeout: 3000 })
      : window.setTimeout(callback, 200)

  // One at a time, so the downloads never compete with what the current page is loading.
  const loadNext = () => {
    const load = loaders.shift()
    if (!load) return
    load()
      .catch(() => {})
      .finally(() => whenIdle(loadNext))
  }
  whenIdle(loadNext)
}

async function ensureCommunityDataLoaded() {
  await Promise.all([waitForResource(communities), waitForResource(spaces)])
  // The first user request can settle before its rows reach the user store. Until they do,
  // the signed-in user is a placeholder with no role, so a guest would look like a member
  // who joined nothing and be sent to NoCommunities. Stop at the reply, not the record:
  // someone without a Gameplan role, like Administrator, is never in it.
  if (session.isLoggedIn) {
    await until(isSessionUserSettled).toBe(true, { timeout: 5000 })
  }
  if (isAnonymousVisitor()) {
    await until(() => !communities.hasNextPage || Boolean(communities.error)).toBe(true)
  }
  // Offline, the home route is picked from the cached lists, so wait for any that are cached.
  // A network error counts as offline too: navigator.onLine can lag after a reload.
  if (isNetworkUnreliable()) {
    await Promise.all([waitForCachedData(communities), waitForCachedData(spaces)])
  }
}

async function waitForResource(resource: ResourceLike) {
  if (resource?.isFinished) {
    return
  }

  await until(() => resource?.isFinished).toBe(true)
}

async function waitForCachedData(resource: ResourceLike) {
  if (!hasContent(await resource.cacheLoaded)) return
  // Bounded: an answer that did get through may replace the cached rows with none.
  await until(() => hasContent(resource.data)).toBe(true, { timeout: 3000 })
}

function hasContent(data: unknown) {
  return Array.isArray(data) ? data.length > 0 : data != null
}

// Offline, an uncached space or community may still be real: say it isn't available
// offline rather than that it doesn't exist, and keep the link so Retry can open it.
function notFound(to: RouteLocationNormalized, what: 'space' | 'community'): RouteLocationRaw {
  if (!isNetworkUnreliable()) return { name: 'NotFound' }
  return { name: 'OfflineUnavailable', query: { redirect: to.fullPath, what } }
}

function isNetworkUnreliable() {
  return !isOnline.value || hasNetworkError(communities) || hasNetworkError(spaces)
}

function hasNetworkError(resource: ResourceLike) {
  return Boolean(resource?.error && isNetworkError(resource.error))
}

export function getHomeRoute(): RouteLocationRaw {
  if (isMobileViewport() && communityState.id) {
    return { name: 'Home' }
  }

  return getDesktopHomeRoute()
}

function getDesktopHomeRoute(): RouteLocationRaw {
  // Home is All Discussions when that preference is on, else the active community's feed.
  // Onboarding stays only for truly empty sites.
  if (communityState.id) {
    if (currentShowAllDiscussions.value) {
      return { name: 'AllDiscussions' }
    }

    return {
      name: 'Discussions',
      params: { communityId: communityState.id },
    }
  }

  if (!hasAnyData()) {
    return { name: 'Onboarding' }
  }

  // The site has communities/spaces but the user has joined none. Admins manage
  // them from the NoCommunities page (which opens the Communities settings tab).
  return { name: 'NoCommunities' }
}

function isMobileViewport() {
  return typeof window !== 'undefined' && window.innerWidth < 640
}

function hasAnyData(): boolean {
  return (communities.data?.length ?? 0) > 0 || (spaces.data?.length ?? 0) > 0
}

function redirectCurrentRouteToCommunity(to: RouteLocationNormalized, communityId: string) {
  return {
    name: to.name ?? 'Space',
    params: {
      ...to.params,
      communityId,
    },
    query: to.query,
    hash: to.hash,
    replace: true,
  }
}

async function getCanonicalContentRoute(
  to: RouteLocationNormalized,
  from: RouteLocationNormalized,
): Promise<RouteLocationRaw | false | undefined> {
  const descriptor = getContentRouteDescriptor(to)
  if (!descriptor) return

  const documentName = routeParam(to.params[descriptor.documentParam])
  if (!documentName) return

  // Fast path: in-app links (list rows, sidebar, command palette) already carry a fully
  // resolved community + space derived from local data, so a locally-valid space means the
  // URL is already canonical — skip the blocking server fetch and let the route change
  // immediately (the detail page shows its own skeleton). Restricted to in-app navigation:
  // deep links (first load, refresh, pasted or hand-edited URLs — from is START_LOCATION
  // with no matched records) still hit the server so a stale space/slug rewrites to
  // canonical and a deleted document shows as not found.
  const isInAppNavigation = from.matched.length > 0
  if (isInAppNavigation && hasCanonicalLocalParams(to, descriptor)) return
  // The server can't confirm the URL; let the page show its cached copy or its own fallback.
  if (isNetworkUnreliable()) return

  const doc = await getProjectContentDoc(descriptor.doctype, documentName)
  // undefined: the server couldn't be reached (fetchProjectContentDoc).
  if (doc === undefined) return
  // A discussion that is missing or out of reach renders its route anyway, and
  // DiscussionView shows "Discussion not found" in place.
  if (!doc?.project) return descriptor.routeName === 'Discussion' ? undefined : { name: 'NotFound' }

  const space = await findSpace(String(doc.project))
  if (!space?.team) return { name: 'NotFound' }

  const params: Record<string, RouteParamValue | undefined> = {
    ...to.params,
    communityId: space.team,
    spaceId: space.name,
  }
  if (descriptor.slugParam && doc.slug) {
    params[descriptor.slugParam] = doc.slug
  }

  if (isCurrentContentRoute(to, descriptor, params)) return

  return {
    name: descriptor.routeName,
    params,
    query: to.query,
    hash: to.hash,
    ...(isInAppNavigation ? {} : { replace: true }),
  }
}

function hasCanonicalLocalParams(
  to: RouteLocationNormalized,
  descriptor: ContentRouteDescriptor,
): boolean {
  if (to.name !== descriptor.routeName) return false

  const communityId = optionalRouteParam(to.params.communityId)
  const spaceId = optionalRouteParam(to.params.spaceId)
  if (!communityId || !spaceId) return false

  // A missing slug means the URL still needs canonicalizing to add it, so fall through.
  if (descriptor.slugParam && !optionalRouteParam(to.params.slug)) return false

  // The space must exist locally and belong to the community in the URL; otherwise the
  // link is stale or cross-community and needs the server to resolve the real mapping.
  const space = getSpace(spaceId)
  return Boolean(space?.team) && space?.team === communityId
}

function getContentRouteDescriptor(to: RouteLocationNormalized): ContentRouteDescriptor | null {
  if (to.params.postId) {
    return {
      doctype: 'GP Discussion',
      documentParam: 'postId',
      routeName: 'Discussion',
      slugParam: 'slug',
    }
  }
  if (to.params.pageId) {
    return {
      doctype: 'GP Page',
      documentParam: 'pageId',
      routeName: 'SpacePage',
      slugParam: 'slug',
    }
  }
  if (to.params.taskId) {
    return {
      doctype: 'GP Task',
      documentParam: 'taskId',
      routeName: 'SpaceTask',
    }
  }
  return null
}

async function getProjectContentDoc(doctype: ContentRouteDescriptor['doctype'], name: string) {
  const cacheKey = `${doctype}:${name}`
  const cachedRequest = projectContentDocRequests.get(cacheKey)
  if (cachedRequest) return cachedRequest

  const request = fetchProjectContentDoc(doctype, name)
  projectContentDocRequests.set(cacheKey, request)
  request.finally(() => {
    window.setTimeout(() => projectContentDocRequests.delete(cacheKey), 1000)
  })
  return request
}

async function fetchProjectContentDoc(doctype: ContentRouteDescriptor['doctype'], name: string) {
  try {
    if (isAnonymousVisitor()) {
      // frappe.client.get needs a signed-in user. The document route is open to
      // anonymous visitors for what they may read, cleaned on the way out.
      const response = await fetch(
        `/api/v2/document/${encodeURIComponent(doctype)}/${encodeURIComponent(name)}`,
      )
      return response.ok ? ((await response.json()).data as ProjectContentDoc) : null
    }
    return await call<ProjectContentDoc>('frappe.client.get', { doctype, name })
  } catch (error) {
    if (isNetworkError(error)) return undefined
    return null
  }
}

function isCurrentContentRoute(
  to: RouteLocationNormalized,
  descriptor: ContentRouteDescriptor,
  params: Record<string, RouteParamValue | undefined>,
) {
  if (to.name !== descriptor.routeName) return false
  if (routeParam(to.params.communityId) !== params.communityId) return false
  if (routeParam(to.params.spaceId) !== params.spaceId) return false

  if (descriptor.slugParam && params.slug) {
    return optionalRouteParam(to.params.slug) === params.slug
  }

  return true
}

async function findSpace(spaceId: string): Promise<Space | null> {
  await ensureCommunityDataLoaded()
  const local = getSpace(spaceId)
  if (local) return local
  return await fetchSpace(spaceId)
}
