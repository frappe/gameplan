<template>
  <PanelHeader title="Preferences" />

  <PanelBody>
    <div class="space-y-11 pt-6">
      <section>
        <div class="divide-y divide-outline-gray-1">
          <SettingsRow
            title="Appearance"
            description="Choose a light, dark, or system-matched interface"
          >
            <Select :options="themeOptions" v-model="selectedTheme">
              <template #item-prefix="{ item }">
                <div
                  class="size-3 rounded-full border border-outline-gray-2 flex overflow-hidden"
                  v-if="item.value === 'system'"
                >
                  <div class="w-1/2 bg-white"></div>
                  <div class="w-1/2 bg-gray-950"></div>
                </div>
                <div
                  v-else
                  class="size-3 rounded-full border"
                  :class="item.value == 'light' ? 'bg-white border-outline-gray-2' : 'bg-gray-950'"
                ></div>
              </template>
            </Select>
          </SettingsRow>

          <SettingsRow
            title="Cursor"
            description="Show the pointer on everything clickable, or only on external links"
          >
            <Select :options="cursorStyleOptions" v-model="selectedCursorStyle" />
          </SettingsRow>
        </div>
      </section>

      <section>
        <h2 class="text-md-semibold text-ink-gray-8">Sidebar</h2>

        <div class="mt-2 divide-y divide-outline-gray-1">
          <SettingsRow title="Unread badge" description="Show unread activity as a dot or a count">
            <Select
              :options="badgeStyleOptions"
              v-model="selectedBadgeStyle"
              :disabled="savingBadgeStyle"
            />
          </SettingsRow>

          <SettingsRow
            title="Communities"
            description="Show, hide, and reorder communities in the left rail"
          >
            <Button @click="showCustomizeSidebar = true">Customize</Button>
          </SettingsRow>

          <SettingsRow
            title="All Discussions"
            description="Add a feed of discussions from every community you have joined"
          >
            <Switch v-model="showAllDiscussions" />
          </SettingsRow>

          <SettingsRow
            title="Space sorting"
            description="Choose how spaces are ordered in the current community sidebar"
          >
            <Select :options="spaceSortOptions" v-model="selectedSpaceSort" />
          </SettingsRow>

          <SettingsRow
            title="Inactive spaces"
            description="Hide spaces with no activity for the last 2 months"
          >
            <Switch v-model="hideInactiveSpaces" />
          </SettingsRow>
        </div>
      </section>

      <section v-if="!sessionUser.isGuest && siteSettings.direct_messages_enabled">
        <h2 class="text-md-semibold text-ink-gray-8">Messages</h2>

        <div class="mt-2 divide-y divide-outline-gray-1">
          <SettingsRow
            title="Direct messages"
            description="Let members message you privately. While off, nobody can message you"
          >
            <Switch
              v-model="directMessages"
              :disabled="savingDirectMessages"
              aria-label="Direct messages"
            />
          </SettingsRow>
          <div class="py-3.5">
            <div class="text-base-medium text-ink-gray-8">Blocked people</div>
            <div class="mt-1 text-base leading-5 text-ink-gray-6">
              {{
                blockedUsers.length
                  ? 'You and these people cannot message each other'
                  : 'You have not blocked anyone'
              }}
            </div>
            <div v-if="blockedUsers.length" class="mt-2 space-y-1">
              <div v-for="user in blockedUsers" :key="user" class="flex items-center gap-2 py-1">
                <UserAvatar :user="user" size="sm" />
                <span class="min-w-0 flex-1 truncate text-base text-ink-gray-8">
                  {{ useUser(user).full_name }}
                </span>
                <Button variant="subtle" label="Unblock" @click="unblock(user)" />
              </div>
            </div>
          </div>
        </div>
      </section>

      <section>
        <h2 class="text-md-semibold text-ink-gray-8">Reactions</h2>

        <div class="mt-2 divide-y divide-outline-gray-1">
          <SettingsRow
            title="Quick reactions"
            description="Choose the emoji shown in the reaction picker. Drag to reorder"
          >
            <Button
              variant="subtle"
              icon-left="lucide-rotate-ccw"
              @click="resetQuickReactionEmojis"
            >
              Reset
            </Button>
          </SettingsRow>
        </div>

        <QuickReactionsEditor class="mt-2" />
      </section>

      <section v-if="!sessionUser.isGuest">
        <h2 class="text-md-semibold text-ink-gray-8">Offline</h2>
        <OfflineSettingsPanel class="mt-2" />
      </section>
    </div>
  </PanelBody>

  <CustomizeSidebarDialog v-model="showCustomizeSidebar" />
</template>

