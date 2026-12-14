import { computed } from 'vue'
import { useLocalStorage } from '@vueuse/core'
import type { DropdownOptions, OrderBy } from 'frappe-ui'
import { refuseOffline } from './online'

const defaultDiscussionOrderBy: OrderBy = 'last_post_at desc'

export const discussionSortChoices: { label: string; value: OrderBy }[] = [
  { label: 'Latest activity', value: 'last_post_at desc' },
  { label: 'Oldest activity', value: 'last_post_at asc' },
  { label: 'Newest created', value: 'creation desc' },
  { label: 'Most discussed', value: 'comments_count desc' },
]

const storedOrderBy = useLocalStorage<OrderBy>('gameplan:discussionSort', defaultDiscussionOrderBy)

export const discussionOrderBy = computed<OrderBy>({
  get: () => normalizeDiscussionOrderBy(storedOrderBy.value),
  set: (value) => {
    storedOrderBy.value = normalizeDiscussionOrderBy(value)
  },
})

export const discussionSortLabel = computed(
  () => discussionSortChoices.find((choice) => choice.value === discussionOrderBy.value)!.label,
)

export const discussionSortMenuOptions = computed<DropdownOptions>(() => [
  {
    group: 'Sort by',
    options: discussionSortChoices.map((choice) => ({
      label: choice.label,
      icon: discussionOrderBy.value === choice.value ? 'lucide-check' : null,
      // Another order is a new request, so offline it would keep the label and not the rows.
      onClick: () => {
        if (!refuseOffline()) discussionOrderBy.value = choice.value
      },
    })),
  },
])

function normalizeDiscussionOrderBy(value: unknown): OrderBy {
  const match = discussionSortChoices.find((choice) => choice.value === value)
  return match ? match.value : defaultDiscussionOrderBy
}
