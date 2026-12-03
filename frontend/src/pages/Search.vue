<template>
  <div>
    <div>
      <PageHeaderMobile class="sm:hidden" title="Search">
        <template v-if="publicVisitor" #prefix>
          <PageHeaderBackButton
            v-if="communityState.id"
            :to="{ name: 'Discussions', params: { communityId: communityState.id } }"
          />
        </template>
        <template v-if="publicVisitor" #suffix><PublicLoginButtons /></template>
      </PageHeaderMobile>
      <PageHeader class="hidden sm:flex">
        <Breadcrumbs :items="[{ label: 'Search', route: { name: 'Search' } }]" />
        <PublicLoginButtons v-if="publicVisitor" />
      </PageHeader>
      <div class="body-container">
        <!-- Sticky search + filter toolbar; results scroll beneath it. Bled out
             by the body-container padding so the background covers the gutters. -->
        <div class="sticky top-0 z-10 -mx-3 bg-surface-base px-3 pt-5 sm:-mx-5 sm:px-5 sm:pt-6">
          <div class="flex items-center space-x-2">
            <TextInput
              ref="searchInput"
              class="flex-1"
              placeholder="Search discussions and comments"
              aria-label="Search"
              :maxlength="publicVisitor ? 200 : undefined"
              v-focus
              :model-value="query"
              @update:model-value="updateQuery"
              @keydown="newSearch = true"
              @keydown.enter="() => submit()"
            >
              <template #prefix>
                <span class="lucide-search w-4 text-ink-gray-5" />
              </template>
              <template #suffix>
                <div class="flex items-center">
                  <button
                    v-if="query"
                    @click="clearSearch"
                    aria-label="Clear search"
                    class="p-1 size-6 grid place-content-center focus:outline-none focus:ring focus:ring-outline-gray-3 rounded-4"
                  >
                    <span class="lucide-x w-4 text-ink-gray-7" />
                  </button>
                </div>
              </template>
            </TextInput>
          </div>

          <DefineFilterFooter v-slot="{ type, clear }">
            <div
              class="flex items-center justify-between gap-2 border-t border-outline-gray-1 px-2 py-1.5"
            >
              <Button v-if="activeFilters[type]?.length" variant="ghost" size="sm" @click="clear">
                Clear All
              </Button>
              <Button
                v-if="(activeFilters[type]?.length ?? 0) < (selectAllValues[type]?.length ?? 0)"
                variant="ghost"
                size="sm"
                class="ms-auto"
                @click="updateFilter(type, selectAllValues[type] ?? [])"
              >
                Select All
              </Button>
            </div>
          </DefineFilterFooter>

          <!-- Filter Panel -->
          <ScrollArea orientation="horizontal" class="-mx-3" viewport-class="px-3 pt-2 pb-1">
            <div class="flex w-max gap-2 items-center *:shrink-0">
              <!-- Authors Filter -->
              <MultiSelect
                v-if="!publicVisitor"
                :options="authorOptions"
                v-model:query="filterQueries.owner"
                :filterable="false"
                @update:open="filterQueries.owner = ''"
                :model-value="activeFilters.owner || []"
                @update:model-value="(values) => updateFilter('owner', values)"
                placeholder="Author"
              >
                <template #footer="{ clear }">
                  <ReuseFilterFooter type="owner" :clear="clear" />
                </template>
                <template #trigger="{ open, selectedOptions, toggleOpen }">
                  <Button
                    variant="outline"
                    class="active:!bg-surface-base"
                    :class="{ 'focus-ring': open }"
                    @click="toggleOpen"
                  >
                    <div
                      class="flex min-h-[20px] items-center"
                      :class="{ 'gap-2': selectedOptions.length > 0 }"
                    >
                      <template v-if="selectedOptions.length > 0">
                        <div class="isolate flex -space-x-2">
                          <Avatar
                            v-for="(opt, i) in selectedOptions.slice(0, 3)"
                            :key="opt.value"
                            :image="opt.image"
                            :label="opt.label"
                            class="border-2 border-white flex-shrink-0"
                            size="xs"
                            :style="{ zIndex: 10 - i }"
                          />
                        </div>
                        <span class="text-ink-gray-7">
                          {{
                            selectedOptions.length === 1
                              ? selectedOptions[0].label
                              : `${activeFilters.owner?.length} users`
                          }}
                        </span>
                      </template>
                      <span v-else class="text-ink-gray-4">Author</span>
                    </div>
                    <template #suffix>
                      <span
                        class="lucide-chevron-down ms-2 size-4 shrink-0 text-ink-gray-4 transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]"
                        :class="{ 'rotate-180': open }"
                      />
                    </template>
                  </Button>
                </template>
                <template #item-prefix="{ item }">
                  <Avatar :image="item.image" :label="item.label" size="xs" />
                </template>
                <template #item-suffix="{ item }">
                  <span v-if="(item.count ?? 0) > 0" class="text-xs text-ink-gray-5">{{
                    item.count
                  }}</span>
                </template>
              </MultiSelect>

              <!-- Projects Filter -->
              <MultiSelect
                variant="outline"
                :options="spaceOptions"
                v-model:query="filterQueries.project"
                :filterable="false"
                @update:open="filterQueries.project = ''"
                :model-value="activeFilters.project || []"
                @update:model-value="(values) => updateFilter('project', values)"
                placeholder="Space"
              >
                <template #summary="{ summary }">
                  {{
                    (activeFilters.project?.length ?? 0) > 1
                      ? `${activeFilters.project?.length} selected`
                      : summary
                  }}
                </template>
                <template #footer="{ clear }">
                  <ReuseFilterFooter type="project" :clear="clear" />
                </template>
                <template #item-suffix="{ item }">
                  <span v-if="(item.count ?? 0) > 0" class="text-xs text-ink-gray-5">{{
                    item.count
                  }}</span>
                </template>
              </MultiSelect>

              <!-- Teams Filter -->
              <MultiSelect
                variant="outline"
                :options="teamsFilterOptions"
                :model-value="activeFilters.team || []"
                @update:model-value="(values) => updateFilter('team', values)"
                placeholder="Community"
              >
                <template #item-suffix="{ item }">
                  <span v-if="(item.count ?? 0) > 0" class="text-xs text-ink-gray-5">{{
                    item.count
                  }}</span>
                </template>
              </MultiSelect>

              <!-- Tags Filter -->
              <MultiSelect
                v-if="!publicVisitor"
                variant="outline"
                :options="tagOptions"
                v-model:query="filterQueries.tags"
                :filterable="false"
                @update:open="filterQueries.tags = ''"
                :model-value="activeFilters.tags || []"
                @update:model-value="(values) => updateFilter('tags', values)"
                placeholder="Tags"
              >
                <template #summary="{ summary }">
                  {{
                    (activeFilters.tags?.length ?? 0) > 1
                      ? `${activeFilters.tags?.length} selected`
                      : summary
                  }}
                </template>
                <template #footer="{ clear }">
                  <ReuseFilterFooter type="tags" :clear="clear" />
                </template>
                <template #item-suffix="{ item }">
                  <span v-if="(item.count ?? 0) > 0" class="text-xs text-ink-gray-5">{{
                    item.count
                  }}</span>
                </template>
              </MultiSelect>

              <Select
                class="shrink-0 !w-fit data-[state=open]:!focus-ring"
                variant="outline"
                side="bottom"
                :options="sortOptions"
                :model-value="shownSort"
                placeholder="Sort"
                @update:model-value="updateSort"
              />
            </div>
          </ScrollArea>

          <!-- Search Summary -->
          <div v-if="!search.error" class="mt-1 text-sm flex items-center justify-between min-h-6">
            <div>
              <template v-if="newSearch && query.length > 3">
                <p class="text-ink-gray-6">Press enter to search</p>
              </template>
              <template v-else-if="search.loading">
                <!-- ps-1 undoes LoadingText's -ms-1 on its spinner, so it lines up with the text. -->
                <LoadingText class="!text-sm ps-1" text="Searching…" />
              </template>
              <template v-else-if="searchResponse?.summary">
                <div class="space-y-1">
                  <p class="text-ink-gray-6">
                    {{ visibleSearchResults.length }}
                    {{ visibleSearchResults.length === 1 ? 'match' : 'matches' }} ({{
                      searchResponse.summary.duration
                    }}s)
                    <template v-if="activeFilterCount">
                      •
                      {{ activeFilterCount === 1 ? '1 filter' : `${activeFilterCount} filters` }}
                    </template>
                    <template v-if="activeFilterCount || sortBy">
                      <Button
                        class="ms-1"
                        variant="ghost"
                        size="xs"
                        label="Reset"
                        @click="clearFilters"
                      />
                    </template>
                  </p>
                  <p v-if="searchResponse.summary.corrected_query" class="text-ink-gray-6">
                    <span class="text-ink-gray-5">Searched for:</span>
                    <span class="ms-1 font-medium text-primary">
                      {{ searchResponse.summary.corrected_query }}
                    </span>
                  </p>
                </div>
              </template>
            </div>

            <!-- Inline Feedback Section -->
            <div
              v-if="!publicVisitor && visibleSearchResults.length && !feedbackGiven"
              class="flex items-center gap-2"
            >
              <span class="text-ink-gray-6">Helpful?</span>
              <div class="flex items-center gap-1">
                <Tooltip text="Yes, results were helpful">
                  <button
                    @click="submitFeedback(true)"
                    class="p-1 hover:bg-surface-gray-2 rounded-full transition-colors"
                  >
                    <span class="lucide-thumbs-up size-4 text-ink-gray-7" />
                  </button>
                </Tooltip>
                <Tooltip text="No, results were not helpful">
                  <button
                    @click="submitFeedback(false)"
                    class="p-1 hover:bg-surface-gray-2 rounded-full transition-colors"
                  >
                    <span class="lucide-thumbs-down size-4 text-ink-gray-7" />
                  </button>
                </Tooltip>
              </div>
            </div>
            <div v-else-if="feedbackGiven" class="text-ink-gray-6">Thanks for your feedback!</div>
          </div>
          <!-- Soft fade so results dissolve into the toolbar as they scroll under. -->
          <div
            class="pointer-events-none absolute inset-x-0 top-full h-6 bg-gradient-to-b from-surface-base/90 to-transparent"
          />
        </div>

        <OfflineContentFallback
          v-if="offlineFailure"
          class="mt-6"
          v-bind="offlineFailure"
          @retry="submit()"
        />
        <LoadError
          v-else-if="search.error"
          class="mt-5"
          :message="searchErrorText"
          @retry="submit()"
        />
        <EmptyStateBox
          v-else-if="hasNoResults"
          class="mt-5"
          icon="lucide-search-x"
          title="No results"
          description="Try different words or fewer filters."
        />
        <div v-else class="mt-5 -mx-2.5 pb-20">
          <List :columns="['auto', 'minmax(0,1fr)']" class="list-row-px-2.5" divider="inset">
            <ListRow
              v-for="item in visibleSearchResults"
              :key="item.id"
              :route="getItemRoute(item)"
              class="py-3 touch-pan-y overflow-hidden"
            >
              <ListCell class="self-start">
                <UserAvatarWithHover :user="item.author" />
              </ListCell>
              <ListCell class="self-start">
                <div class="w-full">
                  <div class="flex items-center gap-3">
                    <!-- A discussion's title comes highlighted from the server. A comment shows
                         its discussion's title as plain text. -->
                    <div
                      v-if="item.title"
                      v-censor-dust
                      class="min-w-0 truncate text-base-medium text-ink-gray-9"
                      v-html="censorHtml(item.title)"
                    />
                    <div v-else class="min-w-0 truncate text-base-medium text-ink-gray-9">
                      <CensoredText :text="item.reference_title || $user(item.author).full_name" />
                    </div>
                    <Tooltip :text="fullTimestamp(siteDatetime(item.modified))">
                      <div class="ms-auto shrink-0 whitespace-nowrap text-sm text-ink-gray-5">
                        {{ relativeTimestamp(siteDatetime(item.modified)) }}
                      </div>
                    </Tooltip>
                  </div>
                  <div class="mt-1 truncate text-sm text-ink-gray-5">
                    {{ resultMeta(item) }}
                  </div>
                  <div
                    v-if="item.content"
                    v-censor-dust
                    class="mt-1.5 line-clamp-3 text-p-base text-ink-gray-6"
                    v-html="censorHtml(trimBeforeMatch(item.content))"
                  ></div>
                </div>
              </ListCell>
            </ListRow>
          </List>
        </div>
      </div>
    </div>
  </div>
