<template>
  <div class="body-container py-8">
    <ConnectionFailure
      class="mx-auto max-w-2xl px-6"
      v-bind="loadFailureCopy(`this ${what}`)"
      @retry="retry"
    />
  </div>
</template>

<script setup lang="ts">
// Where the router sends a space or community it can't check offline: it may well exist.
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { usePageMeta } from 'frappe-ui'
import ConnectionFailure from '@/components/ConnectionFailure.vue'
import { loadFailureCopy } from '@/data/loadFailure'
import { isOnline } from '@/data/online'
import { communityDataError, reloadCommunityData } from '@/data/spaces'

const route = useRoute()
const router = useRouter()
const what = computed(() => (route.query.what === 'community' ? 'community' : 'space'))

usePageMeta(() => ({
  title: isOnline.value ? `Can't load this ${what.value}` : "Can't load this offline",
}))

async function retry() {
  const redirect = route.query.redirect
  await reloadCommunityData()
  if (communityDataError.value) return
  await router.replace(typeof redirect === 'string' ? redirect : { name: 'Home' })
}
</script>
