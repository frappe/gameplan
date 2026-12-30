<template>
  <div class="body-container py-8">
    <ConnectionFailure
      class="mx-auto max-w-2xl px-6"
      v-bind="loadFailureCopy(`this ${what}`)"
      :refused-offline="refusedOffline"
      @retry="retry"
    />
  </div>
</template>

<script setup lang="ts">
// Where the router sends a space or community it can't check offline: it may well exist.
import { computed, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { usePageMeta } from 'frappe-ui'
import ConnectionFailure from '@/components/ConnectionFailure.vue'
import { loadFailureCopy } from '@/data/loadFailure'
import { isNetworkError, isOnline, OfflineError } from '@/data/online'
import { communities } from '@/data/communities'
import { reloadCommunityData, spaces } from '@/data/spaces'

const route = useRoute()
const router = useRouter()
const what = computed(() => (route.query.what === 'community' ? 'community' : 'space'))
const refusedWhenOpened = ref(!isOnline.value)
watch(
  () => route.fullPath,
  () => {
    refusedWhenOpened.value = !isOnline.value
  },
)
const failedWhileOnline = computed(() =>
  [communities.error, spaces.error].some(
    (error) => isNetworkError(error) && !(error instanceof OfflineError),
  ),
)
const refusedOffline = computed(
  () => !isOnline.value || (refusedWhenOpened.value && !failedWhileOnline.value),
)

usePageMeta(() => ({
  title:
    isOnline.value && !refusedOffline.value
      ? `Can't load this ${what.value}`
      : "Can't load this offline",
}))

// The router's own guard holds a click until the reload ends, so the route can't tell that the
// reader has chosen another page. Leave guards run before that one.
let isLeaving = false
onBeforeRouteLeave(() => {
  isLeaving = true
})

async function retry() {
  const redirect = route.query.redirect
  isLeaving = false
  await reloadCommunityData()
  if (isLeaving) return
  if (!communities.error || communities.data?.length) {
    await router.replace(typeof redirect === 'string' ? redirect : { name: 'Home' })
  }
  refusedWhenOpened.value = !isOnline.value
}
</script>
