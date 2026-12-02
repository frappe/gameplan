<template>
  <div class="mb-4 flex items-center justify-between gap-3 border-b border-outline-gray-1">
    <Tabs v-model="queue">
      <TabList variant="underline">
        <TabTrigger v-for="option in queues" :key="option.value" :value="option.value">
          <template #default>{{ option.label }}</template>
          <template v-if="option.count" #suffix>
            <span class="text-xs text-ink-gray-5">{{ option.count }}</span>
          </template>
        </TabTrigger>
      </TabList>
    </Tabs>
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
import { TabList, TabTrigger, Tabs } from 'frappe-ui'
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
  { label: 'Approvals', value: 'approvals', count: props.approvals },
  { label: 'Reports', value: 'reports', count: props.reports },
])
const queue = computed({
  get: () =>
    route.query.queue === 'reports' || route.query.tab === 'reports' ? 'reports' : 'approvals',
  set: (value) => {
    router.replace({ query: { ...route.query, tab: 'review', queue: String(value) } })
  },
})
</script>