<script setup lang="ts">
// Declared so the parent's @close-dialog isn't treated as a failed attribute
// fallthrough (this component renders a fragment); it simply isn't emitted here.
defineEmits<{ (e: 'close-dialog'): void }>()
import { computed, ref } from 'vue'
import { Button, SettingsRow, Select, Switch, toast, useDoctype } from 'frappe-ui'
import PanelHeader from './PanelHeader.vue'
import PanelBody from './PanelBody.vue'
import CustomizeSidebarDialog from '@/components/AppRail/CustomizeSidebarDialog.vue'
import UserAvatar from '@/components/UserAvatar.vue'
import { toggleBlocked } from '@/components/Messages/conversationActions'
import { getBlockedUsers, setMessagesEnabled } from '@/data/messages'
import { siteSettings } from '@/data/siteSettings'
import { resetQuickReactionEmojis } from '@/data/reactionPreferences'
import {
  currentHideInactiveSpaces,
  currentShowAllDiscussions,
  currentSidebarBadgeStyle,
  currentSpaceSidebarSort,
  setHideInactiveSpaces,
  setShowAllDiscussions,
  applySidebarBadgeStyle,
  setSpaceSidebarSort,
  type SidebarBadgeStyle,
  type SpaceSidebarSort,
} from '@/data/sidebarPreferences'
import { useSessionUser, useUser } from '@/data/users'
import { useTheme, type Theme } from '@/utils/useTheme'
import { useCursorStyle, type CursorStyle } from '@/utils/useCursorStyle'
import type { GPUserProfile } from '@/types/doctypes'
import QuickReactionsEditor from './QuickReactionsEditor.vue'
import OfflineSettingsPanel from './OfflineSettingsPanel.vue'

const sessionUser = useSessionUser()
const { currentTheme, setTheme } = useTheme()
const { currentCursorStyle, setCursorStyle } = useCursorStyle()
const userProfiles = useDoctype<GPUserProfile>('GP User Profile')

const showCustomizeSidebar = ref(false)
const savingBadgeStyle = ref(false)

const themeOptions: Array<{ label: string; value: Theme }> = [
  { label: 'Light', value: 'light' },
  { label: 'Dark', value: 'dark' },
  { label: 'System Default', value: 'system' },
]

const cursorStyleOptions: Array<{ label: string; value: CursorStyle }> = [
  { label: 'Pointer', value: 'pointer' },
  { label: 'Normal', value: 'normal' },
]

const badgeStyleOptions: Array<{ label: SidebarBadgeStyle; value: SidebarBadgeStyle }> = [
  { label: 'Dot', value: 'Dot' },
  { label: 'Unread count', value: 'Unread count' },
]

const spaceSortOptions: Array<{ label: SpaceSidebarSort; value: SpaceSidebarSort }> = [
  { label: 'Recent activity', value: 'Recent activity' },
  { label: 'Alphabetical', value: 'Alphabetical' },
]

const selectedTheme = computed({
  get: () => currentTheme.value,
  set: (theme: Theme) => setTheme(theme),
})

const selectedCursorStyle = computed({
  get: () => currentCursorStyle.value,
  set: (style: CursorStyle) => setCursorStyle(style),
})

const selectedSpaceSort = computed({
  get: () => currentSpaceSidebarSort.value,
  set: (sort: SpaceSidebarSort) => setSpaceSidebarSort(sort),
})

const hideInactiveSpaces = computed({
  get: () => currentHideInactiveSpaces.value,
  set: (value: boolean) => setHideInactiveSpaces(value),
})

const showAllDiscussions = computed({
  get: () => currentShowAllDiscussions.value,
  set: (value: boolean) => setShowAllDiscussions(value),
})

const blockedUsers = ref<string[]>([])
if (!sessionUser.isGuest) getBlockedUsers().then((users) => (blockedUsers.value = users))

async function unblock(user: string) {
  if (await toggleBlocked(user, false))
    blockedUsers.value = blockedUsers.value.filter((name) => name !== user)
}

const savingDirectMessages = ref(false)
const directMessages = computed({
  get: () => Boolean(sessionUser.direct_messages_enabled),
  set: saveDirectMessages,
})

async function saveDirectMessages(enabled: boolean) {
  if (savingDirectMessages.value) return
  savingDirectMessages.value = true
  try {
    await setMessagesEnabled(enabled)
    toast.success(enabled ? 'Direct messages turned on' : 'Direct messages turned off')
  } catch {
    toast.error('Could not save your messages setting')
  } finally {
    savingDirectMessages.value = false
  }
}

const selectedBadgeStyle = computed({
  get: () => currentSidebarBadgeStyle.value,
  set: saveBadgeStyle,
})

async function saveBadgeStyle(style: SidebarBadgeStyle) {
  if (style === currentSidebarBadgeStyle.value || savingBadgeStyle.value) return

  let profileName = sessionUser.user_profile
  if (!profileName) {
    toast.error('Could not find your profile')
    return
  }

  savingBadgeStyle.value = true
  try {
    await userProfiles.setValue.submit({
      name: profileName,
      sidebar_badge_style: style,
    })
    applySidebarBadgeStyle(style)
    sessionUser.sidebar_badge_style = style
    toast.success('Sidebar preference saved')
  } catch {
    toast.error('Could not save sidebar preference')
  } finally {
    savingBadgeStyle.value = false
  }
}
</script>
