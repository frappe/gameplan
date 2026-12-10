<template>
  <template v-if="!standalone">
    <PageHeaderMobile class="sm:hidden" title="Community guidelines" />
    <PageHeader class="hidden sm:flex">
      <Breadcrumbs
        class="h-7"
        :items="[{ label: 'Community guidelines', route: { name: 'Guidelines' } }]"
      />
    </PageHeader>
  </template>
  <div
    :class="
      standalone
        ? 'h-screen overflow-y-auto bg-surface-base px-4 pb-40 pt-16'
        : 'body-container pb-40 pt-5'
    "
  >
    <div class="mx-auto w-full max-w-[770px]">
      <GameplanLogo v-if="standalone" class="mb-8 size-10 rounded-[10px]" />
      <h1 class="text-2xl font-semibold text-ink-gray-9">Community guidelines</h1>
      <LoadError
        v-if="guidelines.error && !guidelines.data"
        class="mt-6"
        :message="errorText(guidelines.error, 'Could not load the guidelines.')"
        @retry="guidelines.reload()"
      />
      <template v-else-if="guidelines.data?.content">
        <p v-if="guidelines.data.updated_at" class="mt-1.5 text-p-sm text-ink-gray-5">
          Last edited {{ timeAgo(guidelines.data.updated_at) }}
        </p>
        <div class="prose prose-v3 mt-6 max-w-none" v-html="guidelines.data.content" />
      </template>
      <EmptyStateBox
        v-else-if="guidelines.data"
        class="mt-6"
        icon="lucide-book-open"
        title="No guidelines yet"
        :description="
          isAdmin
            ? 'Write them in Admin settings, and they show up here and on the sign-up form.'
            : 'This community hasn\'t written its guidelines yet.'
        "
      >
        <Button
          v-if="isAdmin"
          class="mt-4"
          variant="subtle"
          label="Write guidelines"
          :route="{
            name: 'AdminSettings',
            query: { tab: 'site', setting: 'community_guidelines' },
          }"
        />
      </EmptyStateBox>
      <Button
        v-if="standalone"
        class="mt-8"
        variant="subtle"
        label="Sign in"
        :href="loginUrl('/g')"
      />
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Breadcrumbs, Button, PageHeader, PageHeaderMobile, useCall, usePageMeta } from 'frappe-ui'
import EmptyStateBox from '@/components/EmptyStateBox.vue'
import GameplanLogo from '@/components/GameplanLogo.vue'
import LoadError from '@/components/LoadError.vue'
import { session } from '@/data/session'
import { useSessionUser } from '@/data/users'
import { errorText, timeAgo } from '@/utils'
import { isGlobalAdmin } from '@/utils/permissions'
import { isPublicVisitor, loginUrl } from '@/utils/publicAccess'

usePageMeta(() => ({ title: 'Community guidelines' }))

const standalone = computed(() => !session.isLoggedIn && !isPublicVisitor())
const isAdmin = computed(() => session.isLoggedIn && isGlobalAdmin(useSessionUser()))

const guidelines = useCall<{ content: string; updated_at: string }>({
  url: '/api/v2/method/gameplan.site_settings.get_guidelines',
  method: 'GET',
  cacheKey: 'community-guidelines',
})
</script>
