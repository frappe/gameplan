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
      class="pb-3 text-p-sm text-ink-gray-6"
      data-testid="auto-hide-status"
    >
      <template v-if="autoHide.enabled && autoHide.levels_enabled">
        Auto-hide is on. A post is hidden until review once its spam and abuse reports add up to
        {{ autoHide.threshold }}.
      </template>
      <template v-else>Auto-hide is paused while trust levels are off.</template>
      <template v-if="!autoHide.can_edit"> Community admins change it.</template>
    </p>
    <div v-if="status === 'Pending' && !isAll && items.length" class="flex h-11 items-center gap-3">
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
        <Button variant="solid" @click="showBulk = true">Review selected</Button>
      </template>
    </div>
    <ErrorMessage
      v-if="error"
      class="py-3"
      :message="extractServerMessage(error) || 'Could not load reports'"
    />
    <p v-if="loading" role="status" class="py-6 text-base text-ink-gray-5">Loading reports…</p>
    <div v-else-if="items.length" class="border-t border-outline-gray-1">
      <ModerationRow
        v-for="item in items"
        :key="item.name"
        class="cursor-pointer px-3"
        :class="
          showReview && active === item.name ? 'bg-surface-gray-3' : 'hover:bg-surface-gray-1'
        "
        @click="rowClick(item, $event)"
      >
        <template v-if="status === 'Pending' && !isAll" #select>
          <span class="flex" @click.stop>
            <Checkbox
              size="sm"
              :model-value="selected.has(item.name)"
              :disabled="selected.size >= 50 && !selected.has(item.name)"
              :aria-label="`Select ${item.reference_doctype === 'GP Comment' ? 'reply' : 'discussion'} #${
                item.reference_name
              }`"
              @update:model-value="toggleSelection(item.name, $event)"
            />
          </span>
        </template>
        <template #lead>
          <Avatar
            v-if="item.author"
            :image="useUser(item.author).user_image"
            :label="useUser(item.author).full_name"
            size="md"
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
    <ModerationEmpty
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
    <BulkReportReview
      :key="communityId"
      v-model:open="showBulk"
      :community-id="communityId"
      :reviews="[...selected]"
      @inspect="openReview"
      @complete="bulkComplete"
    />
  </template>
  <ModerationDialog
    v-model:open="showReview"
    title="Review reports"
    :busy="resolving"
    :content-key="`${view}-${selectedReport}-${details?.current.version}`"
  >
    <template v-if="details" #sidebar>
      <div class="flex flex-col gap-5">
        <section
          v-if="showWeights"
          class="space-y-1"
          aria-label="Report weight"
          data-testid="report-weight"
        >
          <p class="text-base-semibold">
            Report weight {{ details.review.report_weight || 0 }} of
            {{ details.auto_hide.threshold }}
          </p>
          <p class="text-p-sm text-ink-gray-6">
            <template v-if="details.review.auto_hidden && details.current.auto_hidden">
              The post was hidden automatically and is waiting for your decision.
            </template>
            <template v-else-if="details.review.auto_hidden">
              The post was hidden automatically.
            </template>
            <template v-else>Spam and Abuse reports add their reporter's weight.</template>
          </p>
        </section>
        <Select
          v-if="details.reports.length > 1"
          v-model="selectedReport"
          label="Report"
          :options="reportOptions"
          @update:model-value="view = 'current'"
        />
        <section
          v-if="activeReport"
          class="rounded-5 border border-outline-gray-3 bg-surface-gray-2 p-4"
          aria-label="Reporter feedback"
        >
          <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <p class="text-base-semibold">{{ activeReport.reason }}</p>
            <p class="text-p-sm text-ink-gray-6">
              {{
                activeReport.automatic_rule ? 'Watched word' : useUser(activeReport.owner).full_name
              }}
              ·
              <time :title="dayjsLocal(activeReport.creation).format('D MMM YYYY [at] h:mm A')">{{
                dayjsLocal(activeReport.creation).format('D MMM YYYY')
              }}</time>
              <span
                v-if="showWeights"
                :title="activeReport.weight ? undefined : 'Does not count toward auto-hide'"
              >
                · {{ activeReport.weight ? `Weight ${activeReport.weight}` : 'No weight' }}</span
              >
            </p>
          </div>
          <p class="mt-3 whitespace-pre-wrap break-words text-base text-ink-gray-9">
            {{ activeReport.note || 'No additional note.' }}
          </p>
        </section>
        <div v-if="reportStart || details.has_more" class="flex gap-2">
          <Button v-if="reportStart" @click="reportPage(-40)">Previous reports</Button>
          <Button v-if="details.has_more" @click="reportPage(40)">More reports</Button>
        </div>
      </div>
    </template>
    <template v-if="details" #decision>
      <div class="flex flex-col gap-5">
        <template v-if="details.review.status === 'Pending'">
          <Select
            v-model="decision"
            label="Decision"
            :disabled="resolving || evidenceLoading"
            :options="decisionOptions"
            :description="decisionText[decision]?.[1]"
          />
          <Textarea
            v-model="note"
            label="Decision note"
            :maxlength="500"
            required
            :disabled="resolving"
          />
        </template>
        <div v-else class="space-y-2 text-base">
          <p class="text-base-medium">
            {{ details.review.decision }} by {{ useUser(details.review.decided_by).full_name }}
          </p>
          <p class="whitespace-pre-wrap text-ink-gray-7">{{ details.review.decision_note }}</p>
        </div>
      </div>
    </template>
    <template v-if="details">
      <div class="mb-5 flex flex-wrap items-center justify-between gap-3">
        <p class="text-base text-ink-gray-6">
          {{
            view === 'reported'
              ? 'Reported version'
              : details.current.auto_hidden
                ? 'Hidden post'
                : 'Current post'
          }}
          ·
          {{ useUser(details.current.owner).full_name }}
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
      <h3 class="mb-5 text-xl-semibold">
        {{ view === 'reported' ? details.evidence?.reported_title : details.current.title }}
      </h3>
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
      <Button v-if="reviewError" @click="loadReview()">Refresh review</Button>
      <Button
        v-if="details?.review.status === 'Pending'"
        variant="solid"
        :loading="resolving"
        :disabled="!note.trim() || !decision || evidenceLoading"
        @click="resolve"
        >{{ decisionText[decision]?.[0] || 'Resolve review' }}</Button
      >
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
import ModerationEmpty from './moderation/ModerationEmpty.vue'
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
import BulkReportReview from './BulkReportReview.vue'
import type { Review, ReviewDetails as Details } from '@/data/reporting'
const props = defineProps<{ communityId: string; dialogOnly?: boolean }>()
const emit = defineEmits<{ changed: [] }>()
const showReview = ref(false)
const isAll = computed(() => props.communityId === ALL_COMMUNITIES)
const reviewCommunity = ref('')
const selected = ref(new Set<string>())
const showBulk = ref(false)
const unselected = computed(() => items.value.filter((item) => !selected.value.has(item.name)))
const pageHasSelection = computed(() => items.value.some((item) => selected.value.has(item.name)))
const pageSelected = computed(() => items.value.length > 0 && unselected.value.length === 0)
// The checkbox reports its value as a boolean, a number or nothing.
function toggleSelection(name: string, checked: boolean | number | undefined) {
  if (!checked) selected.value.delete(name)
  else if (selected.value.size < 50) selected.value.add(name)
}
function rowClick(item: Review, event: MouseEvent) {
  const inSelectZone = (event.target as HTMLElement).closest('[data-select-zone]')
  if (status.value === 'Pending' && !isAll.value && (selected.value.size || inSelectZone)) {
    toggleSelection(item.name, !selected.value.has(item.name))
  } else {
    openReview(item)
  }
}
function selectPage() {
  if (selected.value.size + unselected.value.length > 50) return
  for (const item of items.value) selected.value.add(item.name)
}
function togglePageSelection() {
  if (pageSelected.value) {
    for (const item of items.value) selected.value.delete(item.name)
  } else {
    selectPage()
  }
}
function bulkComplete() {
  selected.value.clear()
  reloadDiscussionLists()
  emit('changed')
  load()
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
const activeReport = computed(() =>
  details.value?.reports.find((report) => report.name === selectedReport.value),
)
const reportOptions = computed(
  () =>
    details.value?.reports.map((report) => ({
      label: `${report.reason} · ${
        report.automatic_rule ? 'Watched word' : useUser(report.owner).full_name
      }${showWeights.value && report.weight ? ` · weight ${report.weight}` : ''}`,
      value: report.name,
    })) || [],
)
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
    showBulk.value = false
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
function openReview(item: Pick<Review, 'name'> & { community?: string | null }) {
  active.value = item.name
  reviewCommunity.value = item.community || props.communityId
  note.value = ''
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
    }
  } catch (e) {
    if (current === detailRequest) reviewError.value = e
  } finally {
    if (current === detailRequest) evidenceLoading.value = false
  }
}
function reportPage(delta: number) {
  reportStart.value += delta
  loadReview()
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
