<template>
  <div class="flex min-h-0 flex-1 flex-col text-ink-gray-9">
    <template v-if="canModerate || siteWide">
      <div class="flex min-h-0 flex-1 flex-col sm:flex-row">
        <Teleport v-if="!isMobileViewport" to="#moderation-sidebar">
          <Sidebar
            :collapsible="false"
            width="14rem"
            aria-label="Moderation sections"
            class="hidden sm:flex"
          >
            <SidebarHeader title="Moderation" :show-logo="false" />
            <div class="p-3"><slot name="sidebar" /></div>
            <ScrollArea class="min-h-0 flex-1" viewport-class="px-2 pt-0.5 pb-10">
              <SidebarLabel>Community moderation</SidebarLabel>
              <div class="mt-0.5 space-y-0.5">
                <SidebarItem
                  v-for="option in sections"
                  :key="option.value"
                  :label="option.label"
                  :icon="option.icon"
                  :active="!siteWide && tab === option.value"
                  @click="selectSection(option.value)"
                />
              </div>
              <slot name="administration" />
            </ScrollArea>
          </Sidebar>
        </Teleport>
        <div class="space-y-3 border-b border-outline-gray-2 p-4 sm:hidden">
          <slot name="sidebar" />
          <Select
            :model-value="siteWide ? '' : tab"
            aria-label="Moderation section"
            :options="sections"
            @update:model-value="selectSection"
          />
          <slot name="administration" />
        </div>
        <ScrollArea class="min-h-0 min-w-0 flex-1" viewport-class="py-5">
          <div class="body-container">
            <slot v-if="siteWide" name="site-wide" />
            <template v-else>
              <ErrorMessage
                v-if="error"
                class="mt-4"
                :message="extractServerMessage(error) || 'Could not load moderation data'"
              />
              <WatchedWords
                v-if="tab === 'words' && canManageCommunity(community, useSessionUser())"
                :community-id="communityId"
              />
              <template v-if="tab === 'removed'">
                <Select
                  v-model="doctype"
                  class="my-4 max-w-xs"
                  aria-label="Content type"
                  :options="[
                    { label: 'Discussions', value: 'GP Discussion' },
                    { label: 'Replies', value: 'GP Comment' },
                  ]"
                />
                <div
                  v-for="item in items"
                  :key="item.name"
                  class="border-b border-outline-gray-2 py-5"
                >
                  <div class="text-base-medium text-ink-gray-9">{{ item.title }}</div>
                  <p class="mt-1 text-base text-ink-gray-5">
                    {{ item.spam_removed_at ? 'Spam removed' : 'Hidden' }} ·
                    {{ useUser(item.owner).full_name }}
                  </p>
                  <p class="mt-2 whitespace-pre-wrap text-base text-ink-gray-7">
                    {{ item.reason }}
                  </p>
                  <div class="mt-3 flex flex-wrap gap-2">
                    <Button @click="preview(item)">Preview</Button>
                    <Button
                      :route="{
                        name: 'Discussion',
                        params: {
                          communityId,
                          spaceId: item.project,
                          postId: item.discussion,
                          slug: item.slug,
                        },
                      }"
                      >Open discussion</Button
                    >
                    <Button @click="restore(item)">Restore</Button>
                  </div>
                  <div
                    v-if="selected === item.name"
                    class="mt-3 max-h-96 overflow-y-auto rounded-5 border border-outline-gray-2 bg-surface-gray-1 p-4"
                  >
                    <CommentEditor :value="previewContent" :editable="false" />
                  </div>
                </div>
                <p v-if="!loading && !items.length" class="mt-5 text-base text-ink-gray-5">
                  No removed content.
                </p>
                <div class="mt-4 flex gap-2">
                  <Button v-if="start > 0" @click="start -= 40">Previous</Button>
                  <Button v-if="hasMore" @click="start += 40">Next</Button>
                </div>
              </template>
              <template v-else-if="tab === 'bans'">
                <p class="my-4 text-base text-ink-gray-5">
                  Bans block participation in this Community until lifted or expired. Reading and
                  participation elsewhere stay available.
                </p>
                <div class="flex items-center gap-2">
                  <Combobox
                    v-model="targetUser"
                    v-model:query="userQuery"
                    :open="userPickerOpen"
                    :loading="userSearchLoading"
                    variant="outline"
                    open-on-click
                    label="User"
                    placeholder="Name or email"
                    description="Browse eligible members or type at least 2 characters to search."
                    class="min-w-0 flex-1"
                    :options="userOptions"
                    :filterable="false"
                    :empty-text="
                      userQuery.trim().length === 1
                        ? 'Type one more character to search.'
                        : 'No eligible members match this search.'
                    "
                    @update:open="setUserPickerOpen"
                  >
                    <template #item-prefix="{ item }">
                      <Avatar :image="item.image" :label="item.label" size="sm" />
                    </template>
                  </Combobox>
                  <Button :disabled="!targetUser" @click="banUser">Ban from Community</Button>
                </div>
                <div
                  v-for="ban in bans"
                  :key="ban.user"
                  class="flex items-center justify-between gap-3 border-b border-outline-gray-2 py-5"
                >
                  <div>
                    <div class="text-base-medium text-ink-gray-9">
                      {{ ban.full_name || useUser(ban.user).full_name }}
                    </div>
                    <p class="mt-1 whitespace-pre-wrap text-base text-ink-gray-5">
                      {{ ban.reason }}
                    </p>
                    <p class="mt-1 text-base text-ink-gray-6">{{ expiryLabel(ban.expires_at) }}</p>
                  </div>
                  <div class="flex gap-2">
                    <Button @click="editBan(ban)">Change</Button
                    ><Button @click="editBan(ban, true)">Lift ban</Button>
                  </div>
                </div>
                <div class="mt-4 flex gap-2">
                  <Button v-if="start" @click="start -= 40">Previous</Button>
                  <Button v-if="hasMore" @click="start += 40">Next</Button>
                </div>
                <p v-if="!loading && !bans.length" class="mt-5 text-base text-ink-gray-5">
                  No active Community bans.
                </p>
              </template>
              <RestrictionDialog
                v-if="banTarget"
                :key="`${banTarget.user}-${liftingBan}`"
                v-model:open="banDialogOpen"
                :user="banTarget"
                :community="communityId"
                :lifting="liftingBan"
                @saved="banSaved"
              />
              <ApprovalQueue
                v-if="tab === 'approvals'"
                :key="communityId"
                :community-id="communityId"
              >
                <template #actions>
                  <ApprovalSettings
                    v-if="canManageCommunity(community, useSessionUser())"
                    :key="communityId"
                    :community-id="communityId"
                  />
                </template>
              </ApprovalQueue>
              <ReportQueue v-if="tab === 'reports'" :communityId="communityId" />
              <ModerationHistory v-if="tab === 'history'" :communityId="communityId" />
              <p v-if="loading" role="status" class="mt-4 text-base text-ink-gray-5">Loading…</p>
            </template>
          </div>
        </ScrollArea>
      </div>
      <Button :route="{ name: 'Discussions', params: { communityId } }">Back to discussions</Button>
    </div>
    <template v-if="canModerate">
      <TabButtons
        v-model="tab"
        :options="[
          { label: 'Removed content', value: 'removed' },
          { label: 'Community bans', value: 'bans' },
          { label: 'Reports', value: 'reports' },
          { label: 'Approvals', value: 'approvals' },
          { label: 'History', value: 'history' },
        ]"
      />
      <ErrorMessage
        v-if="error"
        class="mt-4"
        :message="extractServerMessage(error) || 'Could not load moderation data'"
      />
      <template v-if="tab === 'removed'">
        <Select
          v-model="doctype"
          class="my-4 max-w-xs"
          aria-label="Content type"
          :options="[
            { label: 'Discussions', value: 'GP Discussion' },
            { label: 'Replies', value: 'GP Comment' },
          ]"
        />
        <div v-for="item in items" :key="item.name" class="border-b py-4">
          <div class="text-base-medium text-ink-gray-9">{{ item.title }}</div>
          <p class="mt-1 text-base text-ink-gray-5">
            {{ item.spam_removed_at ? 'Spam removed' : 'Hidden' }} ·
            {{ useUser(item.owner).full_name }}
          </p>
          <p class="mt-2 whitespace-pre-wrap text-base text-ink-gray-7">{{ item.reason }}</p>
          <div class="mt-3 flex gap-2">
            <Button @click="preview(item)">Preview</Button>
            <Button
              :route="{
                name: 'Discussion',
                params: {
                  communityId,
                  spaceId: item.project,
                  postId: item.discussion,
                  slug: item.slug,
                },
              }"
              >Open discussion</Button
            >
            <Button @click="restore(item)">Restore</Button>
          </div>
          <div v-if="selected === item.name" class="mt-3 rounded border p-3">
            <CommentEditor :value="previewContent" :editable="false" />
          </div>
        </div>
        <p v-if="!loading && !items.length" class="mt-5 text-base text-ink-gray-5">
          No removed content.
        </p>
        <div class="mt-4 flex gap-2">
          <Button v-if="start > 0" @click="start -= 40">Previous</Button>
          <Button v-if="hasMore" @click="start += 40">Next</Button>
        </div>
      </template>
      <template v-else-if="tab === 'bans'">
        <p class="my-4 text-base text-ink-gray-5">
          Bans block participation in this Community until lifted. Reading and participation
          elsewhere stay available.
        </p>
        <div class="flex items-end gap-2">
          <div class="min-w-0 flex-1 space-y-1.5">
            <FormLabel label="User" />
            <UserCombobox
              v-model="targetUser"
              class="w-full"
              placeholder="Choose a user"
              :filter="canBeBanned"
            />
          </div>
          <Button :disabled="!targetUser" @click="banUser">Ban from Community</Button>
        </div>
        <div
          v-for="ban in bans"
          :key="ban.user"
          class="flex items-center justify-between gap-3 border-b py-4"
        >
          <div>
            <div class="text-base-medium text-ink-gray-9">{{ useUser(ban.user).full_name }}</div>
            <p class="mt-1 whitespace-pre-wrap text-base text-ink-gray-5">{{ ban.reason }}</p>
          </div>
          <Button @click="liftBan(ban.user)">Lift ban</Button>
        </div>
        <p v-if="!loading && !bans.length" class="mt-5 text-base text-ink-gray-5">
          No active Community bans.
        </p>
      </template>
      <ApprovalQueue v-if="tab === 'approvals'" :key="communityId" :community-id="communityId" />
      <ReportQueue v-if="tab === 'reports'" :communityId="communityId" />
      <ModerationHistory v-if="tab === 'history'" :communityId="communityId" />
      <p v-if="loading" role="status" class="mt-4 text-base text-ink-gray-5">Loading…</p>
    </template>
    <p v-else class="text-base text-ink-gray-5">Only Community moderators can open this page.</p>
  </div>
