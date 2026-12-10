<template>
  <PageHeaderMobile class="sm:hidden" title="My submissions">
    <template #prefix>
      <PageHeaderBackButton :fallback-route="{ name: 'More' }" />
    </template>
  </PageHeaderMobile>
  <PageHeader class="hidden sm:flex">
    <Breadcrumbs
      class="h-7"
      :items="[{ label: 'My submissions', route: { name: 'MySubmissions' } }]"
    />
  </PageHeader>
  <div class="body-container pt-5 pb-40">
    <p class="text-base text-ink-gray-6">
      Track submissions awaiting approval, read moderator feedback, and open approved posts.
    </p>
    <MyTrustLevels />
    <div class="mt-5">
      <ApprovalQueue />
    </div>
  </div>
</template>
<script setup lang="ts">
import {
  Breadcrumbs,
  PageHeader,
  PageHeaderBackButton,
  PageHeaderMobile,
  usePageMeta,
} from 'frappe-ui'
import ApprovalQueue from '@/components/ApprovalQueue.vue'
import MyTrustLevels from '@/components/MyTrustLevels.vue'

usePageMeta(() => ({ title: 'My submissions' }))
</script>
