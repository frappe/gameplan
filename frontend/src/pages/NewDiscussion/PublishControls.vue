<template>
  <div class="flex items-center">
    <Tooltip :text="blockedReason">
      <!-- Fixed width, so the spinner does not push the space picker aside. -->
      <Button
        variant="solid"
        :size="size"
        class="min-w-[5.75rem] rounded-r-none"
        :loading="publishing"
        :disabled="Boolean(blockedReason) || scheduling"
        @click="publish"
      >
        {{ uploading ? 'Uploading…' : 'Publish' }}
      </Button>
    </Tooltip>
    <div
      ref="menuHost"
      class="flex [&_[data-slot=group]]:!p-0 [&_[data-slot=item]]:!rounded-6 [&_[data-slot=item-list-row]]:!px-3 [&_[data-slot=item-list-row]]:!py-2"
    >
      <!-- While a request is out the chevron stays solid, like the Publish half, and
           ignores clicks instead of turning grey. -->
      <Dropdown
        :options="options"
        align="end"
        :portal-to="menuHost ?? undefined"
        :disabled="menuDisabled"
      >
        <Button
          variant="solid"
          :size="size"
          class="rounded-l-none"
          :class="{
            '!bg-surface-gray-2 !text-ink-gray-4 hover:!bg-surface-gray-3':
              blockedReason && !menuDisabled,
            'pointer-events-none': busy,
          }"
          icon="lucide-chevron-down"
          label="More publish options"
          :disabled="menuDisabled"
          :tabindex="busy ? -1 : undefined"
          :aria-disabled="busy || undefined"
        />
      </Dropdown>
    </div>
  </div>

  <ScheduleDialog
    v-model="showSchedule"
    title="Schedule for later"
    confirm-label="Schedule"
    :initial="scheduledAt"
    :loading="scheduling"
    :submit-error="scheduleError"
    @schedule="onSchedule"
  >
    <template #default="{ timezone }">
      The post goes out at this time, in your timezone ({{ timezone }}). Until then it stays in
      Drafts and you can keep editing it.
    </template>
  </ScheduleDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Button, Dropdown, Tooltip } from 'frappe-ui'
import { useNewDiscussionContext } from './useNewDiscussion'
import ScheduleDialog from '@/components/ScheduleDialog.vue'

withDefaults(defineProps<{ size?: 'sm' | 'md' }>(), { size: 'sm' })

const {
  isDraftLoading,
  isComposerEditable,
  publish,
  publishing,
  scheduledAt,
  scheduling,
  submitError,
  scheduleDraft,
  unscheduleDraft,
  sessionUser,
  author,
  deleteDraft,
  canPublish,
  pollReady,
  uploading,
  postingWait,
  postingMessage,
} = useNewDiscussionContext()

const blockedReason = computed(() => {
  if (isDraftLoading.value) return 'Draft is loading'
  if (!isComposerEditable.value) return 'You cannot publish this draft'
  if (uploading.value) return 'Wait for the upload to finish'
  if (!pollReady.value) return 'Add a question and two options to the poll'
  if (!canPublish.value) return 'Add a title and pick a Space to publish'
  if (postingWait.value) return postingMessage.value
  return ''
})

const busy = computed(() => publishing.value || scheduling.value)
const menuDisabled = computed(() => isDraftLoading.value || !isComposerEditable.value)

const menuHost = ref<HTMLElement | null>(null)
const showSchedule = ref(false)
// Only a failure from this dialog, not one left on the page by an earlier publish.
const scheduleError = ref('')
function openSchedule() {
  scheduleError.value = ''
  showSchedule.value = true
}

const options = computed(() => {
  const items = scheduledAt.value
    ? [
        {
          label: 'Reschedule',
          icon: 'lucide-calendar-clock',
          onClick: openSchedule,
          disabled: !canPublish.value,
        },
        { label: 'Cancel schedule', icon: 'lucide-calendar-x', onClick: unscheduleDraft },
      ]
    : [
        {
          label: 'Schedule for later',
          icon: 'lucide-calendar-clock',
          onClick: openSchedule,
          disabled: !canPublish.value,
        },
      ]

  if (author.value?.name === sessionUser.name) {
    items.push({ label: 'Delete draft', icon: 'lucide-trash-2', onClick: deleteDraft })
  }

  return items
})

async function onSchedule(localDateTime: string) {
  scheduleError.value = ''
  if (await scheduleDraft(localDateTime)) showSchedule.value = false
  else scheduleError.value = submitError.value?.message ?? ''
}
</script>
