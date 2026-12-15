<template>
  <div class="relative">
    <DefinePollActions>
      <Button
        v-if="!embedded && canStopPoll"
        variant="ghost"
        icon-left="lucide-minus-circle"
        @click="stopPoll"
      >
        End poll
      </Button>
      <Button
        v-if="!embedded && !_poll.anonymous && !isAnonymousVisitor()"
        variant="ghost"
        @click="showDialog = true"
      >
        <template #prefix>
          <span class="lucide-bar-chart-2 size-4 -rotate-90" aria-hidden="true" />
        </template>
        Results
      </Button>
      <Tooltip v-else-if="!embedded && !canStopPoll" text="This is a poll">
        <span class="lucide-bar-chart-2 h-4 w-4 -rotate-90" />
      </Tooltip>
      <Dropdown
        v-if="dropdownOptions.some((option) => option.condition())"
        align="end"
        :button="{
          icon: 'lucide-more-horizontal',
          variant: 'ghost',
          label: 'Poll options',
        }"
        :options="dropdownOptions"
      />
    </DefinePollActions>
    <div
      v-if="highlight"
      class="absolute inset-0 translate-y- z-[5] rounded-4 border-2 -mx-4 -mb-4 mt-11 pointer-events-none"
    />
    <!-- Mirrors the comment header (Comment.vue). Two parts matter and both were missing:
         `z-[1]`, or the option rows (positioned so the result bar can fill behind them)
         paint over this header; and `sm:pt-14`, which pads the pinned header out to the
         app header's height so scrolled-up content is masked rather than showing through
         the strip above it. The previous `pt-15` was not a real utility, so it did nothing. -->
    <div
      v-if="!embedded"
      class="sticky -top-px z-[1] -mx-2 flex items-center bg-surface-base px-2 pb-2 pt-2 text-base text-ink-gray-8 sm:top-0 sm:pt-14"
    >
      <UserProfileLink class="me-3" :user="owner.name">
        <UserAvatarWithHover :user="owner.name" size="lg" />
      </UserProfileLink>
      <div class="md:flex md:items-center">
        <UserProfileLink class="font-medium hover:text-ink-gray-9" :user="owner.name">
          {{ owner.full_name }}
          <span class="hidden md:inline">&nbsp;&middot;&nbsp;</span>
        </UserProfileLink>
        <div>
          <Tooltip :text="fullTimestamp(_poll.creation)">
            <time class="text-ink-gray-5" :datetime="_poll.creation">
              {{ relativeTimestamp(_poll.creation) }}
            </time>
          </Tooltip>
        </div>
      </div>
      <div class="ms-auto flex items-center space-x-2">
        <ReusePollActions />
      </div>
      <StickyRowFade />
    </div>
    <div class="flex items-center gap-2">
      <div class="flex-1 text-base-semibold text-ink-gray-8">{{ _poll.title }}</div>
      <div v-if="embedded" class="flex items-center space-x-2">
        <ReusePollActions />
      </div>
    </div>
    <div class="mt-1 text-sm text-ink-gray-5">
      <span v-if="_poll.multiple_answers"> Multiple answers &middot; </span>
      <span v-if="_poll.anonymous"> Anonymous &middot; </span>
      <span>{{ totalLabel }}</span>
      <span v-if="_poll.stopped_at">
        &middot;
        <Tooltip :text="fullTimestamp(_poll.stopped_at)"
          ><span>{{ stopTime }}</span></Tooltip
        >
      </span>
    </div>
    <!-- Twitter-style: once results are visible the row itself becomes the bar, with the
         share filled in behind the label. Capped to a readable measure — a bar spanning
         the full thread width reads as a progress indicator, not a share of the vote. -->
    <!-- A single-answer poll is a radiogroup, so the group owns the row spacing; a
         multiple-answer poll is a plain list of independent checkboxes and spaces
         itself. -->
    <component
      :is="isSingleChoice ? RadioGroup : 'div'"
      v-bind="optionGroupProps"
      class="my-4 max-w-sm"
      :class="{ 'space-y-1.5': !isSingleChoice }"
    >
      <div
        v-for="option in _poll.options"
        :key="option.idx"
        class="relative overflow-hidden rounded-4"
        :class="embedded ? 'bg-surface-gray-1' : '-mx-2'"
        :data-poll-option="option.title"
      >
        <div
          v-if="showResults"
          class="absolute inset-y-0 left-0 rounded-4 transition-[width] duration-500 ease-out"
          :class="isVotedByUser(option.title) ? 'bg-surface-gray-4' : 'bg-surface-gray-2'"
          :style="{ width: `${option.percentage || 0}%` }"
          aria-hidden="true"
        />
        <div class="relative flex h-7 items-center justify-between gap-3 px-2">
          <!-- One answer per voter is a radio, not a tick: picking an option replaces
               the previous answer and there is nothing to clear, which is exactly what
               a radio offers and a checkbox does not. Clearing a single answer is the
               "Retract vote" item in the poll menu.

               Radio sizes the circle and the label as flex items that grow to their
               content, so a long option would run past the row instead of truncating in
               it: the classes unlock the shrink chain down to the label, then give the
               label the width its own truncation measures against. -->
          <Radio
            v-if="isSingleChoice"
            :id="optionId(option)"
            :value="option.title"
            class="min-w-0 [&>span:last-child]:min-w-0 [&_[data-slot=label]]:w-full"
          >
            <template #label>
              <span
                class="block truncate text-ink-gray-8"
                :class="{ 'font-medium': isVotedByUser(option.title) }"
              >
                {{ option.title }}
              </span>
            </template>
          </Radio>
          <!-- Checkbox's own label is top-aligned to the first line of a wrapping label,
               which leaves the box high against a single-line one. Pair it with our own
               <label for> instead so the row can centre them. -->
          <div v-else class="flex min-w-0 items-center gap-2">
            <Checkbox
              size="md"
              :id="optionId(option)"
              :model-value="selectedAnswers[option.title] ?? false"
              :disabled="isOptionDisabled"
              :aria-label="option.title"
              @update:model-value="toggleOption(option, Boolean($event))"
            />
            <label
              :for="optionId(option)"
              class="truncate text-base leading-6 text-ink-gray-8 select-none"
              :class="[
                isOptionDisabled ? 'cursor-default' : 'cursor-pointer',
                { 'font-medium': isVotedByUser(option.title) },
              ]"
            >
              {{ option.title }}
            </label>
          </div>
          <span v-if="showResults" class="shrink-0 text-sm leading-6 tabular-nums text-ink-gray-7">
            {{ formatPercentage(option.percentage) }}%
          </span>
        </div>
      </div>
    </component>
    <!-- The tick moves optimistically, so a rejected vote has to say why it snapped back. -->
    <ErrorMessage class="-mt-2 mb-3" :message="voteError" />
    <Button
      v-if="embedded && !isAnonymousVisitor() && !_poll.anonymous"
      class="-mt-2"
      variant="ghost"
      @click="showDialog = true"
    >
      Show results
    </Button>
    <Button
      v-if="embedded && !isStopped && isAnonymousVisitor()"
      class="-mt-2 mb-3"
      size="sm"
      label="Log in to vote"
      @click="goToLogin"
    />
    <div v-if="!embedded" class="mt-3 flex flex-wrap items-center justify-between gap-2">
      <Reactions doctype="GP Poll" :name="poll.name" :read-only-mode="readOnlyMode" />
      <Button
        v-if="!isStopped && isAnonymousVisitor()"
        size="sm"
        label="Log in to vote"
        @click="goToLogin"
      />
    </div>
    <PollEndDialog
      v-model="showEndTime"
      :initial="_poll.stopped_at"
      :loading="pollResource.scheduleEnd.loading || pollResource.unscheduleEnd.loading"
      :submit-error="endTimeError"
      @schedule="setEndTime"
      @clear="setEndTime(null)"
    />
    <!-- A long voter list needs its own scroll area on a phone, which the bottom sheet has. -->
    <component :is="isMobile ? BottomSheet : Dialog" title="Poll results" v-model:open="showDialog">
      <div :class="{ 'px-4 pb-6': isMobile }">
        <h2 class="text-lg-medium text-ink-gray-8">{{ _poll.title }}</h2>
        <div v-if="!pollResults" class="text-base text-ink-gray-6 mt-2">No votes yet</div>
        <div class="mt-6 space-y-6">
          <div v-for="option in pollResults" :key="option.title">
            <div class="flex items-center mb-2">
              <h3 class="text-base-medium text-ink-gray-8">{{ option.title }}</h3>
              <div class="mx-2 flex-1 border-b border-outline-gray-2"></div>
              <div class="text-base text-ink-gray-5">
                {{ option.votes }} {{ option.votes === 1 ? 'vote' : 'votes' }}
              </div>
              <div class="ms-1 text-base text-ink-gray-5">({{ option.percentage }}%)</div>
            </div>
            <div class="space-y-2">
              <div class="flex" v-for="voter in option.voters" :key="voter.name">
                <UserProfileLink :user="voter.name">
                  <div class="flex items-center space-x-2">
                    <UserAvatar size="sm" :user="voter.name" />
                    <span class="text-base text-ink-gray-8">{{ voter.full_name }}</span>
                  </div>
                </UserProfileLink>
              </div>
            </div>
          </div>
        </div>
      </div>
    </component>
  </div>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { createReusableTemplate, useTimestamp } from '@vueuse/core'
