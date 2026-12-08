<template>
  <template v-if="!dialogOnly">
    <Teleport defer to="#moderation-review-toolbar">
      <label class="flex items-center gap-2">
        <span class="hidden text-p-sm text-ink-gray-6 sm:inline">Sort</span>
        <Select v-model="sortBy" class="w-32 sm:w-40" aria-label="Sort" :options="sortOptions" />
      </label>
    </Teleport>
    <!-- Nothing about auto-hide shows while a Community has it off. -->
    <p
      v-if="autoHide?.enabled"
      class="border-b border-outline-gray-1 p-3 text-p-sm text-ink-gray-6"
      data-testid="auto-hide-status"
    >
      <template v-if="autoHide.enabled && autoHide.levels_enabled">
        Auto-hide is on. A post is hidden until review once its spam and abuse reports add up to
        {{ autoHide.threshold }}.
      </template>
      <template v-else>Auto-hide is paused while trust levels are off.</template>
      <template v-if="!autoHide.can_edit"> Community admins change it.</template>
    </p>
    <div
      v-if="status === 'Pending' && items.length"
      class="flex h-13 items-center gap-3 border-b border-outline-gray-1 px-3"
    >
      <div class="flex w-5 shrink-0 justify-center">
        <Checkbox
          size="sm"
          :model-value="pageSelected"
          :indeterminate="pageHasSelection && !pageSelected"
          :disabled="!pageSelected && (!items.length || selected.size + unselected.length > 50)"
          aria-label="Select this page"
          @update:model-value="togglePageSelection"
        />
      </div>
      <span role="status" class="flex-1 text-p-sm text-ink-gray-6">{{
        selected.size ? `${selected.size} of 50 selected` : 'Select reports to review them together'
      }}</span>
      <template v-if="selected.size">
        <Button variant="ghost" @click="selected.clear()">Clear selection</Button>
        <Button variant="solid" @click="reviewSelected">Review selected</Button>
      </template>
    </div>
    <ErrorMessage
      v-if="error"
      class="py-3"
      :message="extractServerMessage(error) || 'Could not load reports'"
    />
    <p v-if="loading" role="status" class="p-3 text-base text-ink-gray-5">Loading reports…</p>
    <div v-else-if="items.length">
      <ModerationRow
        v-for="item in items"
        :key="item.name"
        class="cursor-pointer px-3"
        :class="
          showReview && active === item.name ? 'bg-surface-gray-3' : 'hover:bg-surface-gray-1'
        "
        @click="rowClick(item, $event)"
      >
        <template v-if="status === 'Pending'" #select>
          <span class="flex" @click.stop>
            <Checkbox
              size="sm"
              :model-value="selected.has(item.name)"
              :disabled="selected.size >= 50 && !selected.has(item.name)"
              :aria-label="`Select ${
                item.reference_doctype === 'GP Comment' ? 'reply' : 'discussion'
              } #${item.reference_name}`"
              @update:model-value="toggleSelection(item, $event)"
            />
          </span>
        </template>
        <template #lead>
          <Avatar
            v-if="item.author"
            :image="useUser(item.author).user_image"
            :label="useUser(item.author).full_name"
            size="2xl"
          />
        </template>
        <template #title>
          <CensoredText
            :text="
              item.reference_doctype === 'GP Comment'
                ? `Reply in “${item.discussion_title || `#${item.reference_name}`}”`
                : item.discussion_title || `Discussion #${item.reference_name}`
            "
          />
        </template>
        <template #meta>
          <template v-if="item.author">{{ useUser(item.author).full_name }} · </template>
          <template v-if="isAll && item.community"
            >{{ getCommunity(item.community)?.title }} ·
          </template>
          {{ item.report_count }} {{ item.report_count === 1 ? 'report' : 'reports' }} ·
          <span :title="dayjsLocal(item.last_reported_at).format('D MMM YYYY [at] h:mm A')"
            >last {{ dayjsLocal(item.last_reported_at).fromNow() }}</span
          >
          <template v-if="item.decision"> · {{ item.decision }}</template>
        </template>
        <template #status>
          <Badge
            v-if="status === 'Pending' && item.auto_hidden"
            label="Hidden automatically"
            variant="outline"
          />
          <Badge
            v-for="{ reason, count } in topReasons(item).shown"
            :key="reason"
            :label="count > 1 ? `${reason} ×${count}` : reason"
          />
          <Tooltip v-if="topReasons(item).more.length" :text="topReasons(item).more.join(' · ')">
            <Badge :label="`+${topReasons(item).more.length}`" />
          </Tooltip>
        </template>
      </ModerationRow>
    </div>
    <EmptyStateBox
      class="mt-3"
      v-else-if="!error"
      icon="lucide-flag"
      :title="`No ${status.toLowerCase()} reports`"
      :description="status === 'Pending' ? 'Reports from members appear here.' : undefined"
    />
    <ModerationPager
      :previous="start > 0"
      :next="hasMore"
      @previous="changePage(-40)"
      @next="changePage(40)"
    />
  </template>
  <ModerationDialog
    v-model:open="showReview"
    title="Review report"
    size="5xl"
    :busy="resolving"
    :content-key="`${active}-${view}-${selectedReport}-${details?.current.version}`"
  >
    <template v-if="queue.length > 1" #header>
      <div class="flex items-center gap-1">
        <Button
          variant="ghost"
          icon="lucide-chevron-left"
          label="Previous selected review"
          :disabled="resolving || queuePosition === 0"
          @click="stepQueue(-1)"
        />
        <span class="text-p-sm text-ink-gray-6">{{ queuePosition + 1 }} of {{ queue.length }}</span>
        <Button
          variant="ghost"
          icon="lucide-chevron-right"
          label="Next selected review"
          :disabled="resolving || queuePosition === queue.length - 1"
          @click="stepQueue(1)"
        />
      </div>
    </template>
    <template v-if="details">
      <div
        v-if="activeReport"
        class="-mx-5 mb-5 border-b border-outline-gray-2 px-5 pb-5 sm:-mx-6 sm:px-6"
      >
        <p class="text-base text-ink-gray-6">
          <span class="text-base-medium text-ink-gray-9">{{
            activeReport.automatic_rule ? 'A watched word' : useUser(activeReport.owner).full_name
          }}</span>
          {{ activeReport.automatic_rule ? 'flagged' : 'reported' }} a {{ contentKind }} by
          <span class="text-base-medium text-ink-gray-9">{{
            useUser(details.current.owner).full_name
          }}</span>
          ·
          <time :title="dayjsLocal(activeReport.creation).format('D MMM YYYY [at] h:mm A')">{{
            dayjsLocal(activeReport.creation).format('D MMM YYYY')
          }}</time>
        </p>
        <section class="mt-3 rounded-5 bg-surface-gray-2 px-4 py-3" aria-label="Reporter feedback">
          <div class="flex min-h-7 items-center justify-between gap-3">
            <p class="text-base-semibold">{{ activeReport.reason }}</p>
            <div v-if="details.review.report_count > 1" class="flex items-center gap-1">
              <Button
                variant="ghost"
                icon="lucide-chevron-left"
                label="Previous report"
                :disabled="resolving || evidenceLoading || reportPosition === 1"
                @click="stepReport(-1)"
              />
              <span class="text-p-sm text-ink-gray-6"
                >{{ reportPosition }} of {{ details.review.report_count }}</span
              >
              <Button
                variant="ghost"
                icon="lucide-chevron-right"
                label="Next report"
                :disabled="
                  resolving || evidenceLoading || reportPosition === details.review.report_count
                "
                @click="stepReport(1)"
              />
            </div>
          </div>
          <p
            v-if="activeReport.note"
            class="mt-1 whitespace-pre-wrap break-words text-p-base text-ink-gray-8"
          >
            {{ activeReport.note }}
          </p>
          <p v-if="showWeights" class="mt-2 text-p-sm text-ink-gray-5" data-testid="report-weight">
            Report weight {{ details.review.report_weight || 0 }} of
            {{ details.auto_hide.threshold }} · this report adds
            {{ activeReport.weight || 'nothing' }}
            <template v-if="details.review.auto_hidden"> · hidden automatically</template>
          </p>
        </section>
      </div>
      <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p class="w-full min-w-0 truncate text-base text-ink-gray-6 sm:w-auto sm:flex-1">
          <template v-if="contentKind === 'reply'">In </template>
          <CensoredText :text="shownTitle" />
          <template v-if="view === 'current' && details.current.auto_hidden">
            · Hidden post
          </template>
        </p>
        <div class="flex gap-2">
          <Button
            v-if="activeReport"
            :loading="evidenceLoading"
            :disabled="resolving"
            @click="view === 'reported' ? (view = 'current') : loadReview(activeReport.name)"
            >{{ view === 'reported' ? 'View current version' : 'View reported version' }}</Button
          >
          <Button
            :route="{
              name: 'Discussion',
              params: {
                communityId: reviewCommunity,
                spaceId: details.current.project,
                postId: details.current.discussion,
              },
            }"
            target="_blank"
            >Open discussion</Button
          >
        </div>
      </div>
      <p v-if="details.polls.length" class="mb-4 text-p-sm text-ink-gray-6">
        Poll previews show the current question and results.
      </p>
      <CommentEditor
        :key="`${view}-${details.current.version}-${details.evidence?.name}`"
        :value="
          view === 'reported' ? details.evidence?.reported_content || '' : details.current.content
        "
        :editable="false"
      />
    </template>
    <p v-else role="status" class="text-base text-ink-gray-6">Loading review…</p>
    <ErrorMessage
      v-if="reviewError"
      class="mt-4"
      :message="extractServerMessage(reviewError) || 'Could not review reports'"
    />
    <template #actions>
      <div v-if="details?.review.status === 'Pending'" class="flex w-full flex-col gap-3">
        <Textarea
          v-if="noteOpen"
          v-model="note"
          label="Note (optional)"
          :maxlength="500"
          :disabled="resolving"
        />
        <div class="flex items-center gap-2">
          <Button
            variant="ghost"
            :icon-left="noteOpen ? 'lucide-x' : 'lucide-plus'"
            :disabled="resolving"
            @click="toggleNote"
            >{{ noteOpen ? 'Remove note' : 'Add note' }}</Button
          >
          <span class="ms-auto hidden text-p-sm text-ink-gray-6 sm:inline">{{
            decisionText[decision]?.[1]
          }}</span>
          <Button v-if="reviewError" @click="loadReview()">Refresh review</Button>
          <Select
            v-model="decision"
            class="min-w-0 flex-1 sm:w-44 sm:flex-none"
            aria-label="Decision"
            :disabled="resolving || evidenceLoading"
            :options="decisionOptions"
          />
          <Button
            variant="solid"
            :loading="resolving"
            :disabled="!decision || evidenceLoading"
            @click="resolve"
            >Confirm</Button
          >
        </div>
      </div>
      <div v-else-if="details" class="w-full text-base">
        <p class="text-base-medium">
          {{ details.review.decision }} by {{ useUser(details.review.decided_by).full_name }}
        </p>
        <p v-if="details.review.decision_note" class="mt-1 whitespace-pre-wrap text-ink-gray-7">
          {{ details.review.decision_note }}
        </p>
      </div>
      <Button v-else-if="reviewError" @click="loadReview()">Refresh review</Button>
    </template>
  </ModerationDialog>