</template>

<script setup lang="ts">
import { Sidebar, SidebarHeader, SidebarItem, SidebarLabel, ScrollArea } from 'frappe-ui'
import { useIsMobile } from '@/utils/useIsMobile'
import RestrictionDialog from '@/components/RestrictionDialog.vue'
import { expiryLabel, type RestrictionUser } from '@/data/restrictions'
import WatchedWords from '@/components/WatchedWords.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import ApprovalQueue from '@/components/ApprovalQueue.vue'
import ApprovalSettings from '@/components/ApprovalSettings.vue'
import ReportQueue from '@/components/ReportQueue.vue'
import { useRoute, useRouter } from 'vue-router'
import ModerationHistory from '@/components/ModerationHistory.vue'
import {
  Button,
  FormLabel,
  Select,
  TabButtons,
  ErrorMessage,
  call,
  dialog,
  useDoctype,
} from 'frappe-ui'
import CommentEditor from '@/components/editor/CommentEditor.vue'
import { useCommunity } from '@/data/communities'
import { useSessionUser, useUser, type UserInfo } from '@/data/users'
import UserCombobox from '@/components/UserCombobox.vue'
import { canModerateCommunity, canManageCommunity, isGlobalAdmin } from '@/utils/permissions'
import { reloadDiscussionLists, useDiscussion } from '@/data/discussions'
import { extractServerMessage } from '@/utils'

