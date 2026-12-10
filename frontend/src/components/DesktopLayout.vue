<template>
  <!-- usersReady, not sessionUserInfo.isFinished: a mid-session reload of the session user would flip
       isFinished back to false and unmount the entire shell — the app blanks out. -->
  <div class="relative flex h-full flex-col" v-if="usersReady">
    <DesktopShell
      :scroll="
        !['Moderation', 'AdminSettings', 'Messages', 'Conversation'].includes(
          String(effectiveRoute.name),
        )
      "
      class="gameplan-desktop-shell h-full flex-1 standalone:border-t"
    >
      <template #rail>
        <AppRail
          :show-border="onCommunityRoute"
          :show-community-active-state="railShowsCommunity"
        />
      </template>
      <template #sidebar>
        <AppSidebar v-if="onCommunityRoute" :public-view="publicVisitor" />
        <!-- Keep the Teleport target mounted while settings changes the background route. -->
        <div
          v-show="effectiveRoute.name === 'Moderation'"
          id="moderation-sidebar"
          class="h-full shrink-0"
        />
        <div
          v-show="effectiveRoute.name === 'AdminSettings'"
          id="admin-settings-sidebar"
          class="h-full shrink-0"
        />
      </template>

      <ReadOnlyBanner v-if="readOnlyMode" class="mb-3" />
      <p
        v-if="ownRestriction"
        role="status"
        class="m-3 rounded border border-outline-gray-3 bg-surface-gray-1 p-3 text-base text-ink-gray-8"
      >
        {{
          ownRestriction.community
            ? 'You cannot participate in this Community'
            : 'Your account is silenced in every Community'
        }}: {{ ownRestriction.reason }}. {{ expiryLabel(ownRestriction.expires_at) }}.
      </p>
      <slot />
    </DesktopShell>
    <CommandPalette v-if="!publicVisitor" />
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter, type RouteLocationNormalized } from 'vue-router'
import { DesktopShell } from 'frappe-ui'
import AppRail from './AppRail'
import AppSidebar from './AppSidebar.vue'
import CommandPalette from './CommandPalette/CommandPalette.vue'
import ReadOnlyBanner from './ReadOnlyBanner.vue'
import { readOnlyMode } from '@/data/readOnlyMode'
import { usersReady, useSessionUser } from '@/data/users'
import { settingsBackgroundPath } from '@/components/Settings'
import { isSettingsRoute } from '@/components/Settings/overlayHistory'
import { getHomeRoute } from '@/router'
import { expiryLabel } from '@/data/restrictions'
import { isPublicVisitor } from '@/utils/publicAccess'
import { navigationTarget } from '@/utils/navigationTarget'

const route = useRoute()
const router = useRouter()
const publicVisitor = computed(() => isPublicVisitor())

// While the settings dialog is open the URL is /settings/*, but the page it was
// opened over stays rendered behind the overlay (see App.vue's displayedRoute).
// Drive the layout off that background page so the sidebar and rail state don't
// change when settings opens over a community.
const effectiveRoute = computed(() => {
  if (!isSettingsRoute(route)) return route
  return router.resolve(settingsBackgroundPath.value || getHomeRoute())
})

const ownRestriction = computed(() =>
  useSessionUser().community_restrictions?.find(
    (r) =>
      r.community === effectiveRoute.value.params.communityId &&
      (!r.expires_at || Date.parse(r.expires_at) > Date.now()),
  ),
)

function isCommunityScoped(route: Pick<RouteLocationNormalized, 'matched'>) {
  return route.matched.some(
    (record) => record.meta?.communityScope || record.meta?.communitySidebar,
  )
}

const onCommunityRoute = computed(() => isCommunityScoped(effectiveRoute.value))

// The rail follows a navigation that is still on its way, so a community lights up on click.
const railShowsCommunity = computed(() =>
  isCommunityScoped(navigationTarget.value ?? effectiveRoute.value),
)
</script>

<style scoped>
.gameplan-desktop-shell :deep([data-slot='desktop-shell-content']) {
  @apply border-l bg-surface-base;
}
</style>