</template>
<script setup lang="ts">
import CensoredText from '@/components/CensoredText.vue'
import { computed, provide, ref, watch } from 'vue'
import {
  Avatar,
  Badge,
  Button,
  Checkbox,
  ErrorMessage,
  Select,
  Textarea,
  Tooltip,
  call,
  dayjsLocal,
} from 'frappe-ui'
import EmptyStateBox from './EmptyStateBox.vue'
import ModerationPager from './moderation/ModerationPager.vue'
import ModerationRow from './moderation/ModerationRow.vue'
import ModerationDialog from './ModerationDialog.vue'
import CommentEditor from '@/components/editor/CommentEditor.vue'
import { threadPollsKey } from '@/components/PollBlock/poll-draft'
import { useUser } from '@/data/users'
import { getCommunity } from '@/data/communities'
import { ALL_COMMUNITIES, communityScope } from '@/data/moderationActivity'
import { reloadDiscussionLists } from '@/data/discussions'
import { extractServerMessage } from '@/utils'
import type { Review, ReviewDetails as Details } from '@/data/reporting'
const props = defineProps<{ communityId: string; dialogOnly?: boolean }>()
const emit = defineEmits<{ changed: [] }>()
const showReview = ref(false)
const isAll = computed(() => props.communityId === ALL_COMMUNITIES)
const reviewCommunity = ref('')
const selected = ref(new Map<string, string>())
const unselected = computed(() => items.value.filter((item) => !selected.value.has(item.name)))
const pageHasSelection = computed(() => items.value.some((item) => selected.value.has(item.name)))
const pageSelected = computed(() => items.value.length > 0 && unselected.value.length === 0)
// The checkbox reports its value as a boolean, a number or nothing.
function toggleSelection(item: Review, checked: boolean | number | undefined) {
  if (!checked) selected.value.delete(item.name)
  else if (selected.value.size < 50) select(item)
}
function select(item: Review) {
  selected.value.set(item.name, item.community || props.communityId)
}
function rowClick(item: Review, event: MouseEvent) {
  const inSelectZone = (event.target as HTMLElement).closest('[data-select-zone]')
  if (status.value === 'Pending' && (selected.value.size || inSelectZone)) {
    toggleSelection(item, !selected.value.has(item.name))
  } else {
    openReview(item)
  }
}
function selectPage() {
  if (selected.value.size + unselected.value.length > 50) return
  for (const item of items.value) select(item)
}
function togglePageSelection() {
  if (pageSelected.value) {
    for (const item of items.value) selected.value.delete(item.name)
  } else {
    selectPage()
  }
}
const status = ref('Pending'),
  sortBy = ref('recent'),
  start = ref(0),
  hasMore = ref(false),
  loading = ref(false)
