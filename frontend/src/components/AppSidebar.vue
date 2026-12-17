<template>
  <Sidebar disable-collapse width="14rem">
    <template v-if="communityState.doc">
      <div class="flex shrink-0 items-center p-1.5">
        <div v-if="publicView" class="min-w-0 px-2 py-1 text-lg-medium text-ink-gray-7">
          {{ communityState.doc?.title || 'Community' }}
        </div>
        <CommunityDropdown v-else @new-space="openNewSpaceDialog" />
      </div>

      <!--
        The app owns the scroll region: frappe-ui's ScrollArea keeps the thin,
        auto-hiding overlay scrollbar; padding the viewport gives the active
        row's shadow room so overflow-hidden doesn't clip it.
      -->
      <ScrollArea class="min-h-0 flex-1" viewport-class="px-2 pt-0.5 pb-10">
        <div>
          <div class="flex h-7 items-center justify-between">
            <SidebarLabel>Spaces</SidebarLabel>
            <div v-if="!publicView && !sessionUser.isGuest" class="flex items-center">
              <Dropdown :options="spaceSortMenuOptions" align="end">
                <template #trigger="{ open }">
                  <Button
                    variant="ghost"
                    size="sm"
                    icon="lucide-arrow-up-down text-ink-gray-5"
                    label="Sort spaces"
                    tooltip="Sort spaces"
                    :active="open || hasCustomSpaceSidebarOptions"
                  />
                </template>
              </Dropdown>
              <Button
                variant="ghost"
                size="sm"
                icon="lucide-plus text-ink-gray-5"
                label="New space"
                @click="openNewSpaceDialog"
              />
            </div>
          </div>

          <nav class="mt-0.5 flex flex-col gap-0.5">
            <template v-for="group in spaceGroups" :key="group.label">
              <SidebarLabel v-if="group.label" class="mt-3 flex h-7 items-center">{{
                group.label
              }}</SidebarLabel>
              <SidebarItem
                v-for="space in group.spaces"
                :key="space.name"
                :route="{ name: 'Space', params: { communityId: space.team, spaceId: space.name } }"
                :active="isActiveSpace(space.name)"
                :class="space.archived_at && 'opacity-60'"
              >
                <template #prefix>
                  <SpaceIcon :icon="space.icon" class="size-4" />
                </template>

                <span class="flex-1 inline-flex items-center gap-1 truncate text-sm">
                  <span class="truncate">{{ space.title }}</span>
                  <PushPin
                    v-if="isSpacePinned(space.name)"
                    class="size-3 shrink-0 text-ink-gray-5"
                    aria-hidden="true"
                  />
                </span>

                <template #suffix>
                  <!--
                    Count and options menu share one cell: the count fades out on
                    row hover/focus while the "…" menu fades in. The group is
                    SidebarItem's root (`group/sidebar-item`). A touch screen has no
                    hover, so there the menu always shows, beside the count.
                  -->
                  <div
                    class="relative me-1 flex h-7 w-7 shrink-0 items-center justify-end gap-1 [@media(hover:none)]:w-auto"
                  >
                    <span
                      v-if="getSpaceUnreadCount(space.name) > 0"
                      class="absolute end-1 text-xs text-ink-gray-5 transition-opacity group-hover/sidebar-item:opacity-0 group-focus-within/sidebar-item:opacity-0 [@media(hover:none)]:static [@media(hover:none)]:!opacity-100"
                    >
                      {{ getSpaceUnreadCount(space.name) }}
                    </span>
                    <Dropdown
                      v-if="!publicView"
                      :options="spaceOptions(space)"
                      align="start"
                      side="right"
                    >
                      <template #default="{ open }">
                        <Button
                          :variant="open ? 'subtle' : 'ghost'"
                          size="xs"
                          icon="lucide-more-horizontal text-ink-gray-5"
                          :label="`${space.title} options`"
                          class="absolute end-0 -me-0.5 opacity-0 group-hover/sidebar-item:opacity-100 group-focus-within/sidebar-item:opacity-100 [@media(hover:none)]:static [@media(hover:none)]:opacity-100"
                          :class="open ? 'opacity-100' : ''"
                        />
                      </template>
                    </Dropdown>
                  </div>
                </template>
              </SidebarItem>
            </template>

            <!-- The page's LoadError box is too tall for this column, so the sidebar
                 says the same thing in its empty-message style. -->
            <div
              v-if="spacesStatus === 'failed'"
              class="mt-1 px-2 text-xs leading-relaxed text-ink-gray-5"
              role="alert"
            >
              {{ errorText(spaces.error, 'Could not load spaces.') }}
              <Button size="sm" icon-left="lucide-rotate-ccw" class="mt-2" @click="spaces.reload()">
                Retry
              </Button>
            </div>
            <div
              v-else-if="spacesStatus === 'ready' && spacesList.length === 0"
              class="mt-1 px-2 text-xs leading-relaxed text-ink-gray-5"
            >
              {{ communitySpaces.emptyMessage }}
              <Button
                v-if="
                  !publicView &&
                  communitySpaces.archived.length === 0 &&
                  !communitySpaces.hasHiddenInactive
                "
                size="sm"
                icon-left="lucide-plus"
                class="mt-2"
                @click="openNewSpaceDialog"
              >
                Create a space
              </Button>
            </div>
          </nav>
        </div>
      </ScrollArea>

      <div v-if="latestUnseenEntry" class="shrink-0 p-2">
        <SidebarCard
          title="What's new"
          :description="latestUnseenEntry.title"
          icon="lucide-sparkles"
          dismissible
          :action="changelogAction"
          @dismiss="markChangelogSeen"
        />
      </div>
    </template>
  </Sidebar>

  <NewSpaceDialog
    v-if="!publicView"
    v-model="showNewSpaceDialog"
    :lockedCommunityId="communityState.id ?? undefined"
  />
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  Button,
  Dropdown,
  Sidebar,
  SidebarCard,
  SidebarItem,
  SidebarLabel,
  ScrollArea,
} from 'frappe-ui'
import { communityState } from '@/data/communityState'
import { useActiveNavRoute } from '@/utils/navigationTarget'
import { markChangelogSeen, openChangelog, unseenEntries } from '@/data/changelog'
import { communitySpaces } from '@/data/communitySpaces'
import { hasCustomSpaceSidebarOptions, spaceSortMenuOptions } from '@/data/sidebarPreferences'
import { isSpacePinned, toggleSpacePinned } from '@/data/pinnedSpaces'
import { getSpaceUnreadCount, markAllAsRead, spaces, spacesStatus, type Space } from '@/data/spaces'
import { errorText } from '@/utils'
import { useSessionUser } from '@/data/users'
import CommunityDropdown from './CommunityDropdown.vue'
import NewSpaceDialog from './NewSpaceDialog.vue'
import SpaceIcon from './SpaceIcon.vue'
import PushPin from './icons/PushPin.vue'
import { notableAudience } from '@/utils/visibility'
import PushPinSlash from './icons/PushPinSlash.vue'

