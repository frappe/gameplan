<template>
  <div
    class="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-outline-gray-1 pb-3"
  >
    <div class="flex flex-wrap items-center gap-2">
      <span class="text-p-sm text-ink-gray-6">Show</span>
      <Select v-model="queue" class="w-40" aria-label="Show" :options="queues" />
      <template v-if="$slots.community">
        <span class="text-p-sm text-ink-gray-6">from</span>
        <slot name="community" />
      </template>
    </div>
    <div id="moderation-review-toolbar" class="flex items-center gap-2" />
  </div>
  <ApprovalQueue
    v-if="queue === 'approvals'"
    :key="communityId"
    :community-id="communityId"
    @changed="emit('changed')"
  >
    <template #actions>
      <ApprovalSettings
        v-if="communityId !== ALL_COMMUNITIES && canManageCommunity(community, useSessionUser())"
        :key="communityId"
        :community-id="communityId"
      />
    </template>
  </ApprovalQueue>
  <ReportQueue v-else :key="communityId" :community-id="communityId" @changed="emit('changed')" />
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Select } from 'frappe-ui'
import ApprovalQueue from '@/components/ApprovalQueue.vue'
import ApprovalSettings from '@/components/ApprovalSettings.vue'
import ReportQueue from '@/components/ReportQueue.vue'
import { useCommunity } from '@/data/communities'
import { ALL_COMMUNITIES } from '@/data/moderationActivity'
import { useSessionUser } from '@/data/users'
import { canManageCommunity } from '@/utils/permissions'
const props = defineProps<{ communityId: string; approvals?: number; reports?: number }>()
const emit = defineEmits<{ changed: [] }>()
const community = useCommunity(() => props.communityId)
const route = useRoute()
const router = useRouter()
const queues = computed(() => [
  { label: withCount('Approvals', props.approvals), value: 'approvals' },
  { label: withCount('Reports', props.reports), value: 'reports' },
])
const withCount = (label: string, count?: number) => (count ? `${label} (${count})` : label)
const queue = computed({
  get: () =>
    route.query.queue === 'reports' || route.query.tab === 'reports' ? 'reports' : 'approvals',
  set: (value) => {
    router.replace({ query: { ...route.query, tab: 'review', queue: String(value) } })
  },
})
</script>
