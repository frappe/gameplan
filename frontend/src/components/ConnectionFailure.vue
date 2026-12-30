<template>
  <LoadError
    v-if="isOnline && !refusedOffline"
    :message="SERVER_UNREACHABLE_MESSAGE"
    @retry="emit('retry')"
  />
  <EmptyStateBox v-else>
    <span class="lucide-triangle-alert mb-3 size-7 text-ink-gray-4" aria-hidden="true" />
    <div class="text-base text-ink-gray-7">{{ title }}</div>
    <p class="mt-2 max-w-md text-center text-p-sm text-ink-gray-5">{{ message }}</p>
    <Button class="mt-4" icon-left="lucide-refresh-cw" @click="refuseOffline() || emit('retry')">
      Retry
    </Button>
  </EmptyStateBox>
</template>

<script setup lang="ts">
import EmptyStateBox from './EmptyStateBox.vue'
import LoadError from './LoadError.vue'
import { isOnline, refuseOffline } from '@/data/online'
import { SERVER_UNREACHABLE_MESSAGE } from '@/data/loadFailure'

defineProps<{
  title: string
  message: string
  /** Refused for being offline. Stays true after reconnecting, until the load runs again. */
  refusedOffline: boolean
}>()

const emit = defineEmits<{ retry: [] }>()
</script>
