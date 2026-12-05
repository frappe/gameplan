<template>
  <Dialog v-model:open="open" :title="title">
    <div class="space-y-3">
      <p class="text-p-base text-ink-gray-7">
        <slot :timezone="timezone" />
      </p>
      <div class="grid grid-cols-[1fr_auto] gap-2">
        <DatePicker
          v-model="date"
          :min="today"
          :clearable="false"
          placeholder="Pick a date"
          format="ddd D MMM YYYY"
        />
        <TimePicker
          v-model="time"
          :interval="60"
          :typeable="false"
          placeholder="Time"
          format="h:mm A"
        />
      </div>
      <ErrorMessage :message="error || submitError" />
    </div>
    <template #actions>
      <div class="flex justify-end gap-2">
        <Button
          v-if="clearLabel && initial"
          class="me-auto"
          variant="ghost"
          :disabled="loading"
          @click="emit('clear')"
        >
          {{ clearLabel }}
        </Button>
        <Button variant="outline" :disabled="loading" @click="open = false">Cancel</Button>
        <Button variant="solid" :loading="loading" @click="confirm">{{ confirmLabel }}</Button>
      </div>
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Button, DatePicker, Dialog, ErrorMessage, TimePicker, dayjs, dayjsLocal } from 'frappe-ui'

interface Props {
  title: string
  confirmLabel: string
  /** The time already set, in site time. */
  initial?: string | null
  /** How far ahead the picker starts when no time is set. */
  defaultHoursAhead?: number
  /** Shows a button that removes the time already set. */
  clearLabel?: string
  loading?: boolean
  /** Why the last attempt to save the time failed. */
  submitError?: string
}

const props = withDefaults(defineProps<Props>(), { defaultHoursAhead: 1 })
const open = defineModel<boolean>({ default: false })
const emit = defineEmits<{
  (e: 'schedule', localDateTime: string): void
  (e: 'clear'): void
}>()

const LOCAL = 'YYYY-MM-DD HH:mm:ss'
const date = ref('')
const time = ref('')
const value = computed(() => (date.value && time.value ? `${date.value} ${time.value}` : ''))
const error = ref('')
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone
const today = computed(() => dayjsLocal().format('YYYY-MM-DD'))

watch(open, (isOpen) => {
  if (!isOpen) return
  error.value = ''
  const start = props.initial
    ? dayjsLocal(props.initial)
    : dayjsLocal().add(props.defaultHoursAhead, 'hour').startOf('hour')
  date.value = start.format('YYYY-MM-DD')
  time.value = start.format('HH:mm:ss')
})

function confirm() {
  if (!value.value) {
    error.value = 'Pick a date and time'
    return
  }
  // The picked value is the viewer's wall time, not site time, so dayjsLocal() cannot parse it.
  if (!dayjs.tz(value.value, timezone).isAfter(dayjs())) {
    error.value = 'Pick a time in the future'
    return
  }
  error.value = ''
  emit('schedule', value.value)
}
</script>