const props = withDefaults(defineProps<{ publicView?: boolean }>(), { publicView: false })

const activeRoute = useActiveNavRoute()
const sessionUser = computed(() => useSessionUser())

const spacesList = computed(() => communitySpaces.list)
// General Spaces sit under the Spaces heading; Public and Members only ones get a
// heading of their own, so the list says who can read them without marking each row.
const spaceGroups = computed(() => {
  const groups = [
    { label: '', spaces: [] as typeof spacesList.value },
    { label: 'Public', spaces: [] as typeof spacesList.value },
    { label: 'Members only', spaces: [] as typeof spacesList.value },
  ]
  for (const space of spacesList.value) {
    const audience = notableAudience(space.visibility)
    groups[audience === 'Public' ? 1 : audience === 'Member Access' ? 2 : 0].spaces.push(space)
  }
  return groups.filter((group) => group.spaces.length)
})
const showNewSpaceDialog = ref(false)

// The newest unseen "What's new" entry, until the dialog is opened or the card dismissed.
const latestUnseenEntry = computed(() => unseenEntries.value[0])
const changelogAction = { label: "See what's new", onClick: openChangelog }

const activeSpaceId = computed(() => {
  const route = activeRoute.value
  const routeName = route.name?.toString() || ''
  if (routeName.startsWith('Space') || routeName === 'Discussion') {
    return route.params.spaceId?.toString() || null
  }
  if (routeName === 'NewDiscussion') return routeQueryString(route.query.spaceId)
  return null
})

function isActiveSpace(spaceId: string) {
  return activeSpaceId.value === spaceId
}

function openNewSpaceDialog() {
  if (props.publicView) return
  showNewSpaceDialog.value = true
}

function spaceOptions(space: Space) {
  let pinned = isSpacePinned(space.name)
  return [
    {
      label: pinned ? 'Unpin space' : 'Pin space',
      icon: pinned ? PushPinSlash : PushPin,
      onClick: () => toggleSpacePinned(space.name),
    },
    {
      label: 'Mark all as read',
      icon: 'lucide-check',
      onClick: () => markAllAsRead([space.name], space.title),
    },
  ]
}

function routeQueryString(value: unknown): string | null {
  const resolved = Array.isArray(value) ? value[0] : value
  return typeof resolved === 'string' && resolved.length > 0 ? resolved : null
}
</script>
