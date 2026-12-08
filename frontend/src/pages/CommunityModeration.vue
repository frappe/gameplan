<template>
  <div class="flex min-h-0 flex-1 flex-col text-ink-gray-9">
    <template v-if="canModerate || siteWide">
      <div class="flex min-h-0 flex-1 flex-col sm:flex-row">
        <Teleport v-if="!isMobileViewport && sidebarTargetReady" to="#moderation-sidebar">
          <Sidebar
            :collapsible="false"
            width="14rem"
            aria-label="Moderation sections"
            class="hidden sm:flex"
          >
            <SidebarHeader title="Moderation" :show-logo="false" />
            <ScrollArea class="min-h-0 flex-1" viewport-class="px-2 pt-0.5 pb-10">
              <SidebarLabel>Community moderation</SidebarLabel>
              <div class="mt-0.5 space-y-0.5">
                <SidebarItem
                  v-for="option in sections"
                  :key="option.value"
                  :label="option.label"
                  :icon="option.icon"
                  :active="!siteWide && sectionOf(tab) === option.value"
                  @click="selectSection(option.value)"
                >
                  <template v-if="badgeFor(option.value)" #suffix>
                    <span
                      v-if="typeof badgeFor(option.value) === 'number'"
                      class="me-2 text-xs text-ink-gray-5"
                    >
                      {{ badgeFor(option.value) }}
                    </span>
                    <span
                      v-else
                      class="me-2 size-1.5 rounded-full bg-surface-gray-7"
                      aria-label="New activity"
                    />
                  </template>
                </SidebarItem>
              </div>
              <slot name="administration" />
            </ScrollArea>
          </Sidebar>
        </Teleport>
        <div class="space-y-3 border-b border-outline-gray-2 p-4 sm:hidden">
          <slot name="sidebar" />
          <Select
            :model-value="siteWide ? '' : sectionOf(tab)"
            aria-label="Moderation section"
            :options="sections"
            @update:model-value="selectSection"
          />
          <slot name="administration" />
        </div>
        <ScrollArea class="min-h-0 min-w-0 flex-1" viewport-class="py-3">
          <div class="body-container">
            <slot v-if="siteWide" name="site-wide" />
            <template v-else>
              <ReviewInbox
                v-if="tab === 'review'"
                :community-id="communityId"
                :approvals="activity?.approvals"
                :reports="activity?.reports"
                @changed="refreshActivity"
              >
                <template #community><slot name="picker" /></template>
              </ReviewInbox>
              <div
                v-if="sectionOf(tab) === 'removed'"
                class="flex flex-wrap items-center gap-2 border-b border-outline-gray-1 px-3 pb-3"
              >
                <span class="text-p-sm text-ink-gray-6">Show</span>
                <Select
                  v-model="removedView"
                  class="w-48"
                  aria-label="Show"
                  :options="removedViews"
                />
                <template v-if="$slots.picker">
                  <span class="text-p-sm text-ink-gray-6">from</span>
                  <slot name="picker" />
                </template>
              </div>
              <p
                v-if="sectionDescriptions[tab]"
                class="p-3 text-p-base text-ink-gray-6"
                :class="tab === 'removed' && 'border-b border-outline-gray-1'"
              >
                {{ sectionDescriptions[tab] }}
              </p>
              <ErrorMessage
                v-if="error"
                class="mt-4"
                :message="extractServerMessage(error) || 'Could not load moderation data'"
              />
              <WatchedWords v-if="tab === 'words'" :community-id="communityId" />
              <template v-if="tab === 'removed'">
                <div v-if="items.length">
                  <template v-for="item in items" :key="item.name">
                    <ModerationRow class="px-3" :class="{ '!border-b-0': selected === item.name }">
                      <template #lead>
                        <Avatar
                          :image="useUser(item.owner).user_image"
                          :label="useUser(item.owner).full_name"
                          size="2xl"
                        />
                      </template>
                      <template #title>{{ item.title }}</template>
                      <template v-if="item.reason" #detail>{{ item.reason }}</template>
                      <template #meta>{{
                        withCommunity(useUser(item.owner).full_name, item.community)
                      }}</template>
                      <template #status>
                        <Badge :label="item.spam_removed_at ? 'Spam' : 'Hidden'" />
                      </template>
                      <template #actions>
                        <Button variant="subtle" @click="restore(item)">Restore</Button>
                        <Dropdown
                          align="end"
                          :button="{
                            icon: 'lucide-more-horizontal',
                            variant: 'ghost',
                            label: 'More actions',
                          }"
                          :options="[
                            {
                              label: selected === item.name ? 'Hide preview' : 'Preview original',
                              icon: 'lucide-eye',
                              onClick: () => preview(item),
                            },
                            {
                              label: 'Open discussion',
                              icon: 'lucide-external-link',
                              onClick: () =>
                                router.push({
                                  name: 'Discussion',
                                  params: {
                                    communityId: item.community || communityId,
                                    spaceId: item.project,
                                    postId: item.discussion,
                                    slug: item.slug,
                                  },
                                }),
                            },
                          ]"
                        />
                      </template>
                    </ModerationRow>
                    <div
                      v-if="selected === item.name"
                      class="border-b border-outline-gray-1 pb-3 pe-3 ps-16 last:border-b-0"
                    >
                      <div class="max-h-96 overflow-y-auto rounded-5 bg-surface-gray-1 p-4">
                        <CommentEditor :value="previewContent" :editable="false" />
                      </div>
                    </div>
                  </template>
                </div>
                <EmptyStateBox
                  class="mt-3"
                  v-else-if="!loading"
                  icon="lucide-trash-2"
                  :title="
                    doctype === 'GP Comment' ? 'No removed replies' : 'No removed discussions'
                  "
                />
                <ModerationPager
                  :previous="start > 0"
                  :next="hasMore"
                  @previous="start -= 40"
                  @next="start += 40"
                />
              </template>
              <template v-else-if="tab === 'bans'">
                <div
                  class="flex flex-wrap items-center gap-2 border-b border-outline-gray-1 px-3 pb-3"
                >
                  <Select
                    v-if="isAll"
                    v-model="banCommunity"
                    class="w-48"
                    aria-label="Community to ban from"
                    placeholder="Community"
                    :options="moderatedOptions"
                  />
                  <Combobox
                    v-model="targetUser"
                    v-model:query="userQuery"
                    :open="userPickerOpen"
                    :loading="userSearchLoading"
                    open-on-click
                    placeholder="Find a member to ban"
                    aria-label="Member"
                    :disabled="!banScope"
                    class="w-full max-w-sm"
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
                  <template v-if="targetUser">
                    <Button variant="solid" icon-left="lucide-user-x" @click="banUser">Ban</Button>
                    <Button
                      @click="
                        () => {
                          cleanupCommunity = banScope
                          cleanupOpen = true
                        }
                      "
                      >Remove all posts</Button
                    >
                  </template>
                  <p v-else-if="bans.length" class="ms-auto text-p-sm text-ink-gray-6">
                    {{ bans.length }}{{ hasMore ? '+' : '' }} active
                  </p>
                </div>
                <div v-if="bans.length">
                  <ModerationRow
                    v-for="ban in bans"
                    :key="`${ban.community}-${ban.user}`"
                    class="px-3"
                  >
                    <template #lead>
                      <Avatar
                        :image="useUser(ban.user).user_image"
                        :label="ban.full_name || useUser(ban.user).full_name"
                        size="2xl"
                      />
                    </template>
                    <template #title>{{ ban.full_name || useUser(ban.user).full_name }}</template>
                    <template v-if="ban.reason" #detail>{{ ban.reason }}</template>
                    <template #meta>{{
                      withCommunity(
                        ban.expires_at ? untilLabel(ban.expires_at) : undefined,
                        ban.community,
                      )
                    }}</template>
                    <template #status>
                      <Badge
                        :label="
                          ban.expires_at ? `Ends ${dayjs(ban.expires_at).fromNow()}` : 'Indefinite'
                        "
                      />
                    </template>
                    <template #actions>
                      <Button variant="subtle" @click="editBan(ban, true)">Lift ban</Button>
                      <Dropdown
                        align="end"
                        :button="{
                          icon: 'lucide-more-horizontal',
                          variant: 'subtle',
                          label: 'More actions',
                        }"
                        :options="[
                          {
                            label: 'Change ban',
                            icon: 'lucide-pencil',
                            onClick: () => editBan(ban),
                          },
                          {
                            label: 'Remove all posts',
                            icon: 'lucide-trash-2',
                            onClick: () => {
                              targetUser = ban.user
                              cleanupCommunity = ban.community || ''
                              cleanupOpen = true
                            },
                          },
                          {
                            label: 'View history',
                            icon: 'lucide-history',
                            onClick: () =>
                              router.push({
                                query: {
                                  ...route.query,
                                  tab: 'history',
                                  kind: 'user',
                                  target: ban.user,
                                },
                              }),
                          },
                        ]"
                      />
                    </template>
                  </ModerationRow>
                </div>
                <EmptyStateBox
                  class="mt-3"
                  v-else-if="!loading"
                  icon="lucide-user-x"
                  title="No one is banned"
                />
                <ModerationPager
                  :previous="start > 0"
                  :next="hasMore"
                  @previous="start -= 40"
                  @next="start += 40"
                />
              </template>
              <CleanupDialog
                v-if="cleanupOpen"
                v-model:open="cleanupOpen"
                :user="targetUser"
                :label="useUser(targetUser).full_name || targetUser"
                :community="cleanupCommunity || communityId"
              />
              <RestrictionDialog
                v-if="banTarget"
                :key="`${banTarget.user}-${liftingBan}`"
                v-model:open="banDialogOpen"
                :user="banTarget"
                :community="banTarget.community || communityId"
                :lifting="liftingBan"
                @saved="banSaved"
              />
              <ModerationHistory v-if="tab === 'history'" :communityId="communityId">
                <template #community><slot name="picker" /></template>
              </ModerationHistory>
              <p v-if="loading" role="status" class="mt-4 text-base text-ink-gray-5">Loading…</p>
            </template>
          </div>
        </ScrollArea>
      </div>
    </template>
    <p v-else class="text-base text-ink-gray-5">Only Community moderators can open this page.</p>
  </div>
