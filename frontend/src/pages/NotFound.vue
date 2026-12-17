<template>
  <div>
    <!-- A page with a parent keeps its phone header, so the up button still leads out. -->
    <PageHeaderMobile v-if="upTo" class="sm:hidden" :title="shownTitle">
      <template #prefix>
        <PageHeaderUpButton :to="upTo" />
      </template>
    </PageHeaderMobile>
    <PageHeader :class="{ 'hidden sm:flex': upTo }">
      <!-- The caller's trail says "Not found", which a visitor must not be told. -->
      <Breadcrumbs v-if="anonymous" :items="[{ label: shownTitle }]" />
      <slot v-else name="breadcrumbs">
        <Breadcrumbs :items="[{ label: loadFailedFor ? shownTitle : 'Not found' }]" />
      </slot>
    </PageHeader>
    <div class="body-container py-8">
      <!-- The guard sends a visitor here when the Community or Space list failed to load,
           with the page they asked for kept in `redirect` for Retry. -->
      <LoadError
        v-if="loadFailedFor"
        :message="errorText(communityDataError, 'Could not load this page.')"
        @retry="retry"
      >
        <Button
          v-if="anonymous"
          variant="subtle"
          label="Log in"
          :href="loginToDestination"
          target="_self"
        />
      </LoadError>
      <!-- Not signed in: the page may well exist for a member whose session ran out, so
           say so without confirming it, and offer the way back in. -->
      <EmptyStateBox
        v-else-if="anonymous"
        icon="lucide-link-2-off"
        :title="shownTitle"
        description="The link may be wrong, or you may need to log in to see this page."
      >
        <Button class="mt-4" variant="subtle" label="Log in" :href="loginHref" target="_self" />
      </EmptyStateBox>
      <EmptyStateBox v-else icon="lucide-link-2-off" :title="title" :description="description">
        <Button class="mt-4" variant="subtle" label="Go to Home" :route="homeRoute" />
      </EmptyStateBox>
    </div>
  </div>
</template>

<script setup lang="ts">
// The /404 route, and the in-place state for a space, discussion or profile that is
// missing or out of reach. Rendered inside the app shell, so the sidebar stays.
import { computed } from 'vue'
import { useRoute, useRouter, type RouteLocationRaw } from 'vue-router'
import { Breadcrumbs, Button, PageHeader, PageHeaderMobile, usePageMeta } from 'frappe-ui'
import EmptyStateBox from '@/components/EmptyStateBox.vue'
import LoadError from '@/components/LoadError.vue'
import PageHeaderUpButton from '@/components/PageHeaderUpButton.vue'
import { getHomeRoute } from '@/router'
import { communityDataError, reloadCommunityData } from '@/data/spaces'
import { errorText } from '@/utils'
import { isAnonymousVisitor, loginUrl, useLoginUrl } from '@/utils/publicAccess'

const anonymous = isAnonymousVisitor()
const loginHref = useLoginUrl()

const props = withDefaults(
  defineProps<{
    title?: string
    description?: string
    /** The parent page, for the up button in the phone header. */
    upTo?: RouteLocationRaw
  }>(),
  {
    title: 'Page not found',
    description: 'The link is invalid, or you no longer have access to this page.',
  },
)

defineSlots<{
  /** The trail to the missing page, ending in "Not found". Defaults to "Not found" alone. */
  breadcrumbs?: () => unknown
}>()

const homeRoute = computed(() => getHomeRoute())

const route = useRoute()
const router = useRouter()
// The in-app address of the page that could not load. Only a path, so Retry stays in the app.
// Only the router's own not-found page with a failed load counts: this component also sits
// inside other pages, whose address may carry an unrelated `redirect`.
const loadFailedFor = computed(() => {
  if (route.name !== 'NotFound' || !communityDataError.value) return null
  const redirect = route.query.redirect
  return typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')
    ? redirect
    : null
})

// After login, open the page that failed, not this one: signed in, this address shows a
// plain not-found once the failure is gone.
const loginToDestination = computed(() =>
  loginUrl(loadFailedFor.value ? router.resolve(loadFailedFor.value).href : undefined),
)

async function retry() {
  // Read it first: a successful reload clears the error, and with it loadFailedFor.
  const destination = loadFailedFor.value
  await reloadCommunityData()
  if (!communityDataError.value && destination) await router.replace(destination)
}

const shownTitle = computed(() => {
  if (loadFailedFor.value) return 'Could not load page'
  return anonymous ? 'Page unavailable' : props.title
})

usePageMeta(() => ({ title: shownTitle.value }))
</script>