import {
  BottomSheet,
  Checkbox,
  Dropdown,
  Dialog,
  ErrorMessage,
  Radio,
  RadioGroup,
  Tooltip,
  dayjsLocal,
  dialog,
  useDoc,
} from 'frappe-ui'
import type { RadioValue } from 'frappe-ui'
import UserAvatar from './UserAvatar.vue'
import UserAvatarWithHover from './UserAvatarWithHover.vue'
import UserProfileLink from './UserProfileLink.vue'
import {
  copyToClipboard,
  endTimeLabel,
  errorText,
  fullTimestamp,
  relativeTimestamp,
  timeAgo,
} from '@/utils'
import { confirmDelete } from '@/utils/confirmDelete'
import PollEndDialog from './PollEndDialog.vue'
import Reactions from './Reactions.vue'
import { useIsMobile } from '@/utils/useIsMobile'
import StickyRowFade from './StickyRowFade.vue'
import { useUser, useSessionUser } from '@/data/users'
import { canDeleteContent } from '@/utils/permissions'
import type { GPPoll, GPPollOption } from '@/types/doctypes'
import type { Space } from '@/data/spaces'
import { onDocEvent, subscribeToDoc, type DocRoomEvents } from '@/socket'
import { isAnonymousVisitor, loginUrl } from '@/utils/publicAccess'

