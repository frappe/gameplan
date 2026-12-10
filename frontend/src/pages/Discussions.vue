<template>
  <PageHeaderMobile v-if="communityState.doc" class="sm:hidden" :title="feedTitle">
    <template v-if="!publicVisitor" #prefix>
      <PageHeaderBackButton :fallback-route="{ name: 'Home' }" />
    </template>
    <button
      type="button"
      class="inline-flex max-w-full items-center gap-1 transition active:opacity-60"
      @click="menuOpen = true"
    >
      <PageHeaderMobileTitle :title="feedTitle" />
      <span class="size-4 shrink-0 text-ink-gray-5 lucide-chevron-down" aria-hidden="true" />
    </button>
    <template #suffix>
      <PublicLoginButtons v-if="publicVisitor" />
      <Button
        v-else
        variant="solid"
        icon-left="lucide-plus"
        label="New"
        :route="{ name: 'NewDiscussion', params: { communityId } }"
      />
    </template>
  </PageHeaderMobile>

  <BottomSheet v-model:open="menuOpen" :title="community?.title || 'Community'">
    <CommunityMenu
      class="pb-6"
      :communityId="communityId"
      :activeFeedType="feedType"
      @navigate="menuOpen = false"
    />
  </BottomSheet>
  <PageHeader class="hidden sm:flex">
    <div class="flex min-w-0 items-center gap-1">
      <span class="min-w-0 truncate px-0.5 py-1 text-md-medium text-ink-gray-9">Discussions</span>
    </div>
    <div class="flex items-center gap-2">
      <Button
        v-if="!publicVisitor && !isCommunityBanned(communityId, useSessionUser())"
        variant="solid"
        icon-left="lucide-plus"
        label="New discussion"
        :route="{ name: 'NewDiscussion', params: { communityId } }"
      />
    </div>
  </PageHeader>
  <div class="body-container pt-5 pb-40">
    <p
      v-if="isCommunityBanned(communityId, useSessionUser())"
      class="mb-4 text-base text-ink-gray-5"
    >
      You are banned from participating in this Community. You can still read accessible content.
    </p>
    <LastPostReminder v-if="!publicVisitor" class="mb-3" />

    <DiscussionFeedBar
      v-if="!publicVisitor"
      v-model="currentFeed"
      :counts="{ unread: communityUnreadCount, participating: participatingUnreadCount }"
      @mark-all-as-read="confirmMarkAllAsRead"
    />

    <KeepAlive>
      <DiscussionList
        class="-mx-3"
        :filters="filters"
        :orderBy="() => discussionOrderBy"
        :cacheKey="communityFeedKey(communityId, feedType)"
        :key="JSON.stringify(filters)"
        :empty-state="feedEmptyStates[feedType]"
      />
    </KeepAlive>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { isCommunityBanned } from '@/utils/permissions'
import { useSessionUser } from '@/data/users'
import {
  BottomSheet,
  PageHeader,
  PageHeaderBackButton,
  PageHeaderMobile,
  PageHeaderMobileTitle,
  Button,
  dialog,
  usePageMeta,
} from 'frappe-ui'
import { useRouter } from 'vue-router'
import CommunityMenu from '@/components/CommunityMenu.vue'
import DiscussionFeedBar from '@/components/DiscussionFeedBar.vue'
import DiscussionList from '@/components/DiscussionList.vue'
import LastPostReminder from '@/components/LastPostReminder.vue'
import PublicLoginButtons from '@/components/Public/PublicLoginButtons.vue'
import { communityFeedKey, reloadDiscussionLists } from '@/data/discussions'
import { communityState } from '@/data/communityState'
import { useCommunity } from '@/data/communities'
import { feedEmptyStates, feedTitles, type FeedType } from '@/data/discussionFeeds'
import { discussionOrderBy } from '@/data/discussionSort'
import { getSpaceUnreadCount, spaces } from '@/data/spaces'
import {
  fetchParticipatingUnreadCount,
  getParticipatingUnreadCount,
  markCommunityAsRead,
} from '@/data/unreadCount'
import { isPublicVisitor } from '@/utils/publicAccess'

interface Props {
  communityId: string
  feedType?: FeedType
}

const props = withDefaults(defineProps<Props>(), {
  feedType: 'recent',
})

const menuOpen = ref(false)
const router = useRouter()
const publicVisitor = computed(() => isPublicVisitor())

const filters = computed(() => ({
  team: props.communityId,
  feed_type: props.feedType,
}))

const feedTitle = computed(() => feedTitles[props.feedType])

const community = useCommunity(() => props.communityId)
const communitySpaces = computed(() => {
  return (spaces.data || []).filter((space) => {
    return !space.archived_at && space.team === props.communityId
  })
})
const communityUnreadCount = computed(() => {
  return communitySpaces.value.reduce((total, space) => total + getSpaceUnreadCount(space.name), 0)
})
const participatingUnreadCount = computed(() => {
  return getParticipatingUnreadCount(props.communityId)
})
const currentFeed = computed({
  get: () => props.feedType,
  set(feedType: FeedType) {
    if (feedType !== props.feedType) router.push(feedRoute(feedType))
  },
})
watch(
  () => props.communityId,
  (communityId) => {
    if (communityId && !publicVisitor.value) fetchParticipatingUnreadCount(communityId)
  },
  { immediate: true },
)

function feedRoute(feedType: FeedType) {
  if (feedType === 'recent') {
    return { name: 'Discussions', params: { communityId: props.communityId } }
  }

  return {
    name: 'DiscussionsTab',
    params: { communityId: props.communityId, feedType },
  }
}

// The phone's version of "Mark all as read" in the desktop community menu, without its
// date picker: on a phone the Unread tab is the place to clear everything at once.
function confirmMarkAllAsRead() {
  dialog.confirm({
    title: `Mark all discussions in ${community.value?.title || 'this community'} as read?`,
    message: 'Their unread counts will be cleared.',
    confirmLabel: 'Mark all as read',
    onConfirm: async () => {
      await markCommunityAsRead(props.communityId)
      reloadDiscussionLists()
    },
  })
}

usePageMeta(() => ({ title: feedTitle.value }))
</script>
