<template>
  <CommunitySpacesListControls
    v-if="showControls"
    :community-id="communityId"
    v-model:search="search"
    v-model:visibility-filter="visibilityFilter"
  />

  <List
    v-if="filteredSpaces.length"
    :columns="{
      base: ['minmax(0,1fr)', 'auto'],
      // Up to lg the settings dialog is narrower than these columns, so rows stack. At lg
      // the dialog's content is about 40rem, which these widths and gaps just fit. Content
      // gets 12rem so '12 posts / 12 pages / 18 tasks' shows whole.
      lg: hasGuests
        ? ['minmax(8rem,1fr)', '7rem', '12rem', '4.5rem', '1.75rem']
        : ['minmax(8rem,1fr)', '7rem', '12rem', '1.75rem'],
    }"
    class="list-gap-6 max-lg:list-gap-1"
  >
    <!-- Sticky at the settings scroll-viewport top — it rests exactly where it
         pins, so it never visibly moves. -->
    <!-- `!` because frappe-ui's list CSS sets the header's display: grid and loads after
         ours, so a plain max-lg:hidden loses at equal specificity. -->
    <ListHeader class="sticky top-0 z-10 bg-surface-elevation-1 max-lg:!hidden">
      <ListHeaderCell>Space</ListHeaderCell>
      <ListHeaderCell>Visibility</ListHeaderCell>
      <ListHeaderCell>Content</ListHeaderCell>
      <ListHeaderCell v-if="hasGuests">Guests</ListHeaderCell>
      <ListHeaderCell />
    </ListHeader>
    <SpaceRow
      v-for="space in filteredSpaces"
      :key="space.name"
      :space="space"
      :pages-count="getPagesCount(space.name)"
      :guests-count="getGuestsCount(space.name)"
      :show-guests="hasGuests"
    />
  </List>

  <ConfigureEmptyState
    v-else-if="!communitySpaces.length"
    icon="lucide-panels-top-left"
    title="No spaces yet"
    description="Create the first space for discussions, pages, and tasks in this community."
  >
    <template #actions>
      <Button
        v-if="canCreateSpace"
        icon-left="lucide-plus"
        variant="solid"
        @click="emit('create-space')"
      >
        New space
      </Button>
    </template>
  </ConfigureEmptyState>

  <ConfigureEmptyState
    v-else
    icon="lucide-search-x"
    title="No spaces match these filters"
    description="Clear the current filters to see every space in this community."
  >
    <template #actions>
      <Button @click="clearFilters">Clear filters</Button>
    </template>
  </ConfigureEmptyState>
</template>

<script setup lang="ts">
import { Button } from 'frappe-ui'
import { List, ListHeader, ListHeaderCell } from 'frappe-ui/list'
import ConfigureEmptyState from './ConfigureEmptyState.vue'
import SpaceRow from './SpaceRow.vue'
import CommunitySpacesListControls from './CommunitySpacesListControls.vue'
import { useCommunitySpaceData } from './useCommunitySpaceData'
import { computed } from 'vue'
import { matchesVisibility, type VisibilityFilter } from '@/utils/visibility'

const props = withDefaults(
  defineProps<{
    communityId: string
    canCreateSpace: boolean
    // When false, the parent owns the filter controls; we only render the list.
    showControls?: boolean
  }>(),
  {
    showControls: true,
  },
)
const emit = defineEmits<{
  (event: 'create-space'): void
}>()

// Filters are models so the Settings dialog can hoist the controls into its
// fixed header while this component still renders the list.
const search = defineModel<string>('search', { default: '' })
const visibilityFilter = defineModel<VisibilityFilter>('visibilityFilter', { default: 'All' })

const { communitySpaces, getPagesCount, getGuestsCount, hasGuests } = useCommunitySpaceData(
  () => props.communityId,
)

const filteredSpaces = computed(() => {
  const term = search.value.trim().toLowerCase()
  return communitySpaces.value.filter(
    (space) =>
      matchesVisibility(space, visibilityFilter.value) &&
      (!term || space.title.toLowerCase().includes(term)),
  )
})

function clearFilters() {
  visibilityFilter.value = 'All'
  search.value = ''
}
</script>
