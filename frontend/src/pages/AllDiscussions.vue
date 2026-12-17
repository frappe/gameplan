<template>
  <PageHeaderMobile class="sm:hidden" :title="feedTitle">
    <template v-if="!publicVisitor" #prefix>
      <PageHeaderBackButton :fallback-route="{ name: 'Home' }" />
    </template>
    <template #suffix>
      <PublicLoginButtons v-if="publicVisitor" />
      <Button
        v-else
        variant="solid"
        icon-left="lucide-plus"
        label="New"
        :route="{ name: 'LegacyNewDiscussion' }"
      />
    </template>
  </PageHeaderMobile>
  <PageHeader class="hidden sm:flex">
    <span class="min-w-0 truncate px-0.5 py-1 text-lg-medium text-ink-gray-9">All discussions</span>
    <Button
      v-if="!publicVisitor"
      variant="solid"
      icon-left="lucide-plus"
      label="New discussion"
      :route="{ name: 'LegacyNewDiscussion' }"
    />
    <PublicLoginButtons v-else />
  </PageHeader>
  <div class="body-container pt-5 pb-40">
    <template v-if="!publicVisitor">
      <LastPostReminder class="mb-3" />
      <DiscussionFeedBar v-model="currentFeed" :counts="{ unread: unreadCount }" />
    </template>

    <!-- The feed is filtered by the Community list and its rows link through the Space
         list, so without them it would read as empty or fail to draw. -->
    <LoadError
      v-if="communityDataError"
      :message="errorText(communityDataError, 'Could not load discussions.')"
      @retry="reloadCommunityData"
    />
    <KeepAlive v-else>
      <DiscussionList
        class="-mx-3"
        :filters="filters"
        :orderBy="() => discussionOrderBy"
        :showPinned="false"
        showCommunity
        :cacheKey="`AllDiscussions-${feedType}`"
        :key="`${JSON.stringify(filters)}-${$route.query.page ?? 1}`"
        :empty-state="feedEmptyStates[feedType]"
      />
    </KeepAlive>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button, PageHeader, PageHeaderBackButton, PageHeaderMobile, usePageMeta } from 'frappe-ui'
import { useRouter } from 'vue-router'
import DiscussionFeedBar from '@/components/DiscussionFeedBar.vue'
import DiscussionList from '@/components/DiscussionList.vue'
import LastPostReminder from '@/components/LastPostReminder.vue'
import LoadError from '@/components/LoadError.vue'
import PublicLoginButtons from '@/components/Public/PublicLoginButtons.vue'
import { activeCommunities } from '@/data/communities'
import { feedEmptyStates, feedTitles, type FeedType } from '@/data/discussionFeeds'
import { discussionOrderBy } from '@/data/discussionSort'
import { communityDataError, getSpaceUnreadCount, reloadCommunityData, spaces } from '@/data/spaces'
import { errorText } from '@/utils'
import { isPublicVisitor } from '@/utils/publicAccess'

const props = withDefaults(defineProps<{ feedType?: FeedType }>(), {
  feedType: 'recent',
})

const router = useRouter()
const publicVisitor = isPublicVisitor()

const feedTitle = computed(() => feedTitles[props.feedType])

// Communities hidden from the rail stay out of this feed too: "all" means every
// community you have joined, not every one you can read.
const joinedCommunityIds = computed(() => activeCommunities.value.map((c) => c.name))

const filters = computed(() => {
  const team: [string, string[]] = ['in', joinedCommunityIds.value]
  return { team, feed_type: props.feedType }
})

const unreadCount = computed(() => {
  const joined = new Set(joinedCommunityIds.value)
  return (spaces.data || []).reduce((total, space) => {
    if (space.archived_at || !space.team || !joined.has(space.team)) return total
    return total + getSpaceUnreadCount(space.name)
  }, 0)
})

const currentFeed = computed({
  get: () => props.feedType,
  set(feedType: FeedType) {
    if (feedType === props.feedType) return
    router.push(
      feedType === 'recent'
        ? { name: 'AllDiscussions' }
        : { name: 'AllDiscussionsTab', params: { feedType } },
    )
  },
})

usePageMeta(() => ({ title: feedTitle.value }))
</script>