interface Props {
  poll: GPPoll
  highlight?: boolean
  // Space the poll's discussion belongs to, for community-admin moderation.
  space?: Space | null
  // Archived space or site-wide read-only: the poll is visible but inert.
  readOnlyMode?: boolean
  embedded?: boolean
}

interface PollMethods {
  submitVote(params: { option: string }): void
  retractVote(params: { option?: string }): void
  stopPoll(): void
  scheduleEnd(params: { ends_at: string }): void
  unscheduleEnd(): void
}

const props = withDefaults(defineProps<Props>(), {
  highlight: false,
  space: null,
  readOnlyMode: false,
  embedded: false,
})

const [DefinePollActions, ReusePollActions] = createReusableTemplate()
const showDialog = ref(false)
const showEndTime = ref(false)
const endTimeError = ref('')
// Closes the card when its end time passes while it is on screen. It ticks only while
// the poll has an end time still to come (see the watch below isStopped).
const {
  timestamp: clock,
  pause: pauseClock,
  resume: resumeClock,
} = useTimestamp({ interval: 1000, controls: true, immediate: false })
const isMobile = useIsMobile()
const sessionUser = useSessionUser()
const selectedAnswers = reactive<Record<string, boolean>>({})
// An anonymous vote records the voter but not their choice, so the server can never tell
// us which option to tick. Remember it for this mount so the poll doesn't look untouched
// the instant after you vote; it is gone on the next load, which is the point of anonymity.
const anonymousChoice = ref<string | null>(null)
let voteQueue: Promise<void> = Promise.resolve()
let clickCount = 0