</template>

<script setup lang="ts">
import { Sidebar, SidebarHeader, SidebarItem, SidebarLabel, ScrollArea } from 'frappe-ui'
import { useIsMobile } from '@/utils/useIsMobile'
import CleanupDialog from '@/components/CleanupDialog.vue'
import RestrictionDialog from '@/components/RestrictionDialog.vue'
import { untilLabel, type RestrictionUser } from '@/data/restrictions'
import WatchedWords from '@/components/WatchedWords.vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import ReviewInbox from '@/components/moderation/ReviewInbox.vue'
import { useRoute, useRouter } from 'vue-router'
import ModerationHistory from '@/components/ModerationHistory.vue'
import {
  Avatar,
  Badge,
  Button,
  Combobox,
  Dialog,
  Dropdown,
  Select,
  ErrorMessage,
  call,
  dayjs,
  dialog,
  useDoctype,
} from 'frappe-ui'
import EmptyStateBox from '@/components/EmptyStateBox.vue'
import ModerationPager from '@/components/moderation/ModerationPager.vue'
import ModerationRow from '@/components/moderation/ModerationRow.vue'
import CommentEditor from '@/components/editor/CommentEditor.vue'
import { communities, getCommunity, useCommunity } from '@/data/communities'
import {
  ALL_COMMUNITIES,
  loadCommunityActivity,
  markModerationTabSeen,
  reloadModerationAttention,
  type ModerationActivity,
  type SeenTab,
} from '@/data/moderationActivity'
import { useSessionUser, useUser } from '@/data/users'
import {
  canModerateCommunity,
  canManageCommunity,
  getManageableCommunities,
} from '@/utils/permissions'
import { reloadDiscussionLists, useDiscussion } from '@/data/discussions'
import { extractServerMessage } from '@/utils'