const items = ref<Review[]>([]),
  error = ref<unknown>(null)
// Up to two reasons fit; with more, show the most reported and list the rest in a tooltip.
function topReasons(item: Review) {
  const sorted = [...item.report_reasons].sort((a, b) => b.count - a.count)
  const visible = sorted.length > 2 ? 1 : 2
  return {
    shown: sorted.slice(0, visible),
    more: sorted
      .slice(visible)
      .map(({ reason, count }) => (count > 1 ? `${reason} ×${count}` : reason)),
  }
}
const sortOptions = [
  { label: 'Recent', value: 'recent' },
  { label: 'Most reported', value: 'most_reported' },
]
const selectedReport = ref('')
const view = ref('current')
const evidenceLoading = ref(false)
const activeReport = computed(
  () => details.value?.reports.find((report) => report.name === selectedReport.value),
)
const reportIndex = computed(
  () => details.value?.reports.findIndex((report) => report.name === selectedReport.value) ?? 0,
)
const reportPosition = computed(() => reportStart.value + reportIndex.value + 1)
async function stepReport(delta: number) {
  const next = details.value?.reports[reportIndex.value + delta]
  if (next) {
    selectedReport.value = next.name
    view.value = 'current'
    return
  }
  reportStart.value += delta * 40
  await loadReview()
  if (delta < 0) selectedReport.value = details.value?.reports.at(-1)?.name || ''
}
const contentKind = computed(() =>
  details.value?.current.doctype === 'GP Comment' ? 'reply' : 'discussion',
)
const shownTitle = computed(() => {
  if (view.value === 'reported' && details.value?.evidence?.reported_title) {
    return details.value.evidence.reported_title
  }
  return details.value?.current.discussion_title || ''
})
const noteOpen = ref(false)
function toggleNote() {
  noteOpen.value = !noteOpen.value
  if (!noteOpen.value) note.value = ''
}
const visibleText: Record<string, [string, string]> = {
  Dismiss: ['Dismiss', 'No action, the post stays'],
  Uphold: ['Uphold', 'Accept, keep the post visible'],
  Hide: ['Hide', 'Hide the post, can be restored'],
  'Delete Spam': ['Delete Spam', 'Remove as spam, can be restored'],
}
// On a post hidden automatically, Dismiss restores it and the other decisions keep it hidden (D85).
const autoHiddenText: Record<string, [string, string]> = {
  Dismiss: ['Dismiss and restore', 'Show the post again'],
  Uphold: ['Uphold', 'Accept, keep the post hidden'],
  Hide: ['Hide', 'Keep hidden, can be restored'],
  'Delete Spam': ['Delete Spam', 'Remove as spam, can be restored'],
}
const decisionText = computed(() =>
  details.value?.current.auto_hidden ? autoHiddenText : visibleText,
)
const decisionOptions = computed(() =>
  Object.entries(decisionText.value).map(([value, [label, description]]) => ({
    label,
    value,
    description,
  })),
)
type AutoHideSettings = {
  enabled: number
  threshold: number
  levels_enabled: boolean
  can_edit: boolean
}
const autoHide = ref<AutoHideSettings | null>(null)
// Weights show while auto-hide runs, and on any post it already hid.
const showWeights = computed(() =>
  Boolean(details.value?.auto_hide.active || details.value?.review.auto_hidden),
)
async function loadAutoHide() {
  const community = props.communityId
  autoHide.value = null
  try {
    const result = await call<AutoHideSettings>('gameplan.auto_hide.get_settings', { community })
    if (community === props.communityId) autoHide.value = result
  } catch {
    // The status line is a hint. The queue works without it.
  }
}
watch(
  () => props.communityId,
  () => !props.dialogOnly && !isAll.value && loadAutoHide(),
  { immediate: true },
)
const details = ref<Details | null>(null),
  reviewError = ref<unknown>(null)