</template>
<script setup lang="ts">
import CensoredText from '@/components/CensoredText.vue'
import { censorHtml, vCensorDust } from '@/utils/censorDust'
import { computed, onMounted, onScopeDispose, onUnmounted, ref, useTemplateRef, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { createReusableTemplate } from '@vueuse/core'
import {
  PageHeader,
  PageHeaderMobile,
  PageHeaderBackButton,
  Avatar,
  Breadcrumbs,
  Button,
  LoadingText,
  MultiSelect,
  ScrollArea,
  Select,
  TextInput,
  Tooltip,
  dayjs,
  debounce,
  getConfig,
  usePageMeta,
  useCall,
} from 'frappe-ui'
import { useNewDoc } from 'frappe-ui'
import { List, ListCell, ListRow } from 'frappe-ui/list'
import { GPSearchFeedback } from '@/types/doctypes'
import { useSessionUser, useUser, useUserSearch } from '@/data/users'
import EmptyStateBox from '@/components/EmptyStateBox.vue'
import LoadError from '@/components/LoadError.vue'
import { errorText, fullTimestamp, relativeTimestamp } from '@/utils'
import UserAvatarWithHover from '@/components/UserAvatarWithHover.vue'
import { discussionSortChoices } from '@/data/discussionSort'
import { useGroupedSpaceOptions } from '@/data/groupedSpaces'
import { getSpace } from '@/data/spaces'
import { activeCommunities } from '@/data/communities'
import { vFocus } from '@/directives'
import PublicLoginButtons from '@/components/Public/PublicLoginButtons.vue'
import { communityState } from '@/data/communityState'
import { isPublicVisitor } from '@/utils/publicAccess'
import { onReconnect } from '@/data/online'
import { isOfflineError } from '@/data/loadFailure'
import OfflineContentFallback from '@/components/OfflineContentFallback.vue'

// Type Definitions
interface SearchSummary {
  duration: number
  total_matches: number
  returned_matches: number
  filtered_matches: number
  corrected_words?: Record<string, string>
  corrected_query?: string
  applied_filters?: SearchFilters
}

interface SearchResultItem {
  id: string
  title: string
  content: string
  preview: string
  doctype: string
  name: string
  project: string
  team?: string
  reference_doctype: string
  reference_name: string
  // Comments only: the title of the discussion the comment is on.
  reference_title?: string
  modified: number
  comments_count?: number
  author: string
  score: number
}

interface SearchResponse {
  results: SearchResultItem[]
  summary: SearchSummary
}

interface SearchParams {
  query: string
  filters?: string
  sort_by?: string
}

interface SearchFilters {
  owner?: string[]
  project?: string[]
  team?: string[]
  tags?: string[]
}

interface FilterOption {
  value: string
  label: string
  count?: number
  image?: string
}

interface FilterOptions {
  authors: Record<string, number>
  projects: Record<string, number>
  teams: Record<string, number>
  doctypes: Record<string, number>
  tags: Record<string, number>
}

// Constants and Configuration
const STORAGE_KEY_PREFIX = 'gameplan_search:'

// Reactive State
const query = ref('')
const searchResponse = ref<SearchResponse | null>(null)
const newSearch = ref(true)
const feedbackGiven = ref(false)
const activeFilters = ref<SearchFilters>({})
const sortBy = ref('')

// With no query there is nothing to rank, so results come in the server's default order.
const NO_QUERY_SORT = 'last_post_at desc'
const sortOptions = computed(() => [
  { label: 'Relevance', value: '', disabled: !query.value },
  ...discussionSortChoices,
])
// With no query and no filters nothing is listed yet, so no sort is shown as picked.
const shownSort = computed(() => {
  if (sortBy.value || query.value) return sortBy.value
  return hasActiveFilters() ? NO_QUERY_SORT : null
})

const OPTION_LIMIT = 100

const filterQueries = ref({ owner: '', project: '', tags: '' })

function limitOptions<T extends { label: string; value: string | number }>(
  options: T[],
  type: keyof typeof filterQueries.value,
  limit = OPTION_LIMIT,
): T[] {
  const query = filterQueries.value[type].toLowerCase()
  const selected = new Set(((activeFilters.value[type] || []) as (string | number)[]).map(String))
  const isSelected = (option: T) => selected.has(String(option.value))
  const matches = options.filter(
    (option) =>
      option.label.toLowerCase().includes(query) ||
      String(option.value).toLowerCase().includes(query),
  )
  if (selected.size > OPTION_LIMIT) {
    return matches.slice(0, limit)
  }
  const pinned = matches.filter(isSelected)
  const rest = matches.filter((option) => !isSelected(option))
  return [...pinned, ...rest.slice(0, Math.max(limit - pinned.length, 0))]
}

type GroupedOptions<T> = { group: string; options: T[] }

function allOptionValues<T extends { value: string }>(
  options: (T | GroupedOptions<T>)[],
): string[] {
  return options
    .flatMap((option) =>
      'group' in option ? (option as GroupedOptions<T>).options : [option as T],
    )
    .map((option) => option.value)
}

function limitSpaceOptions<T extends { label: string; value: string }>(
  spaces: (T | GroupedOptions<T>)[],
) {
  if (!spaces.length || !('group' in spaces[0])) {
    return limitOptions(spaces as T[], 'project')
  }
  let remaining = OPTION_LIMIT
  return (spaces as GroupedOptions<T>[])
    .map((group) => {
      const options = limitOptions(group.options, 'project', remaining)
      remaining = Math.max(remaining - options.length, 0)
      return { ...group, options }
    })
    .filter((group) => group.options.length)
}

const authorOptions = computed(() => limitOptions(authorsFilterOptions.value, 'owner'))
const spaceOptions = computed(() => limitSpaceOptions(spacesFilterOptions.value))
const tagOptions = computed(() => limitOptions(tagsFilterOptions.value, 'tags'))
const selectAllValues = computed<Partial<Record<keyof typeof filterQueries.value, string[]>>>(
  () => ({
    project: allOptionValues(spacesFilterOptions.value),
    tags: allOptionValues(tagsFilterOptions.value),
  }),
)

const [DefineFilterFooter, ReuseFilterFooter] = createReusableTemplate<{
  type: keyof typeof filterQueries.value
  clear: () => void
}>()

// Template Refs
const searchInput = useTemplateRef<typeof TextInput>('searchInput')

// Composables and External Data
const router = useRouter()
const publicVisitor = computed(() => isPublicVisitor())
const route = useRoute()
const groupedSpaces = useGroupedSpaceOptions()
const visibleSearchResults = computed(() => {
  return (searchResponse.value?.results || []).filter(isSearchResultVisible)
})

// A finished search that matched nothing. Not while a new search runs or after one failed.
const hasNoResults = computed(
  () =>
    Boolean(searchResponse.value?.summary) &&
    !visibleSearchResults.value.length &&
    !search.loading &&
    !search.error,
)

// After a migrate drops the index, frappe rebuilds it in the background.
const searchErrorText = computed(() =>
  search.error?.type == 'GameplanSearchIndexMissingError'
    ? 'Search is being updated. Results will be back in a few minutes.'
    : errorText(search.error, 'Search failed. Try again.'),
)

const activeFilterCount = computed(() =>
  Object.values(activeFilters.value).reduce((count, values) => count + (values?.length ?? 0), 0),
)

// API Calls Setup
const search = useCall<SearchResponse, SearchParams>({
  url: '/api/v2/method/gameplan.api.search_sqlite',
  immediate: false,
  onSuccess(response) {
    searchResponse.value = response
    if (query.value || hasActiveFilters() || sortBy.value) {
      saveSearchState(query.value, response)
    }
  },
})

// Searching needs the server, so offline it gets the same fallback as the other pages.
const offlineFailure = computed(() =>
  search.error && isOfflineError(search.error)
    ? {
        title: 'Search needs a connection',
        message: "You're offline. Reconnect and retry to search.",
      }
    : null,
)

const filterOptions = useCall<FilterOptions>({
  url: '/api/v2/method/gameplan.api.get_search_filter_options',
  immediate: true,
  initialData: {
    authors: {},
    projects: {},
    teams: {},
    doctypes: {},
    tags: {},
  },
})

// Computed Properties for Filter Options
const spacesFilterOptions = computed(() => {
  // Convert the projects dict from API to a Map for lookups
  const projectCounts = new Map()
  if (filterOptions.data?.projects) {
    Object.entries(filterOptions.data.projects).forEach(([projectName, count]) => {
      projectCounts.set(projectName, count)
      // Project IDs are looked up numerically elsewhere; add a numeric key only
      // when the name actually parses (Number() returns NaN, it never throws).
      const numericKey = Number(projectName)
      if (!Number.isNaN(numericKey)) {
        projectCounts.set(numericKey, count)
      }
    })
  }

  // Handle both flat and grouped space options
  const spaces = groupedSpaces.value
  if (!spaces || spaces.length === 0) {
    return []
  }

  const firstItem = spaces[0]

  // Check if it's grouped (has 'group' property) or flat (has 'label' property)
  if (firstItem && 'group' in firstItem) {
    // It's grouped - transform each group
    return spaces.map((group: any) => ({
      ...group,
      options: group.options.map((space: any) => ({
        ...space,
        count: projectCounts.get(space.value) || projectCounts.get(Number(space.value)) || 0,
      })),
    }))
  } else if (firstItem && 'label' in firstItem) {
    // It's flat - transform directly
    return spaces.map((space: any) => ({
      ...space,
      count: projectCounts.get(space.value) || projectCounts.get(Number(space.value)) || 0,
    }))
  }

  return []
})

const teamsFilterOptions = computed(() => {
  // Convert the teams dict from API to a Map for lookups
  const teamCounts = new Map()
  if (filterOptions.data?.teams) {
    Object.entries(filterOptions.data.teams).forEach(([teamName, count]) => {
      teamCounts.set(teamName, count)
    })
  }

  return activeCommunities.value.map((community) => ({
    value: community.name,
    label: community.title,
    count: teamCounts.get(community.name) || 0,
  }))
})

const authorQuery = computed(() => filterQueries.value.owner.trim())
const { results: matchingAuthors } = useUserSearch(() =>
  authorQuery.value ? { query: authorQuery.value, include_disabled: true, limit: 50 } : null,
)

const lookedUpAuthorCounts = ref<Record<string, number>>({})
const lookedUpAuthors = new Set<string>()
const authorCountsCall = useCall<Record<string, number>, { authors: string }>({
  url: '/api/v2/method/gameplan.api.get_search_author_counts',
  immediate: false,
})

watch(
  () => [
    ...matchingAuthors.value.map((user) => user.name),
    ...((activeFilters.value.owner || []) as string[]),
  ],
  async (names) => {
    if (publicVisitor.value || useSessionUser().isGuest) return
    const listed = filterOptions.data?.authors ?? {}
    const missing = [...new Set(names)].filter(
      (name) => !(name in listed) && !lookedUpAuthors.has(name),
    )
    if (!missing.length) return
    missing.forEach((name) => lookedUpAuthors.add(name))
    try {
      const counts = await authorCountsCall.submit({ authors: JSON.stringify(missing) })
      lookedUpAuthorCounts.value = { ...lookedUpAuthorCounts.value, ...counts }
    } catch {
      missing.forEach((name) => lookedUpAuthors.delete(name))
    }
  },
)

const authorsFilterOptions = computed(() => {
  const authorCounts = new Map<string, number>(
    Object.entries({ ...lookedUpAuthorCounts.value, ...filterOptions.data?.authors }),
  )

  // Disabled users stay in the list while they have indexed posts, so older posts
  // by people who have left can still be found by author.
  const candidates = authorQuery.value
    ? matchingAuthors.value.filter((user) => user.enabled || authorCounts.get(user.name))
    : [
        ...new Set([
          ...((activeFilters.value.owner || []) as string[]),
          ...[...authorCounts.entries()]
            .sort((a, b) => b[1] - a[1])
            .slice(0, OPTION_LIMIT)
            .map(([name]) => name),
        ]),
      ].map((name) => useUser(name))

  return candidates
    .map((user) => ({
      value: user.name,
      label: user.full_name,
      image: user.user_image,
      count: authorCounts.get(user.name) || 0,
    }))
    .sort((a, b) => b.count - a.count)
})

const tagsFilterOptions = computed(() => {
  // Convert the tags dict from API to filter options
  if (!filterOptions.data?.tags) {
    return []
  }

  return Object.entries(filterOptions.data.tags)
    .map(([tagName, count]) => ({
      value: tagName,
      label: tagName,
      count: count,
    }))
    .sort((a, b) => b.count - a.count) // Sort by count descending
})

// Keyboard shortcut handler
function handleKeyPress(event: KeyboardEvent) {
  if (isInputFocused()) {
    return
  }

  if (event.key === '/') {
    event.preventDefault()
    focusSearchInput()
    return
  }

  if (!isSearchCharacter(event)) {
    return
  }

  event.preventDefault()
  focusSearchInput()
  newSearch.value = true
  updateQuery(`${query.value}${event.key}`)
}

function focusSearchInput() {
  searchInput.value?.focus()
}

function isSearchCharacter(event: KeyboardEvent) {
  return (
    event.key.length === 1 && event.key !== ' ' && !event.ctrlKey && !event.metaKey && !event.altKey
  )
}

function isInputFocused() {
  const activeElement = document.activeElement
  return (
    activeElement?.tagName === 'INPUT' ||
    activeElement?.tagName === 'TEXTAREA' ||
    (activeElement as HTMLElement)?.contentEditable === 'true'
  )
}

// Lifecycle Hooks
onMounted(() => {
  const searchQuery = route.query.q
  if (typeof searchQuery === 'string') {
    query.value = searchQuery
    if (!loadSearchState(searchQuery) && searchQuery) {
      submit()
    }
  } else {
    clearStoredSearches()
  }
  // Add global keyboard shortcut listener
  document.addEventListener('keydown', handleKeyPress)
})

onUnmounted(() => {
  // Clean up event listener
  document.removeEventListener('keydown', handleKeyPress)
})

// Page Meta Configuration
usePageMeta(() => {
  return {
    title: 'Search',
  }
})

// Search and Query Management
function updateQuery(value: string) {
  query.value = value
  router.replace({ query: value ? { q: value } : {} })
}

const submit = debounce(function (text?: string) {
  newSearch.value = false
  feedbackGiven.value = false
  if (text !== undefined) {
    query.value = text
  }

  const searchQuery = text || query.value
  router.replace({
    query: searchQuery || hasActiveFilters() || sortBy.value ? { q: searchQuery } : {},
  })

  const params: SearchParams = { query: searchQuery }

  // Add filters if any are active
  if (hasActiveFilters()) {
    params.filters = JSON.stringify(activeFilters.value)
  }

  if (sortBy.value) {
    params.sort_by = sortBy.value
  }

  search.submit(params).catch(() => {})
}, 300)

// A search is something you asked for, so it is not revalidated with the lists
// (data/offline/resources.ts). One that failed for want of a connection is worth running
// again by itself: the page is showing a dead end the connection has just cleared.
onScopeDispose(
  onReconnect(() => {
    if (offlineFailure.value && query.value) submit(query.value)
  }),
)

function clearSearch() {
  query.value = ''
  newSearch.value = true
  feedbackGiven.value = false
  clearStoredSearches()
  router.replace({ query: {} })
  if (hasActiveFilters() || sortBy.value) {
    submit()
  } else {
    searchResponse.value = null
  }
}

// Filter Management
function hasActiveFilters(): boolean {
  return Object.values(activeFilters.value).some((filter) =>
    Array.isArray(filter) ? filter.length > 0 : Boolean(filter),
  )
}

function clearFilters() {
  activeFilters.value = {}
  sortBy.value = ''
  if (query.value) {
    submit()
  } else {
    searchResponse.value = null
    router.replace({ query: {} })
  }
}

// Select reports any option value. Every sort is a string, so ignore anything else.
function updateSort(value: unknown) {
  if (typeof value !== 'string') return
  sortBy.value = value
  submit()
}

function updateFilter(type: keyof SearchFilters, values: string[]) {
  if (values.length === 0) {
    delete activeFilters.value[type]
  } else {
    activeFilters.value[type] = values
  }
  submit()
}

function addFilter(type: keyof SearchFilters, value: string) {
  if (!activeFilters.value[type]) {
    activeFilters.value[type] = []
  }
  const currentFilter = activeFilters.value[type] as string[]
  if (!currentFilter.includes(value)) {
    currentFilter.push(value)
    submit()
  }
}

function removeFilter(type: keyof SearchFilters, value: string) {
  const currentFilter = activeFilters.value[type] as string[]
  if (currentFilter) {
    const index = currentFilter.indexOf(value)
    if (index > -1) {
      currentFilter.splice(index, 1)
      if (currentFilter.length === 0) {
        delete activeFilters.value[type]
      }
      submit()
    }
  }
}

// Search State Persistence
function getStorageKey(query: string) {
  return `${STORAGE_KEY_PREFIX}${useSessionUser().name}:${query}`
}

function loadSearchState(searchQuery: string) {
  // Public results must be checked again after a tier change, move, or archive.
  if (publicVisitor.value) return false
  const saved = localStorage.getItem(getStorageKey(searchQuery))
  if (saved) {
    const state = JSON.parse(saved)
    // Check if stored result is less than 30 minutes old
    if (Date.now() - state.timestamp < 30 * 60 * 1000) {
      searchResponse.value = state.results
      // Restore active filters if they exist
      if (state.filters) {
        // Searches saved before the Type filter was removed may still carry it.
        const { doctype: _doctype, ...filters } = state.filters
        activeFilters.value = filters
      }
      sortBy.value = state.sortBy || ''
      newSearch.value = false
      return true
    }
    // Remove expired results
    localStorage.removeItem(getStorageKey(searchQuery))
  }
  return false
}

function saveSearchState(searchQuery: string, results: SearchResponse) {
  if (publicVisitor.value) return
  const state = {
    results,
    filters: activeFilters.value,
    sortBy: sortBy.value,
    timestamp: Date.now(),
  }
  try {
    localStorage.setItem(getStorageKey(searchQuery), JSON.stringify(state))
  } catch {}
}

function clearStoredSearches() {
  for (let i = 0; i < localStorage.length; i++) {
    const key = localStorage.key(i)
    if (key?.startsWith(STORAGE_KEY_PREFIX)) {
      localStorage.removeItem(key)
    }
  }
}

// Navigation and Routing
function getItemRoute(item: SearchResultItem) {
  switch (item.doctype) {
    case 'GP Discussion':
      return {
        name: 'Discussion',
        params: {
          communityId: item.team || getSpace(item.project)?.team,
          spaceId: item.project,
          postId: item.name,
        },
        query: {
          comment: 'first_post',
        },
      }
    case 'GP Task':
      return {
        name: 'SpaceTask',
        params: {
          communityId: item.team || getSpace(item.project)?.team,
          spaceId: item.project,
          taskId: item.name,
        },
      }
    case 'GP Page':
      return {
        name: 'SpacePage',
        params: {
          communityId: item.team || getSpace(item.project)?.team,
          spaceId: item.project,
          pageId: item.name,
        },
      }
    case 'GP Comment':
      if (item.reference_doctype === 'GP Discussion') {
        return {
          name: 'Discussion',
          params: {
            communityId: item.team || getSpace(item.project)?.team,
            spaceId: item.project,
            postId: item.reference_name,
          },
          query: { comment: item.name },
        }
      }
      if (item.reference_doctype === 'GP Task') {
        return {
          name: 'SpaceTask',
          params: {
            communityId: item.team || getSpace(item.project)?.team,
            spaceId: item.project,
            taskId: item.reference_name,
          },
          query: { comment: item.name },
        }
      }
      return {}
    default:
      return {}
  }
}

function trimBeforeMatch(content: string) {
  const matchIndex = content.indexOf('<mark>')
  if (matchIndex === -1) return content
  const wordsBefore = content.slice(0, matchIndex).split(' ')
  if (wordsBefore.length <= 8) return content
  return '...' + wordsBefore.slice(-8).join(' ') + content.slice(matchIndex)
}

function isSearchResultVisible(item: SearchResultItem) {
  if (!item.project) return true

  // Search spans every community the user can access, joined or not — the backend
  // already filters results by permission. Only hide results from archived spaces;
  // if the space isn't in the local cache, still show it (the server allowed it).
  const space = getSpace(item.project)
  return !space || !space.archived_at
}

// "Dev Patel · Comment · Design"
function resultMeta(item: SearchResultItem) {
  const type = item.doctype.replace('GP ', '')
  const space = item.project ? getSpace(item.project)?.title : undefined
  const replies =
    sortBy.value === 'comments_count desc' && ['GP Discussion', 'GP Task'].includes(item.doctype)
      ? `${item.comments_count ?? 0} ${item.comments_count === 1 ? 'reply' : 'replies'}`
      : undefined
  return [useUser(item.author).full_name, type, space, replies].filter(Boolean).join(' · ')
}

// relativeTimestamp() reads a site-time string, but the index stores Unix seconds.
function siteDatetime(unix: number) {
  const systemTimezone = getConfig('systemTimezone')
  const at = dayjs.unix(unix)
  return (systemTimezone ? at.tz(systemTimezone) : at).format('YYYY-MM-DD HH:mm:ss')
}

// Feedback System
function submitFeedback(isHelpful: boolean) {
  let feedback = useNewDoc<GPSearchFeedback>('GP Search Feedback', {
    helpful: isHelpful ? 'Yes' : 'No',
    user: useSessionUser().name,
    query: query.value,
  })

  feedback
    .submit()
    .then(() => {
      feedbackGiven.value = true
    })
    .catch(() => {})
}
</script>
<style>
mark {
  background-color: var(--surface-amber-2);
  color: var(--ink-gray-8);
  font-weight: 500;
}
</style>