const pollResource = useDoc<GPPoll, PollMethods>({
  doctype: 'GP Poll',
  name: () => String(props.poll.name),
  methods: {
    submitVote: 'submit_vote',
    stopPoll: 'stop_poll',
    scheduleEnd: 'schedule_end',
    unscheduleEnd: 'unschedule_end',
    retractVote: 'retract_vote',
  },
})

const _poll = computed(() => pollResource.doc || props.poll)
const owner = computed(() => useUser(_poll.value.owner))
const participated = computed(
  () =>
    !isAnonymousVisitor() &&
    Boolean(_poll.value.votes?.length) &&
    _poll.value.votes.some((vote) => vote.user === sessionUser.name),
)
const voteError = computed(() => {
  const { submitVote, retractVote } = pollResource
  if (submitVote.error) return errorText(submitVote.error, 'Could not save your vote.')
  if (retractVote.error) return errorText(retractVote.error, 'Could not retract your vote.')
  return undefined
})
// An anonymous poll records that you voted but not what you chose, so there is no answer
// to replace or retract: that vote is final. Every other poll lets you change your mind.
const voteIsFinal = computed(() => Boolean(_poll.value.anonymous) && participated.value)
// Tallies stay hidden until the viewer has skin in the game, so early voters can't
// be nudged by the running result. A stopped poll has nothing left to influence.
const showResults = computed(
  () => participated.value || isStopped.value || props.readOnlyMode || isAnonymousVisitor(),
)
// Deliberately not disabled while a vote is in flight: the tick updates optimistically,
// so greying every option for the round trip just makes a click flicker. Overlapping
// clicks are handled by queueing them instead (see queueVote).
const isOptionDisabled = computed(
  () => isStopped.value || props.readOnlyMode || voteIsFinal.value || isAnonymousVisitor(),
)
const isSingleChoice = computed(() => !_poll.value.multiple_answers)
// The radiogroup reads the same map the checkboxes do, so an optimistic pick and the
// snap-back after a rejected vote behave identically for both controls.
const selectedOption = computed(() =>
  Object.keys(selectedAnswers).find((title) => selectedAnswers[title]),
)
const optionGroupProps = computed(() =>
  isSingleChoice.value
    ? {
        size: 'md',
        modelValue: selectedOption.value,
        disabled: isOptionDisabled.value,
        'onUpdate:modelValue': (value: RadioValue) => selectOption(String(value)),
      }
    : {},
)
const canDeletePoll = computed(() => canDeleteContent(_poll.value, props.space, sessionUser))
const isStopped = computed(() => {
  const { stopped_at } = _poll.value
  if (!stopped_at) return false
  // The clock ticks once a second and is paused when no end time is pending, so a poll
  // stopped just now would read as open until the next tick. Date.now() covers that gap.
  return dayjsLocal(stopped_at).valueOf() <= Math.max(clock.value, Date.now())
})
watch(
  () => Boolean(_poll.value.stopped_at) && !isStopped.value,
  (endsLater) => (endsLater ? resumeClock() : pauseClock()),
  { immediate: true },
)
const canStopPoll = computed(() => !isStopped.value && !props.readOnlyMode && canDeletePoll.value)
const totalLabel = computed(() => {
  const total = _poll.value.total_votes || 0
  if (!_poll.value.multiple_answers) {
    return `${total} ${total === 1 ? 'vote' : 'votes'}`
  }

  if (isAnonymousVisitor()) {
    return `${total} ${total === 1 ? 'answer' : 'answers'}`
  }

  const voters = new Set(_poll.value.votes.map((vote) => vote.user)).size
  return `${total} ${total === 1 ? 'answer' : 'answers'} from ${voters} ${
    voters === 1 ? 'person' : 'people'
  }`
})
const stopTime = computed(() => {
  const timestamp = _poll.value.stopped_at
  if (!timestamp) return ''
  if (!isStopped.value) return `Ends ${endTimeLabel(timestamp)}`
  if (dayjsLocal().diff(dayjsLocal(timestamp), 'day') < 7) {
    return `Ended ${timeAgo(timestamp)}`
  }
  if (dayjsLocal().diff(dayjsLocal(timestamp), 'year') < 1) {
    return `Ended at ${dayjsLocal(timestamp).format('D MMM, h:mm A')}`
  }
  return `Ended at ${dayjsLocal(timestamp).format('D MMM YYYY, h:mm A')}`
})
const pollResults = computed(() => {
  if (!pollResource.doc || _poll.value.anonymous) return null
  return _poll.value.options.map((option) => ({
    title: option.title,
    votes: option.votes,
    percentage: option.percentage,
    voters: _poll.value.votes
      .filter((vote) => vote.option === option.title)
      .map((vote) => useUser(vote.user)),
  }))
})
const dropdownOptions = computed(() => [
  {
    label: _poll.value.stopped_at ? 'Change end time…' : 'Set end time…',
    icon: 'lucide-clock',
    condition: () => canStopPoll.value,
    onClick: () => {
      endTimeError.value = ''
      showEndTime.value = true
    },
  },
  {
    label: 'End poll…',
    icon: 'lucide-minus-circle',
    condition: () => props.embedded && canStopPoll.value,
    onClick: stopPoll,
  },
  {
    label: 'Retract vote',
    icon: 'lucide-corner-up-left',
    condition: () =>
      !props.readOnlyMode &&
      !_poll.value.anonymous &&
      !_poll.value.multiple_answers &&
      participated.value &&
      !isStopped.value,
    onClick: () => {
      dialog.confirm({
        title: 'Retract your vote?',
        message: 'Your vote will be removed. You can vote again while the poll is open.',
        confirmLabel: 'Retract vote',
        onConfirm: () => retractVote(),
      })
    },
  },
  {
    label: 'Copy link',
    icon: 'lucide-link',
    condition: () => !props.embedded,
    onClick: copyLink,
  },
  {
    label: 'Delete…',
    icon: 'lucide-trash',
    theme: 'red' as const,
    condition: () => !props.embedded && !props.readOnlyMode && canDeletePoll.value,
    onClick: () => {
      confirmDelete({
        title: 'Delete this poll?',
        message: "The poll and all its votes will be deleted. This can't be undone.",
        onDelete: () => pollResource.delete.submit(),
      })
    },
  },
])

