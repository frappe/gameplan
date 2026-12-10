import { computed, reactive, ref, watch } from 'vue'
import { call, useCall } from 'frappe-ui'
import type { GPUserProfile } from '@/types/doctypes'
import { isNetworkError } from './offline/requests'
import { usePager } from './usePager'

interface Person extends Pick<GPUserProfile, 'name' | 'user' | 'bio' | 'modified'> {
  discussions_count: number
  comments_count: number
  reactions_given: number
  reactions_received: number
}

export type PeopleSortField =
  | 'full_name'
  | 'modified'
  | 'discussions_count'
  | 'comments_count'
  | 'reactions_received'
  | 'reactions_given'

type PeopleSortDirection = 'asc' | 'desc'

const sortChoices: { label: string; value: PeopleSortField }[] = [
  { label: 'Name', value: 'full_name' },
  { label: 'Last updated', value: 'modified' },
  { label: 'Posts', value: 'discussions_count' },
  { label: 'Replies', value: 'comments_count' },
  { label: 'Reactions received', value: 'reactions_received' },
  { label: 'Reactions given', value: 'reactions_given' },
]

export const peopleSortOptions = [
  { label: 'Sort by', value: '' as const, disabled: true },
  ...sortChoices,
]

export const peopleSearch = ref('')
export const peopleSortField = ref<PeopleSortField>('modified')
export const peopleSortDirection = ref<PeopleSortDirection>('desc')

export function sortPeopleBy(field: PeopleSortField) {
  if (peopleSortField.value === field) {
    peopleSortDirection.value = peopleSortDirection.value === 'asc' ? 'desc' : 'asc'
    return
  }
  peopleSortField.value = field
  peopleSortDirection.value = field === 'full_name' ? 'asc' : 'desc'
}

const PAGE_SIZE = 50

type FirstPageParams = {
  order_by: PeopleSortField
  descending: boolean
  start: number
  limit: number
}
type FirstPage = ReturnType<typeof useCall<Person[], FirstPageParams>> & {
  cacheLoaded?: Promise<unknown>
}
const firstPages = new Map<string, FirstPage>()

function firstPage(field: PeopleSortField, direction: PeopleSortDirection) {
  const key = `${field}:${direction}`
  let page = firstPages.get(key)
  if (!page) {
    page = useCall<Person[], FirstPageParams>({
      url: '/api/v2/method/gameplan.api.get_people',
      params: { order_by: field, descending: direction === 'desc', start: 0, limit: PAGE_SIZE },
      cacheKey: ['People', field, direction],
      immediate: false,
    }) as FirstPage
    firstPages.set(key, page)
  }
  return page
}

async function loadFirstPage() {
  const page = firstPage(peopleSortField.value, peopleSortDirection.value)
  await Promise.all([page.reload(), page.cacheLoaded])
  if (page.error && (!isNetworkError(page.error) || !page.data)) throw page.error
  return page.data ?? []
}

const pager = usePager<Person>(
  (start) =>
    !start && !peopleSearch.value
      ? loadFirstPage()
      : call<Person[]>('gameplan.api.get_people', {
          query: peopleSearch.value,
          order_by: peopleSortField.value,
          descending: peopleSortDirection.value === 'desc',
          start,
          limit: PAGE_SIZE,
        }),
  () => PAGE_SIZE,
)

/** The People list, searched, sorted and paged on the server. The session user comes first. */
export const people = reactive({
  data: computed(() => (pager.error.value && !pager.rows.value.length ? null : pager.rows.value)),
  error: pager.error,
  loading: pager.loading,
  isFinished: pager.isFinished,
  hasNextPage: pager.hasNextPage,
  reload: pager.reload,
  next: pager.next,
})

watch([peopleSearch, peopleSortField, peopleSortDirection], () => people.reload())