const isMobileViewport = useIsMobile()
const sections = computed(() => [
  { label: 'Needs review', value: 'review', icon: 'lucide-inbox' },
  { label: 'Removed & banned', value: 'removed', icon: 'lucide-ban' },
  { label: 'History', value: 'history', icon: 'lucide-history' },
])
const sectionOf = (value: string) => (['bans', 'words'].includes(value) ? 'removed' : value)

const props = defineProps<{ communityId: string; siteWide?: boolean }>()
const emit = defineEmits<{ community: [section: string] }>()
// Select reports any option value. Every section is a string, so ignore anything else.
function selectSection(section: unknown) {
  if (typeof section !== 'string') return
  if (props.siteWide) emit('community', section)
  else tab.value = section
}
const community = useCommunity(() => props.communityId)
const isAll = computed(() => props.communityId === ALL_COMMUNITIES)
const canModerate = computed(
  () => isAll.value || canModerateCommunity(community.value, useSessionUser()),
)
const route = useRoute()
const router = useRouter()
const canManageWords = computed(() =>
  isAll.value
    ? getManageableCommunities(communities.data || [], useSessionUser()).length > 0
    : canManageCommunity(community.value, useSessionUser()),
)
const moderatedOptions = computed(() =>
  (communities.data || [])
    .filter((option) => canModerateCommunity(option, useSessionUser()))
    .map((option) => ({ label: option.title, value: option.name })),
)
const banCommunity = ref('')
const banScope = computed(() => (isAll.value ? banCommunity.value : props.communityId))
const cleanupCommunity = ref('')
function withCommunity(text: string | undefined, name?: string) {
  if (!isAll.value || !name) return text
  const title = getCommunity(name)?.title || name
  return text ? `${text} · ${title}` : title
}
const tab = computed({
  get: () =>
    ['removed', 'bans', 'history', ...(canManageWords.value ? ['words'] : [])].includes(
      String(route.query.tab),
    )
      ? String(route.query.tab)
      : 'review',
  set: (value) => {
    router.replace({ query: { ...route.query, tab: value } })
  },
})
const activity = ref<ModerationActivity | null>(null)
let activityRequest = 0
function badgeFor(section: string): number | boolean {
  const value =
    section === 'review'
      ? (activity.value?.approvals || 0) + (activity.value?.reports || 0)
      : section === 'removed'
        ? activity.value?.removed || activity.value?.bans
        : activity.value?.[section as keyof ModerationActivity]
  if (typeof value === 'number') return value > 0 ? value : false
  return Boolean(value) && !(!props.siteWide && sectionOf(tab.value) === section)
}
async function refreshActivity() {
  if (!canModerate.value) return
  const current = ++activityRequest
  const community = props.communityId
  try {
    if (!props.siteWide && ['removed', 'bans', 'history'].includes(tab.value)) {
      await markModerationTabSeen(community, tab.value as SeenTab)
    }
    const result = await loadCommunityActivity(community)
    if (current === activityRequest) activity.value = result
  } catch {
    if (current === activityRequest) activity.value = null
  }
  reloadModerationAttention()
}
watch([() => props.communityId, tab, canModerate], refreshActivity, { immediate: true })
const doctype = computed(() => (route.query.removed === 'replies' ? 'GP Comment' : 'GP Discussion'))
const removedViews = computed(() => [
  { label: 'Removed discussions', value: 'GP Discussion' },
  { label: 'Removed replies', value: 'GP Comment' },
  { label: 'Banned members', value: 'bans' },
  ...(canManageWords.value ? [{ label: 'Watched words', value: 'words' }] : []),
])
const removedView = computed({
  get: () => (tab.value === 'removed' ? doctype.value : tab.value),
  set: (value: string) => {
    if (value === 'bans' || value === 'words') {
      tab.value = value
      return
    }
    router.replace({
      query: {
        ...route.query,
        tab: 'removed',
        removed: value === 'GP Comment' ? 'replies' : undefined,
      },
    })
  },
})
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
  community?: string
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
const cleanupOpen = ref(false)
const sectionDescriptions = computed<Record<string, string>>(() => ({
  removed: 'Hidden posts and spam removals. Restoring brings a post back exactly as it was.',
  bans: isAll.value
    ? 'Banned members keep reading access but cannot participate in the Community they are banned from.'
    : 'Banned members keep reading access but cannot participate in this Community.',
  words: isAll.value
    ? 'Words and phrases that block, hold, flag or censor posts. Each word applies to its own Community.'
    : 'Words and phrases that block, hold, flag or censor posts in this Community.',
}))
const userQuery = ref('')
const userPickerOpen = ref(false)
const userSearchLoading = ref(false)
const userHasMore = ref(false)
const userCursor = ref('')
const userOptions = ref<{ label: string; value: string; image: string }[]>([])
let userSearchRequest = 0
let userSearchTimer: ReturnType<typeof setTimeout> | undefined
async function loadBanCandidates(query: string, request: number, after = '') {
  userSearchLoading.value = true
  try {
    const result = await call<{
      items: { name: string; full_name: string; user_image: string }[]
      has_more: boolean
      next_cursor: string
    }>('gameplan.moderation.ban_candidates', {
      community: banScope.value,
      query,
      after,
    })
    if (request !== userSearchRequest || !userPickerOpen.value) return
    const options = result.items.map((user) => ({
      label: user.full_name || user.name,
      value: user.name,
      image: user.user_image,
    }))
    userOptions.value = after ? [...userOptions.value, ...options] : options
    userHasMore.value = result.has_more
    userCursor.value = result.next_cursor
  } catch (e) {
    if (request === userSearchRequest) error.value = e
  } finally {
    if (request === userSearchRequest) userSearchLoading.value = false
  }
}

