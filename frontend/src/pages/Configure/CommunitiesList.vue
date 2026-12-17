<template>
  <CommunitiesListFilters
    v-if="showControls"
    v-model:search="search"
    v-model:visibility-filter="visibilityFilter"
  />

  <ConfigureEmptyState
    v-if="!visibleCommunities.length"
    icon="lucide-blocks"
    title="No communities yet"
    :description="
      showCreateCommunity
        ? 'Create a community to group related spaces, members, and discussions.'
        : 'A Gameplan Admin creates Communities. Ask one to create a Community or add you to one.'
    "
  >
    <template #actions>
      <Button
        v-if="showCreateCommunity"
        icon-left="lucide-plus"
        variant="solid"
        @click="emit('create-community')"
      >
        New community
      </Button>
    </template>
  </ConfigureEmptyState>

  <List
    v-else-if="filteredCommunities.length"
    :columns="{
      base: ['minmax(0,1fr)', 'auto'],
      // Up to lg the settings dialog is narrower than these columns, so rows stack. At lg
      // the dialog's content is about 40rem, which these minimums and gaps just fit.
      // Visibility gets 9rem so 'General · 12 Public' shows whole; the name truncates.
      lg: [
        'minmax(6.5rem,3fr)',
        'minmax(9rem,2fr)',
        'minmax(5.5rem,1fr)',
        'minmax(6.5rem,1fr)',
        '5.75rem',
      ],
    }"
    class="list-gap-6 max-lg:list-gap-2"
  >
    <!-- Sticky at the settings scroll-viewport top — it rests exactly where it
         pins, so it never visibly moves. px-1.5 aligns the labels with the
         ghost-button text in the rows below. -->
    <!-- `!` because frappe-ui's list CSS sets the header's display: grid and loads after
         ours, so a plain max-lg:hidden loses at equal specificity. -->
    <ListHeader class="sticky top-0 z-10 bg-surface-elevation-1 max-lg:!hidden">
      <ListHeaderCell>Community</ListHeaderCell>
      <ListHeaderCell>Visibility</ListHeaderCell>
      <ListHeaderCell class="px-1.5">Spaces</ListHeaderCell>
      <ListHeaderCell class="px-1.5">Members</ListHeaderCell>
      <!-- Join/Leave and the options button share the last column so both hug
           the right edge. It is 5.75rem: the 4rem membership button, the gap,
           and the 1.5rem options button. Anything narrower spills left over the
           members column. -->
      <ListHeaderCell />
    </ListHeader>
    <CommunityRow
      v-for="community in filteredCommunities"
      :key="community.name"
      :community="community"
      :spaces-count="getActiveCommunitySpacesCount(community.name)"
      :public-spaces-count="getActiveCommunitySpacesCount(community.name, VISIBILITY_PUBLIC)"
      @view-spaces="emit('view-spaces', community.name)"
      @view-members="emit('view-members', community.name)"
      @merged="emit('community-merged', $event)"
    />
  </List>

  <ConfigureEmptyState
    v-else
    icon="lucide-search-x"
    title="No communities match these filters"
    description="Clear the current filters to see every community."
    class="mt-4"
  >
    <template #actions>
      <Button @click="clearFilters">Clear filters</Button>
    </template>
  </ConfigureEmptyState>
</template>

<script setup lang="ts">
import { computed, watch } from 'vue'
import { Button } from 'frappe-ui'
import { List, ListHeader, ListHeaderCell } from 'frappe-ui/list'
import { communities } from '@/data/communities'
import { spaces } from '@/data/spaces'
import { useSessionUser } from '@/data/users'
import { isGlobalAdmin } from '@/utils/permissions'
import ConfigureEmptyState from './ConfigureEmptyState.vue'
import CommunityRow from './CommunityRow.vue'
import CommunitiesListFilters from './CommunitiesListFilters.vue'
import {
  matchesVisibility,
  type Visibility,
  type VisibilityFilter,
  VISIBILITY_PUBLIC,
  visibilityTier,
} from '@/utils/visibility'

// Filters are models so a parent (e.g. the Settings dialog) can hoist the
// controls into a fixed header while this component still renders the list.
const search = defineModel<string>('search', { default: '' })
const visibilityFilter = defineModel<VisibilityFilter>('visibilityFilter', { default: 'All' })
const sessionUser = useSessionUser()
withDefaults(
  defineProps<{
    // When false, the parent owns the filter controls; we only render the list.
    showControls?: boolean
  }>(),
  {
    showControls: true,
  },
)
const emit = defineEmits<{
  (event: 'create-community'): void
  (event: 'view-spaces', communityId: string): void
  (event: 'view-members', communityId: string): void
  (event: 'community-merged', communityId: string): void
}>()

const filteredCommunities = computed(() => {
  const term = search.value.trim().toLowerCase()
  return visibleCommunities.value.filter(
    (community) =>
      matchesVisibility(community, visibilityFilter.value) &&
      (!term || community.title.toLowerCase().includes(term)),
  )
})

// Every community the user can read — public ones plus the private ones they belong
// to; the backend list query scopes it. Members browse the full list to find one to
// join, and each row only offers the actions that user can take.
const visibleCommunities = computed(() => communities.data || [])
const hasArchivedCommunities = computed(() =>
  visibleCommunities.value.some((community) => community.archived_at),
)
const showCreateCommunity = computed(() => isGlobalAdmin(sessionUser))

// If the archived scope empties out, fall back to the default scope.
watch(hasArchivedCommunities, (value) => {
  if (!value && visibilityFilter.value === 'Archived') {
    visibilityFilter.value = 'All'
  }
})

function getActiveCommunitySpacesCount(communityId: string, visibility?: Visibility) {
  return (spaces.data || []).filter((space) => {
    return (
      space.team === communityId &&
      !space.archived_at &&
      (!visibility || visibilityTier(space.visibility) === visibility)
    )
  }).length
}

function clearFilters() {
  visibilityFilter.value = 'All'
  search.value = ''
}
</script>