watch(
  () => _poll.value.votes.map((vote) => `${vote.user}:${vote.option}`).join('|'),
  syncSelectedAnswers,
  { immediate: true },
)

let unsubscribeFromPoll: (() => void) | null = null
let stopPollUpdates: (() => void) | null = null
onMounted(() => {
  unsubscribeFromPoll = subscribeToDoc('GP Poll', String(props.poll.name))
  stopPollUpdates = onDocEvent('doc_update', handlePollUpdate)
})
onUnmounted(() => {
  stopPollUpdates?.()
  unsubscribeFromPoll?.()
})

async function handlePollUpdate(data: DocRoomEvents['doc_update']) {
  if (data.doctype === 'GP Poll' && String(data.name) === String(props.poll.name)) {
    await reloadPoll()
  }
}

/** Picking a radio always casts a vote: a radiogroup cannot clear itself, so the only
 *  way out of an answer is the "Retract vote" menu item. */
function selectOption(title: string) {
  const option = _poll.value.options.find((o) => o.title === title)
  if (option) toggleOption(option, true)
}

/**
 * Both controls vote through here. What differs is what a pick means: on a
 * multiple-answer poll each option stands alone and can be cleared, on a single-answer
 * poll picking a new option replaces the previous answer, and an anonymous vote is
 * confirmed once and never changed.
 */
