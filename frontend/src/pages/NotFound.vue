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
      <EmptyStateBox
        v-else
        icon="lucide-link-2-off"
        :title="shownTitle"
        :description="
          anonymous
            ? 'The link may be wrong, or you may need to log in to see this page.'
            : description
        "
      >
        <Button
          class="mt-4"
          variant="subtle"
          :label="anonymous ? 'Log in' : 'Go to Home'"
          :href="anonymous ? loginHref : undefined"
          :target="anonymous ? '_self' : undefined"
          :route="anonymous ? undefined : homeRoute"
        />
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
const loadFailedFor = computed(() => {
  if (route.name !== 'NotFound' || !communityDataError.value) return null
  const redirect = route.query.redirect
  return typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')
    ? redirect
    : null
})
const loginToDestination = computed(() =>
  loginUrl(loadFailedFor.value ? router.resolve(loadFailedFor.value).href : undefined),
)

async function retry() {
  const destination = loadFailedFor.value
  await reloadCommunityData()
  if (!communityDataError.value && destination) await router.replace(destination)
}

const shownTitle = computed(() =>
  loadFailedFor.value ? 'Could not load page' : anonymous ? 'Page unavailable' : props.title,
)

usePageMeta(() => ({ title: shownTitle.value }))
</script>
