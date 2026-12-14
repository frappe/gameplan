<template>
  <router-view v-slot="{ Component, route }">
    <PageHeaderMobile
      v-if="space && !route.meta.hideHeader"
      class="sm:hidden"
      :title="space?.title || 'Space'"
    >
      <button
        type="button"
        class="inline-flex max-w-full items-center gap-1 transition active:opacity-60"
        @click="menuOpen = true"
      >
        <PageHeaderMobileTitle :title="space?.title || 'Space'">
          <template #prefix>
            <SpaceIcon :icon="space?.icon" class="size-5 text-ink-gray-6" />
          </template>
        </PageHeaderMobileTitle>
        <PushPin
          v-if="isSpacePinned(spaceId)"
          class="size-3.5 shrink-0 text-ink-gray-5"
          aria-hidden="true"
        />
        <span class="size-4 shrink-0 text-ink-gray-5 lucide-chevron-down" aria-hidden="true" />
      </button>
      <template #prefix>
        <PageHeaderUpButton :to="{ name: 'Discussions', params: { communityId } }" />
      </template>
      <template #suffix>
        <PublicLoginButtons v-if="publicVisitor" />
        <Button
          v-if="!publicVisitor && isSpaceFeedRoute(route.name) && canStartDiscussion"
          variant="solid"
          icon-left="lucide-plus"
          label="New"
          :route="{
            name: 'NewDiscussion',
            params: { communityId },
            query: { spaceId },
          }"
        />
        <SpaceHeaderActionsTarget placement="mobile" />
      </template>
    </PageHeaderMobile>
    <BottomSheet v-model:open="menuOpen" :title="community?.title || 'Community'">
      <CommunityMenu
        class="pb-6"
        :communityId="communityId"
        :activeSpaceId="spaceId"
        @navigate="menuOpen = false"
      />
    </BottomSheet>
    <PageHeader v-if="space && !route.meta.hideHeader" class="hidden sm:flex">
      <div class="flex w-full items-center justify-between gap-3">
        <div class="flex min-w-0 items-center gap-2">
          <SpaceBreadcrumbs :spaceId="spaceId" />
          <Badge v-if="space?.archived_at">Archived</Badge>
          <SpaceHeaderActionsTarget placement="title" class="shrink-0" />
        </div>
        <SpaceHeaderActionsTarget />
        <PublicLoginButtons v-if="publicVisitor" />
      </div>
    </PageHeader>
    <component class="flex-1" v-if="space" :is="Component" :space="space" />
    <SpaceUnavailable v-else :communityId="communityId" />
  </router-view>
</template>
<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter, type RouteRecordNameGeneric } from 'vue-router'
import { BottomSheet, PageHeaderMobile, PageHeaderMobileTitle, PageHeader, Button } from 'frappe-ui'
import PageHeaderUpButton from '@/components/PageHeaderUpButton.vue'
import SpaceHeaderActionsTarget from '@/components/SpaceHeaderActionsTarget.vue'
import PushPin from '@/components/icons/PushPin.vue'
import { useSpace, canPostInSpace, forgetArchivedSpace, trackSpaceVisit } from '@/data/spaces'
import CommunityMenu from '@/components/CommunityMenu.vue'
import SpaceUnavailable from '@/components/SpaceUnavailable.vue'
import SpaceBreadcrumbs from '@/components/SpaceBreadcrumbs.vue'
import SpaceIcon from '@/components/SpaceIcon.vue'
import PublicLoginButtons from '@/components/Public/PublicLoginButtons.vue'
import { isSpacePinned } from '@/data/pinnedSpaces'
import { useCommunity } from '@/data/communities'
import { useOwnedRouteWrites } from '@/composables/useOwnedRouteWrites'
import { isPublicVisitor } from '@/utils/publicAccess'
import { whenOnline } from '@/data/online'

const props = defineProps<{
  communityId: string
  spaceId: string
}>()

const router = useRouter()
// Named apart from the slot-scoped `route` in the template above: that one is the route
// this page is rendering, this one is the URL the browser is actually on.
const currentRoute = useRoute()
const community = useCommunity(() => props.communityId)
const menuOpen = ref(false)
const space = useSpace(() => props.spaceId)
// The mobile twin of the "New discussion" button in SpaceDiscussions, so it asks the same
// question: who may start a discussion here, not who may edit the space.
const canStartDiscussion = computed(() => canPostInSpace(space.value))
const publicVisitor = computed(() => isPublicVisitor())

function isSpaceFeedRoute(name: RouteRecordNameGeneric) {
  return name === 'SpaceDiscussions' || name === 'SpaceDiscussionsTab'
}

// This page also renders behind the settings overlay, where the URL belongs to /settings/*
// and healing it from here would navigate the app off the settings route, closing the dialog.
// Wait for the URL to be ours again instead — the mismatch is still worth correcting then.
const runWhenOwned = useOwnedRouteWrites(
  () => routeParam(currentRoute.params.spaceId) === props.spaceId,
)

// A space can only be reached under the community that owns it. If the URL carries a stale
// community (e.g. after a move), heal it to the canonical route instead of rendering a mismatch.
// Reads its state when it runs, not when it was queued, so a deferred heal can't pair the
// community of the space we started on with the space the URL ended up on.
function healStaleCommunityInUrl() {
  const canonicalCommunityId = space.value?.team
  if (!canonicalCommunityId || canonicalCommunityId === props.communityId) return
  router.replace({
    name: 'Space',
    params: { communityId: canonicalCommunityId, spaceId: props.spaceId },
  })
}

watch(space, () => runWhenOwned(healStaleCommunityInUrl), { immediate: true })

function routeParam(value: string | string[] | undefined) {
  return Array.isArray(value) ? value[0] : value
}

onMounted(() => {
  // A missed visit only leaves the space's read state as it was; the next visit records it.
  if (space.value && !publicVisitor.value) {
    whenOnline(() => trackSpaceVisit(props.spaceId).catch(() => {}))
  }
})

// A space archived here stays in the sidebar only while you are on it.
watch(
  () => props.spaceId,
  (_spaceId, previousSpaceId) => forgetArchivedSpace(previousSpaceId),
)
onUnmounted(() => forgetArchivedSpace(props.spaceId))
</script>