const active = ref(''),
  reportStart = ref(0),
  decision = ref('Dismiss'),
  note = ref(''),
  resolving = ref(false)
provide(threadPollsKey, {
  polls: {
    get data() {
      return details.value?.polls ?? []
    },
    get loading() {
      return !details.value
    },
  },
  space: () => null,
  readOnlyMode: () => true,
})
let request = 0
async function load() {
  const current = ++request
  items.value = []
  error.value = null
  loading.value = true
  try {
    const result = await call<{ items: Review[]; has_more: boolean }>('gameplan.reporting.queue', {
      ...communityScope(props.communityId),
      status: status.value,
      sort_by: sortBy.value,
      start: start.value,
    })
    if (current === request) {
      items.value = result.items
      hasMore.value = result.has_more
    }
  } catch (e) {
    if (current === request) error.value = e
  } finally {
    if (current === request) loading.value = false
  }
}
watch(
  [() => props.communityId, status],
  () => {
    start.value = 0
    selected.value.clear()
    showReview.value = false
    if (!props.dialogOnly) load()
  },
  { immediate: true },
)
watch(sortBy, () => {
  start.value = 0
  load()
})
function changePage(delta: number) {
  start.value += delta
  load()
}
type ReviewRef = Pick<Review, 'name'> & { community?: string | null }
type Draft = { decision: string; note: string; noteOpen: boolean }
const queue = ref<ReviewRef[]>([])
const queuePosition = ref(0)
const drafts = new Map<string, Draft>()
const decided = new Set<string>()
function reviewSelected() {
  queue.value = [...selected.value].map(([name, community]) => ({ name, community }))
  drafts.clear()
  decided.clear()
  showQueued(0)
}
function showQueued(position: number) {
  queuePosition.value = position
  const item = queue.value[position]
  showItem(item)
  const draft = drafts.get(item.name)
  if (!draft) return
  decision.value = draft.decision
  note.value = draft.note
  noteOpen.value = draft.noteOpen
}
function stepQueue(delta: number) {
  drafts.set(active.value, {
    decision: decision.value,
    note: note.value,
    noteOpen: noteOpen.value,
  })
  showQueued(queuePosition.value + delta)
}
function nextUndecided() {
  const after = queue.value.findIndex(
    (item, position) => position > queuePosition.value && !decided.has(item.name),
  )
  return after >= 0 ? after : queue.value.findIndex((item) => !decided.has(item.name))
}
function openReview(item: ReviewRef) {
  queue.value = []
  showItem(item)
}
function showItem(item: ReviewRef) {
  active.value = item.name
  reviewCommunity.value = item.community || props.communityId
  note.value = ''
  noteOpen.value = false
  decision.value = 'Dismiss'
  reportStart.value = 0
  details.value = null
  selectedReport.value = ''
  view.value = 'current'
  showReview.value = true
  loadReview()
}
defineExpose({ openReview })
let detailRequest = 0
async function loadReview(report = '') {
  const current = ++detailRequest
  evidenceLoading.value = true
  reviewError.value = null
  try {
    const result = await call<Details>('gameplan.reporting.detail', {
      community: reviewCommunity.value,
      review: active.value,
      start: reportStart.value,
      report,
    })
    if (current === detailRequest) {
      details.value = result
      selectedReport.value = report || result.reports[0]?.name || ''
      view.value = report ? 'reported' : 'current'
      if (queue.value.length && result.review.status !== 'Pending') {
        decided.add(active.value)
        selected.value.delete(active.value)
      }
    }
  } catch (e) {
    if (current === detailRequest) reviewError.value = e
  } finally {
    if (current === detailRequest) evidenceLoading.value = false
  }
}
async function resolve() {
  if (!details.value) return
  resolving.value = true
  reviewError.value = null
  const index = items.value.findIndex((item) => item.name === active.value)
  try {
    await call('gameplan.reporting.resolve', {
      community: reviewCommunity.value,
      review: active.value,
      decision: decision.value,
      note: note.value,
      expected_version: details.value.current.version,
    })
    selected.value.delete(active.value)
    reloadDiscussionLists()
    emit('changed')
    await load()
    if (queue.value.length) {
      decided.add(active.value)
      const position = nextUndecided()
      if (position >= 0) showQueued(position)
      else showReview.value = false
      return
    }
    const next = index < 0 ? undefined : items.value[index] || items.value.at(-1)
    if (next) openReview(next)
    else showReview.value = false
  } catch (e) {
    reviewError.value = e
  } finally {
    resolving.value = false
  }
}
</script>
