<template>
  <Dropdown
    :button="{ icon: 'lucide-more-horizontal', size: 'xs', variant: 'ghost' }"
    align="end"
    :label="`${community.title} Community Options`"
    :options="options"
  />

  <VisibilityDialog
    v-model="showVisibilityDialog"
    doctype="GP Team"
    :name="community.name"
    :title="community.title"
    :visibility="community.visibility"
    @changed="communities.reload()"
  />

  <MergeCommunityDialog
    v-model="showMergeDialog"
    :community="community"
    @merged="redirectAfterMerge"
  />
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { dialog, Dropdown, useDoctype } from 'frappe-ui'
import { communities } from '@/data/communities'
import { isGameplanAdmin } from '@/data/users'
import type { Community } from '@/data/communities'
import type { GPTeam } from '@/types/doctypes'
import MergeCommunityDialog from './MergeCommunityDialog.vue'
import VisibilityDialog from '@/components/VisibilityDialog.vue'
import { spaces } from '@/data/spaces'
import { VISIBILITY_PUBLIC } from '@/utils/visibility'

const props = defineProps<{
  community: Community
}>()
const emit = defineEmits<{
  (event: 'view-spaces', communityId: string): void
  (event: 'view-members', communityId: string): void
  (event: 'merged', communityId: string): void
}>()

const teams = useDoctype<GPTeam>('GP Team')
const showMergeDialog = ref(false)
const showVisibilityDialog = ref(false)
// Unarchiving a community with Public spaces publishes them again: only admins may.
const hasPublicSpaces = computed(() =>
  (spaces.data || []).some(
    (space) => space.team === props.community.name && space.visibility === VISIBILITY_PUBLIC,
  ),
)

const options = computed(() => [
  {
    label: 'View spaces',
    icon: 'lucide-layout-grid',
    onClick: () => emit('view-spaces', props.community.name),
  },
  {
    label: 'View members',
    icon: 'lucide-users-2',
    onClick: () => emit('view-members', props.community.name),
  },
  {
    label: 'Change visibility…',
    icon: 'lucide-eye',
    onClick: () => (showVisibilityDialog.value = true),
    condition: () => !props.community.archived_at && isGameplanAdmin(),
  },
  {
    label: 'Merge into...',
    icon: 'lucide-merge',
    onClick: () => (showMergeDialog.value = true),
    condition: () => !props.community.archived_at,
  },
  {
    label: 'Unarchive',
    icon: 'lucide-archive-restore',
    onClick: () => updateArchiveState('unarchive'),
    condition: () =>
      Boolean(props.community.archived_at) && (isGameplanAdmin() || !hasPublicSpaces.value),
  },
  {
    label: 'Archive',
    icon: 'lucide-archive',
    onClick: archiveCommunity,
    condition: () => !props.community.archived_at,
  },
])

function archiveCommunity() {
  dialog.confirm({
    title: 'Archive community',
    message:
      'Archived communities are hidden from active lists and new work should happen elsewhere. You can unarchive this community later.',
    confirmLabel: 'Archive',
    onConfirm: () => updateArchiveState('archive'),
  })
}

async function updateArchiveState(method: 'archive' | 'unarchive') {
  await teams.runDocMethod.submit({
    name: props.community.name,
    method,
  })
  await communities.reload()
}

function redirectAfterMerge(communityId: string) {
  emit('merged', communityId)
}
</script>
