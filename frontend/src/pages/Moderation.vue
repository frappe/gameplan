<template>
  <PageHeaderMobile class="sm:hidden" :title="sectionTitle">
    <template #prefix><PageHeaderBackButton :fallback-route="{ name: 'More' }" /></template>
  </PageHeaderMobile>
  <PageHeader class="hidden sm:flex">
    <Breadcrumbs :items="[{ label: sectionTitle }]" />
    <Select
      v-if="selected"
      v-model="selected"
      class="w-48"
      aria-label="Community"
      :options="pickerOptions"
    />
  </PageHeader>
  <div class="flex min-h-0 flex-1 flex-col text-ink-gray-9">
    <CommunityModeration v-if="selected" :key="selected" :community-id="selected">
      <template #sidebar
        ><Select v-model="selected" label="Community" :options="pickerOptions"
      /></template>
    </CommunityModeration>
    <p v-else class="py-12 text-center text-base text-ink-gray-6">
      Only Community moderators can open this page.
    </p>
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Breadcrumbs, PageHeader, PageHeaderBackButton, PageHeaderMobile, Select } from 'frappe-ui'
import { communities } from '@/data/communities'
import { useSessionUser } from '@/data/users'
import { canModerateCommunity, isGlobalAdmin } from '@/utils/permissions'
import CommunityModeration from './CommunityModeration.vue'
import { ALL_COMMUNITIES } from '@/data/moderationActivity'
const route = useRoute()
const router = useRouter()
const sectionTitles: Record<string, string> = {
  review: 'Needs review',
  removed: 'Removed & banned',
  bans: 'Removed & banned',
  words: 'Removed & banned',
  history: 'History',
}
const sectionTitle = computed(() => {
  if (!selected.value) return 'Moderation'
  return sectionTitles[String(route.query.tab)] || 'Needs review'
})
const options = computed(() =>
  (communities.data || [])
    .filter((community) => canModerateCommunity(community, useSessionUser()))
    .map((community) => ({ label: community.title, value: community.name })),
)
const showAll = computed(
  () => options.value.length > 1 || (options.value.length > 0 && isGlobalAdmin(useSessionUser())),
)
const pickerOptions = computed(() =>
  showAll.value
    ? [{ label: 'All communities', value: ALL_COMMUNITIES }, ...options.value]
    : options.value,
)
const selected = computed({
  get: () =>
    pickerOptions.value.find((option) => option.value === route.query.community)?.value ||
    (showAll.value ? ALL_COMMUNITIES : options.value[0]?.value) ||
    '',
  set: (community) => router.replace({ name: 'Moderation', query: { community } }),
})
</script>