async function toggleOption(option: GPPollOption, checked: boolean) {
  // Drive the tick from our own state rather than the checkbox's: a cancelled dialog or a
  // rejected request has to snap it back, and syncSelectedAnswers is the one thing that
  // knows what the server actually recorded.
  if (checked && !_poll.value.multiple_answers) {
    // One answer per voter, so the previous tick has to clear the moment the new one
    // lands — submit_vote drops it server-side, but not until the round trip returns.
    for (const title of Object.keys(selectedAnswers)) selectedAnswers[title] = false
  }
  selectedAnswers[option.title] = checked
  const click = ++clickCount

  await queueVote(async () => {
    if (!checked) {
      await retractVote(_poll.value.multiple_answers ? option.title : undefined)
      return
    }

    if (_poll.value.anonymous) {
      await confirmAnonymousVote(option)
      return
    }

    // On a single-answer poll submit_vote replaces this voter's previous answer itself,
    // so one call covers changing your mind as well as casting a first vote.
    await castVote(option.title)
  })

  // Only the newest click reconciles against the server. An earlier one settling late
  // would otherwise overwrite the tick the user has since moved, undoing it on screen.
  if (click === clickCount) syncSelectedAnswers()
}

/**
 * Run vote actions one at a time. The options stay enabled during a request so a click
 * registers instantly, which means a fast toggle can fire a second action before the
 * first returns — and `submit_vote` / `retract_vote` both read-modify-write the vote
 * table, so overlapping calls would race on stale rows.
 */
function queueVote(action: () => Promise<void>) {
  // Swallow at the tail so one failure neither stalls the queue nor stops the caller
  // reconciling — the failed call's `error` is what surfaces to the user.
  voteQueue = voteQueue.then(action, action).catch(() => {})
  return voteQueue
}

function confirmAnonymousVote(option: GPPollOption) {
  return new Promise<void>((resolve) => {
    dialog.confirm({
      title: `Vote for "${option.title}"?`,
      message: "This poll is anonymous, so your vote can't be changed or retracted.",
      confirmLabel: 'Vote',
      onConfirm: async () => {
        anonymousChoice.value = option.title
        await castVote(option.title)
        resolve()
      },
      onCancel: () => resolve(),
    })
  })
}

async function castVote(option: string) {
  await pollResource.submitVote.submit({ option })
  await reloadPoll()
}

async function retractVote(option?: string) {
  await pollResource.retractVote.submit({ option })
  await reloadPoll()
}

function stopPoll() {
  dialog.confirm({
    title: 'End this poll?',
    message: 'No one will be able to vote after it ends.',
    confirmLabel: 'End poll',
    onConfirm: async () => {
      await pollResource.stopPoll.submit()
      await reloadPoll()
    },
  })
}

async function setEndTime(siteTime: string | null) {
  endTimeError.value = ''
  try {
    if (siteTime) await pollResource.scheduleEnd.submit({ ends_at: siteTime })
    else await pollResource.unscheduleEnd.submit()
  } catch (error) {
    endTimeError.value = errorText(error, 'Could not save the end time.')
    return
  }
  showEndTime.value = false
  await reloadPoll()
}

async function reloadPoll() {
  await pollResource.reload()
  syncSelectedAnswers()
}

function syncSelectedAnswers() {
  const optionTitles = new Set(_poll.value.options.map((option) => option.title))
  for (const title of Object.keys(selectedAnswers)) {
    if (!optionTitles.has(title)) delete selectedAnswers[title]
  }
  for (const title of optionTitles) {
    selectedAnswers[title] = isVotedByUser(title)
  }
}

function isVotedByUser(option: string) {
  if (_poll.value.anonymous) return anonymousChoice.value === option
  return _poll.value.votes.some((vote) => vote.option === option && vote.user === sessionUser.name)
}

function formatPercentage(percentage?: number) {
  return Math.round(percentage || 0)
}

/** Identifies one option's control: the target of the checkbox's <label for>, and a
 *  stable id for the radio. Both parts are numeric, so it is a valid id even though
 *  option titles are free text. */
function optionId(option: GPPollOption) {
  return `poll-${props.poll.name}-option-${option.idx}`
}

function goToLogin() {
  window.location.href = loginUrl()
}

function copyLink() {
  const location = window.location
  const url = `${location.origin}${location.pathname}?poll=${props.poll.name}`
  copyToClipboard(url)
}
</script>
