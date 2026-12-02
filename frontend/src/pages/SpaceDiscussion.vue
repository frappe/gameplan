<template>
  <div class="flex" v-if="space">
    <!-- Keyed so opening another discussion mounts a fresh view instead of reusing this one -->
    <DiscussionView
      :key="postId"
      class="w-full"
      :postId="postId"
      :read-only-mode="Boolean(space?.archived_at) || $readOnlyMode || publicVisitor"
    />
  </div>
  <SpaceUnavailable v-else :communityId="communityId" />
</template>

<script setup lang="ts">
import { computed } from 'vue'
import DiscussionView from '@/components/DiscussionView.vue'
import SpaceUnavailable from '@/components/SpaceUnavailable.vue'
import { useSpace } from '@/data/spaces'
import { isPublicVisitor } from '@/utils/publicAccess'

interface Props {
  communityId: string
  spaceId: string
  postId: string
  slug?: string
}

const props = defineProps<Props>()
const space = useSpace(() => props.spaceId)
const publicVisitor = computed(() => isPublicVisitor())
</script>
