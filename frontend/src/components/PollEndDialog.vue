<template>
  <ScheduleDialog
    v-model="open"
    title="Poll end time"
    confirm-label="Set end time"
    :clear-label="required ? undefined : 'Remove end time'"
    :default-hours-ahead="24"
    :initial="initial"
    :loading="loading"
    :submit-error="submitError"
    @schedule="emit('schedule', toSiteTime($event))"
    @clear="emit('clear')"
  >
    <template #default="{ timezone }">
      Voting closes at this time, in your timezone ({{ timezone }}).
    </template>
  </ScheduleDialog>
</template>

<script setup lang="ts">
import ScheduleDialog from './ScheduleDialog.vue'
import { toSiteTime } from '@/utils'

defineProps<{
  initial?: string | null
  loading?: boolean
  submitError?: string
  required?: boolean
}>()
const open = defineModel<boolean>({ default: false })
const emit = defineEmits<{
  (e: 'schedule', siteTime: string): void
  (e: 'clear'): void
}>()
</script>
