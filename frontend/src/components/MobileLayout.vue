<template>
  <MobileShell>
    <ReadOnlyBanner v-if="readOnlyMode" />
    <slot />

    <template #nav>
      <!-- Someone reading the public site gets what they can use without an account. -->
      <MobileNav v-if="publicVisitor && !routeHidesMobileNav">
        <MobileNavItem
          label="Discussions"
          icon="lucide-message-square-text"
          :route="{ name: 'AllDiscussions' }"
          :active="activeRoute.name !== 'Search'"
        />
        <MobileNavItem
          label="Search"
          icon="lucide-search"
          :route="{ name: 'Search' }"
          :active="activeRoute.name === 'Search'"
        />
        <MobileNavItem label="Log in" icon="lucide-log-in" :href="loginHref" />
      </MobileNav>
      <MobileNav v-else-if="!hideMobileNav">
        <MobileNavItem
          label="Home"
          icon="lucide-home"
          :route="{ name: 'Home' }"
          :active="isHomeRoute"
        />
        <MobileNavItem
          label="Notifications"
          icon="lucide-bell"
          :route="{ name: 'Notifications' }"
          :active="activeRoute.name === 'Notifications'"
        />
        <MobileNavItem
          label="Search"
          icon="lucide-search"
          :route="{ name: 'Search' }"
          :active="activeRoute.name === 'Search'"
        />
        <MobileNavItem label="You" :route="{ name: 'More' }" :active="isMoreRoute">
          <template #default="{ active }">
            <span class="relative flex">
              <UserAvatar
                v-if="sessionUser.name"
                :user="sessionUser.name"
                class="size-6"
                :class="active ? 'ring-2 ring-outline-gray-4' : ''"
              />
              <span
                v-else
                class="lucide-menu size-6"
                :class="active ? 'text-ink-gray-8' : 'text-ink-gray-5'"
                aria-hidden="true"
              />
              <!-- The bar-coloured padding cuts the dot out of the avatar, as on the desktop rail. -->
              <!-- No rail on a phone: offline is marked on the avatar instead, in the
                   corner opposite the What's new dot. -->
              <span
                v-if="!isOnline"
                class="absolute -bottom-1 -right-1 flex rounded-full bg-surface-elevation-2 p-0.5"
              >
                <span
                  class="flex size-4 items-center justify-center rounded-full bg-surface-gray-9"
                >
                  <span class="lucide-wifi-off size-2.5 text-ink-base" aria-hidden="true" />
                </span>
              </span>
              <span
                v-if="hasUnseenEntries"
                class="absolute -right-1 -top-1 rounded-full bg-surface-elevation-2 p-0.5"
              >
                <UnseenDot />
              </span>
            </span>
          </template>
        </MobileNavItem>
      </MobileNav>
    </template>
  </MobileShell>
</template>

<script setup lang="ts">
defineOptions({
  inheritAttrs: false,
})

import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { MobileShell, MobileNav, MobileNavItem } from 'frappe-ui'
import { useSessionUser } from '@/data/users'
import ReadOnlyBanner from './ReadOnlyBanner.vue'
import UserAvatar from './UserAvatar.vue'
import UnseenDot from './Changelog/UnseenDot.vue'
import { hasUnseenEntries } from '@/data/changelog'
import { readOnlyMode } from '@/data/readOnlyMode'
import { isPublicVisitor, useLoginUrl } from '@/utils/publicAccess'
import { isOnline } from '@/data/online'
import { useActiveNavRoute } from '@/utils/navigationTarget'

const route = useRoute()
const router = useRouter()
const sessionUser = useSessionUser()
const loginHref = useLoginUrl()
// The tab bar lights up the tapped tab at once; `route` is where the page actually is.
const activeRoute = useActiveNavRoute()

// The app mounts before the first navigation settles, so on a reload `route` is still
// the empty start location and its meta says nothing. Read the meta off the URL being
// loaded until then, or the nav shows for a moment on a page that hides it.
const routeHidesMobileNav = computed(() => {
  const current = route.matched.length ? route : router.resolve(router.options.history.location)
  return Boolean(current.meta.hideMobileNav)
})
const publicVisitor = computed(() => isPublicVisitor())
const hideMobileNav = computed(() => publicVisitor.value || routeHidesMobileNav.value)

const onCommunityRoute = computed(() =>
  activeRoute.value.matched.some((record) => record.meta?.communityScope),
)

// Home stays lit across every community route and the All Discussions feed, not just the
// Home page — tapping it still navigates home (MobileNavItem decides scroll-vs-navigate off the current route).
const isHomeRoute = computed(() => {
  const name = activeRoute.value.name?.toString() || ''
  return ['Home', 'AllDiscussions', 'AllDiscussionsTab'].includes(name) || onCommunityRoute.value
})

// "You" spans the whole More section (profile, pages, tasks, bookmarks, drafts,
// and the settings pages the More menu links to).
const isMoreRoute = computed(() => {
  const name = activeRoute.value.name?.toString() || ''
  return [
    'More',
    'Bookmarks',
    'People',
    'PersonProfile',
    'PersonProfileProfile',
    'PersonProfilePosts',
    'PersonProfileReplies',
    'MyPages',
    'Page',
    'MyTasks',
    'Task',
    'Drafts',
    'SettingsTab',
    'SettingsCommunity',
  ].includes(name)
})
</script>