const isMobileViewport = useIsMobile()
const sections = computed(() => [
  { label: 'Approvals', value: 'approvals', icon: 'lucide-check-check' },
  { label: 'Reports', value: 'reports', icon: 'lucide-flag' },
  { label: 'Removed content', value: 'removed', icon: 'lucide-trash-2' },
  { label: 'Community bans', value: 'bans', icon: 'lucide-user-x' },
  ...(canManageCommunity(community.value, useSessionUser())
    ? [{ label: 'Watched words', value: 'words', icon: 'lucide-text-search' }]
    : []),
  { label: 'History', value: 'history', icon: 'lucide-history' },
])

const props = defineProps<{ communityId: string; siteWide?: boolean }>()
const emit = defineEmits<{ community: [section: string] }>()
// Select reports any option value. Every section is a string, so ignore anything else.
function selectSection(section: unknown) {
  if (typeof section !== 'string') return
  if (props.siteWide) emit('community', section)
  else tab.value = section
}
const community = useCommunity(() => props.communityId)
const canModerate = computed(() => canModerateCommunity(community.value, useSessionUser()))
const route = useRoute()
const router = useRouter()
const tab = computed({
  get: () =>
    ['approvals', 'reports', 'removed', 'bans', 'words', 'history'].includes(
      String(route.query.tab),
    )
      ? String(route.query.tab)
      : 'approvals',
  set: (value) => {
    router.replace({ query: { ...route.query, tab: value } })
  },
})
const doctype = ref('GP Discussion')
const discussionType = useDoctype('GP Discussion')
const commentType = useDoctype('GP Comment')
const targetType = () => (doctype.value === 'GP Discussion' ? discussionType : commentType)
const start = ref(0)
const loading = ref(false)
const error = ref<unknown>(null)
type RemovedItem = {
  discussion: string
  project: string
  slug: string
  name: string
  title: string
  owner: string
  reason: string
  spam_removed_at?: string
}
const items = ref<RemovedItem[]>([])
const bans = ref<RestrictionUser[]>([])
const banTarget = ref<RestrictionUser | null>(null)
const banDialogOpen = ref(false)
const liftingBan = ref(false)
const hasMore = ref(false)
const selected = ref('')
const previewContent = ref('')
const targetUser = ref('')
function canBeBanned(user: UserInfo) {
  return (
    !isGlobalAdmin(user) &&
    !community.value?.members.some(
      (member) => member.user === user.name && (member.is_admin || member.is_moderator),
    )
  )
}

