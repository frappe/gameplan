<template>
  <!-- Visitors page through lists as the server-rendered pages do, one address per page. -->
  <nav v-if="previous || next" aria-label="Pagination" class="flex flex-wrap justify-center gap-2">
    <Button
      v-if="previous"
      variant="subtle"
      icon-left="lucide-chevron-left"
      label="Previous page"
      :href="publicPageLink(-1)"
      target="_self"
    />
    <Button
      v-if="next"
      variant="subtle"
      icon-right="lucide-chevron-right"
      label="Next page"
      :href="publicPageLink(1)"
      target="_self"
    />
  </nav>
</template>

<script setup lang="ts">
import { Button } from 'frappe-ui'
import { publicPageLink } from '@/utils/publicAccess'

defineProps<{
  previous: boolean
  next: boolean
}>()
</script>