watch([userQuery, userPickerOpen, banScope], ([query, open]) => {
  const request = ++userSearchRequest
  clearTimeout(userSearchTimer)
  userSearchLoading.value = false
  if (!open) return

  const term = query.trim()
  userOptions.value = []
  userHasMore.value = false
  userCursor.value = ''
  if (term.length === 1) return

  userSearchTimer = setTimeout(() => loadBanCandidates(term, request), term ? 250 : 0)
})

function setUserPickerOpen(open: boolean) {
  userPickerOpen.value = open
  if (open) {
    targetUser.value = ''
    userQuery.value = ''
  }
}

function loadMoreBanCandidatesOnScroll(event: Event) {
  const viewport = event.target
  if (
    !(viewport instanceof HTMLElement) ||
    !viewport.closest('[data-slot="content"]') ||
    viewport.scrollTop + viewport.clientHeight < viewport.scrollHeight - 24 ||
    !userPickerOpen.value ||
    !userHasMore.value ||
    userSearchLoading.value
  ) {
    return
  }
  loadBanCandidates(userQuery.value.trim(), userSearchRequest, userCursor.value)
}

onMounted(() => document.addEventListener('scroll', loadMoreBanCandidatesOnScroll, true))

// The sidebar lives in the desktop shell, which can mount after this page when the page's data
// is already loaded. A Teleport whose target is missing renders nothing and never retries, so it
// waits for the target.
const sidebarTargetReady = ref(false)
let targetFrame = 0
function waitForSidebarTarget() {
  if (document.getElementById('moderation-sidebar')) sidebarTargetReady.value = true
  else targetFrame = requestAnimationFrame(waitForSidebarTarget)
}
onMounted(waitForSidebarTarget)
onBeforeUnmount(() => cancelAnimationFrame(targetFrame))
onBeforeUnmount(() => document.removeEventListener('scroll', loadMoreBanCandidatesOnScroll, true))

const scopeParams = () => (isAll.value ? { all_communities: 1 } : { community: props.communityId })
let request = 0
async function load() {
  const current = ++request
  items.value = []
  bans.value = []
  selected.value = ''
  error.value = null
  if (!canModerate.value || ['review', 'history', 'words'].includes(tab.value)) {
    loading.value = false
    return
  }
  loading.value = true
  try {
    if (tab.value === 'removed') {
      const result = await call<{ items: RemovedItem[]; has_more: boolean }>(
        'gameplan.moderation.removed_content',
        { ...scopeParams(), doctype: doctype.value, start: start.value },
      )
      if (current !== request) return
      items.value = result.items
      hasMore.value = result.has_more
    } else {
      const result = await call<typeof bans.value>('gameplan.moderation.community_bans', {
        ...scopeParams(),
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
  if (selected.value === item.name) {
    selected.value = ''
    return
  }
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
  editBan({
    user: targetUser.value,
    full_name: useUser(targetUser.value).full_name,
    community: banScope.value,
  })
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