let request = 0
async function load() {
  const current = ++request
  items.value = []
  bans.value = []
  selected.value = ''
  error.value = null
  if (!canModerate.value || ['reports', 'approvals', 'history', 'words'].includes(tab.value)) {
    loading.value = false
    return
  }
  loading.value = true
  try {
    if (tab.value === 'removed') {
      const result = await call<{ items: RemovedItem[]; has_more: boolean }>(
        'gameplan.moderation.removed_content',
        { community: props.communityId, doctype: doctype.value, start: start.value },
      )
      if (current !== request) return
      items.value = result.items
      hasMore.value = result.has_more
    } else {
      const result = await call<typeof bans.value>('gameplan.moderation.community_bans', {
        community: props.communityId,
        start: start.value,
      })
      if (current === request) {
        bans.value = result.slice(0, 40)
        hasMore.value = result.length > 40
      }
    }
  } catch (e) {
    if (current === request) error.value = e
  } finally {
    if (current === request) loading.value = false
  }
}
watch([() => props.communityId, doctype, tab], () => {
  start.value = 0
})
watch([() => props.communityId, doctype, tab, start, canModerate], load, { immediate: true })

async function preview(item: RemovedItem) {
  error.value = null
  try {
    const content = await targetType().runDocMethod.submit({
      name: item.name,
      method: 'get_hidden_content',
    })
    previewContent.value = content
    selected.value = item.name
  } catch (e) {
    error.value = e
  }
}
function restore(item: RemovedItem) {
  dialog.confirm({
    title: 'Restore content',
    message:
      'Make this content visible again? A reply stays unavailable while its discussion is removed.',
    confirmLabel: 'Restore',
    onConfirm: async () => {
      await targetType().runDocMethod.submit({ name: item.name, method: 'restore' })
      reloadDiscussionLists()
      await useDiscussion(String(item.discussion)).reload()
      await load()
    },
  })
}
function banUser() {
  editBan({ user: targetUser.value, full_name: useUser(targetUser.value).full_name })
}
function editBan(user: RestrictionUser, lifting = false) {
  banTarget.value = user
  liftingBan.value = lifting
  banDialogOpen.value = true
}
async function banSaved() {
  targetUser.value = ''
  banTarget.value = null
  await load()
}
</script>
