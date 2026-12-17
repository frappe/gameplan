<template>
  <!-- Visitors page through lists as the server-rendered pages do, one address per page. -->
  <nav v-if="previous || next" aria-label="Pagination" class="flex flex-wrap justify-center gap-2">
    <Button
      v-if="previous"
      variant="subtle"
      icon-left="lucide-chevron-left"
      label="Previous page"
      :href="pageLink(-1)"
      target="_self"
    />
    <Button
      v-if="next"
      variant="subtle"
      icon-right="lucide-chevron-right"
      label="Next page"
      :href="pageLink(1)"
      target="_self"
    />
  </nav>
</template>

<script setup lang="ts">
import { Button } from 'frappe-ui'
import { useRoute, useRouter } from 'vue-router'
import { publicPageStart, PUBLIC_PAGE_SIZE } from '@/utils/publicAccess'

defineProps<{
  previous: boolean
  next: boolean
}>()

const route = useRoute()
const router = useRouter()

function pageLink(direction: -1 | 1): string {
  const page = publicPageStart(route.query.page) / PUBLIC_PAGE_SIZE + 1 + direction
  return router.resolve({ path: route.path, query: page > 1 ? { page: String(page) } : {} }).href
}
</script>
