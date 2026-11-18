<template>
  <NotFound
    v-if="notFound"
    title="Discussion not found"
    description="It may have been deleted, or you no longer have access to it."
    :up-to="spaceRoute"
  >
    <template #breadcrumbs>
      <SpaceBreadcrumbs :spaceId="currentSpaceId" :items="[{ label: 'Not found' }]" />
    </template>
  </NotFound>
  <div class="relative flex h-full flex-col" v-else>
    <PageHeaderMobile class="sm:hidden" :title="mobileHeaderTitle">
      <template #prefix>
        <PageHeaderUpButton :to="spaceRoute" />
      </template>
    </PageHeaderMobile>
    <PageHeader class="hidden sm:flex">
      <SpaceBreadcrumbs
        class="flex print:hidden"
        :spaceId="currentSpaceId"
        :items="[{ label: discussion.doc?.title || postId, onClick: scrollToTop }]"
      />
      <span class="hidden text-md-medium text-ink-gray-8 print:inline">
        {{ [communityTitle, space?.title].filter(Boolean).join(' / ') }}
      </span>
    </PageHeader>
    <div class="discussion-container">
      <!-- Only when nothing is cached: a refresh keeps the current copy on screen. -->
      <div v-if="discussion.loading && !discussion.doc">
        <div
          class="sticky -top-px z-[1] flex w-full items-center bg-surface-base pb-2 pt-2 sm:top-0 sm:pt-14"
        >
          <Avatar size="xl" label="A" class="me-3 shrink-0 animate-pulse sm:hidden">
            <div></div>
          </Avatar>
          <Avatar size="lg" label="A" class="me-3 hidden shrink-0 animate-pulse sm:inline-flex">
            <div></div>
          </Avatar>
          <div class="flex flex-col md:block">
            <div class="text-base-medium bg-surface-gray-2 animate-pulse w-20 h-4"></div>
          </div>
          <div class="ms-auto flex space-x-2">
            <Button>
              <template #icon>
                <div class="animate-pulse w-20 h-8"></div>
              </template>
            </Button>
          </div>
        </div>
        <div class="flex items-start justify-between space-x-1">
          <h1 class="flex items-center text-3xl-semibold animate-pulse">
            <span class="bg-surface-gray-3 h-5.5 w-32"> </span>
            <span class="bg-surface-gray-3 h-5.5 w-20 ms-2"> </span>
            <span class="bg-surface-gray-3 h-5.5 w-40 ms-2"> </span>
          </h1>
        </div>
      </div>
      <template v-else-if="discussion.doc">
        <div
          :class="{
            'rounded-6 border mt-14 pt-2 pb-4 px-3 sm:px-5 -mx-3 sm:-mx-5 focus-within:border-outline-gray-3':
              editingPost,
          }"
          @keydown.ctrl.enter.capture.stop="updatePost"
          @keydown.meta.enter.capture.stop="updatePost"
          @keydown.esc="cancelEdit"
        >
          <!--
            While pinned, this row masks the content scrolling under it, so it has to
            be at least as wide as anything that content can paint. A selected image
            draws a ring 4px outside its own box, and that box is already the full
            width of the column. A row that stopped at the column edge left the ring's
            two vertical edges visible above it, running up to the page header. The
            negative margins bleed the row out to the container's padding edge, and the
            padding puts its contents back where they were.

            While editing, the row also holds Save and Discard, so it stays pinned on wider
            screens to keep them in reach on a long post. On a phone it scrolls away instead:
            pinned, it would cover the line being typed in a keyboard-shrunk viewport.
          -->
          <div
            class="flex items-center bg-surface-base pb-2 pt-2"
            :class="
              editingPost
                ? 'w-full sm:sticky sm:top-0 sm:z-[1] sm:-mx-5 sm:w-auto sm:px-5'
                : 'sticky -top-px z-[1] -mx-3 px-3 sm:-mx-5 sm:px-5 sm:top-0 sm:pt-14'
            "
          >
            <UserProfileLink class="me-3" :user="discussion.doc.owner">
              <UserAvatarWithHover class="sm:hidden" size="xl" :user="discussion.doc.owner" />
              <UserAvatarWithHover
                class="hidden sm:inline-flex"
                size="lg"
                :user="discussion.doc.owner"
              />
            </UserProfileLink>
            <div class="flex flex-col md:block">
              <UserProfileLink
                class="text-md-medium text-ink-gray-8 hover:text-ink-gray-9 sm:text-base-medium"
                :user="discussion.doc.owner"
              >
                {{ $user(discussion.doc.owner).full_name }}
                <span class="hidden md:inline text-ink-gray-7">&nbsp;&middot;&nbsp;</span>
              </UserProfileLink>
              <Tooltip :text="fullTimestamp(discussion.doc.creation)">
                <time
                  class="text-p-base text-ink-gray-5 sm:text-base"
                  :datetime="discussion.doc.creation"
                >
                  {{ relativeTimestamp(discussion.doc.creation) }}
                </time>
              </Tooltip>
            </div>
            <div class="ms-auto flex items-center gap-2 print:hidden">
              <template v-if="editingPost">
                <Button
                  v-if="canAddPostPoll"
                  icon-left="lucide-bar-chart-2"
                  label="Poll"
                  variant="ghost"
                  @click="addPostPoll"
                />
                <Button label="Discard" @click="cancelEdit" />
                <Button
                  variant="solid"
                  :label="postUploading ? 'Uploading…' : 'Save'"
                  :loading="discussion.setValue.loading"
                  :disabled="!canSavePost"
                  @click="updatePost"
                />
              </template>
              <Dropdown
                v-if="!readOnlyMode"
                align="end"
                :button="{
                  icon: 'lucide-more-horizontal',
                  variant: 'ghost',
                  label: 'Discussion options',
                }"
                :options="actionMenu"
              />
            </div>
            <StickyRowFade v-if="!editingPost || !isMobileViewport" />
          </div>
          <div :class="{ 'pb-4 mt-1': !editingPost }">
            <div class="flex items-start justify-between space-x-1">
              <h1 v-if="!editingPost" class="flex items-center text-3xl-semibold" ref="postTitleEl">
                <Tooltip v-if="discussion.doc.closed_at" text="This discussion is closed">
                  <span class="lucide-lock me-2 h-4 w-4 text-ink-gray-6" />
                </Tooltip>
                <span class="text-ink-gray-8">
                  <CensoredText :text="discussion.doc.title" />
                </span>
              </h1>
            </div>
            <div class="mt-2 flex items-center text-base" v-show="!editingPost">
              <span class="text-ink-gray-5">
                {{
                  discussion.doc.participants_count == 1
                    ? `1 participant`
                    : `${discussion.doc.participants_count} participants`
                }}
              </span>
              <template v-if="discussion.doc.views > 1">
                <span class="px-1.5 text-ink-gray-7">&middot;</span>
                <span class="text-ink-gray-5"> {{ discussion.doc.views }} views </span>
              </template>
            </div>
          </div>
          <div ref="mainPostContentEl" :aria-busy="isPostDraftLoading" :inert="isPostDraftLoading">
            <div v-if="isPostDraftLoading" role="status" class="mb-2 text-sm text-ink-gray-5">
              Loading draft…
            </div>
            <div v-if="editingPost" class="w-full">
              <div class="mb-2">
                <input
                  v-if="editingPost"
                  type="text"
                  class="w-full bg-transparent border-0 text-ink-gray-8 px-0 py-0.5 text-3xl-semibold focus:ring-0"
                  ref="title"
                  v-model="postTitle"
                  placeholder="Title"
                  :disabled="isPostDraftLoading"
                />
              </div>
            </div>
            <!-- An empty body renders as nothing at all, which reads as a broken page rather
                 than an empty post. Say so explicitly. -->
            <p
              v-if="!editingPost && isEditorContentEmpty(discussion.doc.content)"
              class="text-p-base text-ink-gray-5"
            >
              This post has no content.
            </p>
            <DiscussionViewEditor
              ref="postEditor"
              :content="
                editingPost && postDraftData ? postDraftData.content : discussion.doc.content
              "
              :editable="editingPost && !isPostDraftLoading"
              :quote-source-id="`discussion:${discussion.doc.name}`"
              :author="discussion.doc.owner"
              @change="onPostEditorChange"
            />
            <ErrorMessage
              v-if="editingPost"
              class="mt-2"
              :message="extractServerMessage(postDiscardError)"
            />
          </div>
          <div v-if="highlightedReply && !editingPost" class="mt-6">
            <div
              ref="highlightCard"
              class="cursor-pointer rounded-6 border border-outline-gray-2 bg-surface-gray-2/40 px-4 py-4 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 sm:px-5 sm:py-5"
              role="button"
              tabindex="0"
              @click="commentsArea?.scrollToCommentById(highlightedReply.name)"
              @keydown.enter.prevent="commentsArea?.scrollToCommentById(highlightedReply.name)"
              @keydown.space.prevent="commentsArea?.scrollToCommentById(highlightedReply.name)"
            >
              <div class="flex items-center gap-3">
                <span class="flex items-center gap-1.5 text-base-semibold text-ink-gray-9">
                  <span class="lucide-badge-check h-4 w-4" />
                  Accepted answer
                </span>
                <span class="ml-auto truncate text-sm text-ink-gray-5">
                  by {{ $user(highlightedReply.highlighted_by).full_name }} &middot;
                  {{ dayjsLocal(highlightedReply.highlighted_at).fromNow() }}
                </span>
              </div>
              <div class="mt-4 flex items-center gap-2">
                <UserAvatarWithHover size="sm" :user="highlightedReply.owner" />
                <span class="text-sm-medium text-ink-gray-7">
                  {{ $user(highlightedReply.owner).full_name }}
                </span>
              </div>
              <div class="prose-v3 mt-3 max-w-none text-ink-gray-7">
                <p class="!my-0 line-clamp-3">{{ highlightedReply.content }}</p>
              </div>
            </div>
          </div>
          <div class="mt-3" v-show="!editingPost">
            <Reactions
              doctype="GP Discussion"
              :name="discussion.doc.name"
              :read-only-mode="
                readOnlyMode ||
                Boolean(discussion.doc?.hidden_at || discussion.doc?.spam_removed_at)
              "
            />
          </div>
          <button
            v-if="highlightedReply && !editingPost"
            type="button"
            class="mt-6 block w-full rounded-6 border border-outline-gray-2 px-4 py-4 text-start transition-colors hover:bg-surface-gray-1 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 sm:px-5"
            @click="commentsArea?.scrollToCommentById(highlightedReply.name)"
          >
            <span class="flex min-w-0 items-center gap-1.5 text-base text-ink-gray-5">
              <span class="lucide-badge-check size-4 shrink-0 text-ink-gray-8" />
              <span class="shrink-0 text-base-medium text-ink-gray-8">Accepted answer</span>
              <span>&middot;</span>
              <span class="truncate text-ink-gray-6">
                {{ $user(highlightedReply.owner).full_name }}
              </span>
            </span>
            <span
              v-if="highlightedReply.content"
              class="mt-2 line-clamp-3 text-p-base text-ink-gray-7"
            >
              {{ highlightedReply.content }}
            </span>
          </button>
        </div>
        <CommentsArea
          doctype="GP Discussion"
          :name="discussion.doc.name"
          :space="space"
          :newCommentsFrom="discussion.doc.last_unread_comment?.toString()"
          :read-only-mode="
            readOnlyMode || Boolean(discussion.doc?.hidden_at || discussion.doc?.spam_removed_at)
          "
          :closed="Boolean(discussion.doc.closed_at)"
          :can-reopen="canEditDiscussion"
          :reopening="discussion.reopenDiscussion.loading"
          @reopen="reopenDiscussion"
          :hide-new-comment="editingPost"
          :activity-version="activityVersion"
          :can-highlight-comments="canHighlightComments"
          :highlighted-reply="highlightedReply?.name"
          @highlight-comment="highlightComment"
          @unhighlight-comment="unhighlightComment"
          @new-activity="onNewActivity"
          ref="commentsArea"
          @composer-resize="scheduleScrollToTopPlacement"
        />
        <QuoteBacklinksPopover :store="richQuotes" @select="scrollToQuotingComment" />
        <Dialog
          title="Move discussion to another space"
          @close="
            () => {
              discussionMoveDialog.project = null
            }
          "
          v-model:open="discussionMoveDialog.show"
        >
          <Combobox
            :options="spaceOptions"
            v-model="discussionMoveDialog.project"
            placeholder="Select a space"
            class="w-full"
            autofocus
            open-on-click
          />
          <ErrorMessage
            class="mt-2"
            :message="
              discussion.moveToProject.error &&
              errorText(discussion.moveToProject.error, 'Could not move the discussion. Try again.')
            "
          />
          <template #actions>
            <Button
              class="w-full"
              variant="solid"
              :loading="discussion.moveToProject.loading"
              @click="moveToSpace"
            >
              {{
                discussionMoveDialog.project
                  ? `Move to ${useSpace(discussionMoveDialog.project).value?.title}`
                  : 'Move'
              }}
            </Button>
          </template>
        </Dialog>
        <Dialog
          title="Pin discussion"
          @close="
            () => {
              pinDialog.show = false
              pinDialog.pinToCategory = false
            }
          "
          v-model:open="pinDialog.show"
        >
          <p class="text-p-base text-ink-gray-6 mb-3">
            When a discussion is pinned, it shows up on top of the discussion list.
          </p>

          <div class="space-y-2">
            <label class="flex items-center justify-between">
              <div>
                <div class="text-base-medium text-ink-gray-9 mb-1">Pin to community</div>
                <div class="text-sm text-ink-gray-5" v-if="pinDialog.pinToCategory">
                  Show in all {{ communityTitle }} discussions
                </div>
                <div class="text-sm text-ink-gray-5" v-else>Show in {{ space?.title }} only</div>
              </div>
              <Switch size="sm" v-model="pinDialog.pinToCategory" />
            </label>
          </div>
          <template #actions>
            <div class="flex">
              <Button
                class="ms-auto"
                variant="solid"
                :loading="discussion.pinDiscussion.loading"
                @click="
                  () => {
                    discussion.pinDiscussion
                      .submit({ pin_scope: pinDialog.pinToCategory ? 'Category' : 'Space' })
                      .then(() => {
                        pinDialog.show = false
                        pinDialog.pinToCategory = false
                      })
                      .catch(() => {})
                  }
                "
              >
                Pin discussion
              </Button>
            </div>
          </template>
        </Dialog>
        <RevisionsDialog
          v-model="showRevisionsDialog"
          doctype="GP Discussion"
          :name="discussion.doc.name"
          fieldname="content"
        />
      </template>
      <!-- Offline and never cached: say so and offer a Retry, not the catch-all below. -->
      <OfflineContentFallback
        v-else-if="discussion.isFinished && isOfflineFailure"
        class="mx-auto mt-14 max-w-2xl px-6"
        v-bind="loadFailureCopy('this discussion')"
        @retry="discussion.reload()"
      />
      <!-- Fetch finished, but there is no doc and no recognised not-found/forbidden error.
           Fail visibly instead of rendering a blank page. Gated on isFinished so the
           pre-fetch tick (useFetch defers its first execute by a microtask) doesn't flash
           an error. -->
      <LoadError
        v-else-if="discussion.isFinished"
        class="mt-14"
        :message="errorText(discussion.error, 'Could not load this discussion.')"
        @retry="discussion.reload()"
      />
    </div>
    <div
      v-if="!isMobileViewport && !editingPost"
      ref="scrollToTopControl"
      class="fixed right-3 z-[2] grid h-9 place-content-center print:hidden"
      :style="{ bottom: `${scrollToTopBottomOffset}px` }"
    >
      <Button
        v-if="showScrollToTop"
        variant="ghost"
        icon="lucide-arrow-up"
        label="Scroll to top"
        tooltip="Scroll to top"
        @click="scrollToTop"
      />
    </div>
  </div>
  <SlowModeDialog
    v-if="showSlowMode && discussion.doc"
    v-model:open="showSlowMode"
    :discussion="String(discussion.doc.name)"
    @saved="discussion.reload()"
  />
  <ReportDialog
    v-if="showReport && discussion.doc"
    v-model:open="showReport"
    doctype="GP Discussion"
    :name="String(discussion.doc.name)"
  />
</template>

<script setup lang="ts">
import ReportDialog from './ReportDialog.vue'
import SlowModeDialog from './SlowModeDialog.vue'
import { canReport } from '@/data/reporting'
import { call as moderationCall } from 'frappe-ui'
import {
  ref,
  computed,
  defineAsyncComponent,
  nextTick,
  onMounted,
  onBeforeUnmount,
  provide,
  reactive,
  watch,
  useTemplateRef,
} from 'vue'
import { useRouter, useRoute } from 'vue-router'
import {
  dayjsLocal,
  PageHeaderMobile,
  PageHeader,
  Combobox,
  Avatar,
  Dropdown,
  Dialog,
  Tooltip,
  usePageMeta,
  Switch,
  dialog,
  toast,
  useList,
} from 'frappe-ui'
import { until, useEventListener } from '@vueuse/core'
import type { Editor } from '@tiptap/vue-3'
import Reactions from './Reactions.vue'
import UserAvatarWithHover from './UserAvatarWithHover.vue'
import CommentsArea from '@/components/CommentsArea.vue'
import DiscussionViewEditor from './editor/DiscussionViewEditor.vue'
import PageHeaderUpButton from './PageHeaderUpButton.vue'
import UserProfileLink from './UserProfileLink.vue'
// Lazy: htmldiff-js + motion-v only load when a viewer opens edit history.
const RevisionsDialog = defineAsyncComponent(() => import('./RevisionsDialog.vue'))
import SpaceBreadcrumbs from './SpaceBreadcrumbs.vue'
import LoadError from './LoadError.vue'
import OfflineContentFallback from './OfflineContentFallback.vue'
import StickyRowFade from './StickyRowFade.vue'
import NotFound from '@/pages/NotFound.vue'
import { isOfflineError, loadFailureCopy } from '@/data/loadFailure'
import {
  copyToClipboard,
  errorText,
  extractServerMessage,
  fullTimestamp,
  hasPendingUpload,
  isEditorContentEmpty,
  relativeTimestamp,
} from '@/utils'
import { confirmDelete } from '@/utils/confirmDelete'
import { whenOnline } from '@/data/online'
import { refuseOffline } from '@/data/offline/requests'
import { getSpace, useSpace } from '@/data/spaces'
import { useCommunity } from '@/data/communities'
import { useGroupedSpaceOptions } from '@/data/groupedSpaces'
import { reloadDiscussionLists, useDiscussion } from '@/data/discussions'
import { provideThreadReactions } from '@/data/reactions'
import { useDraftSync } from '@/data/useDraftSync'
import { tags } from '@/data/tags'
import { shellScrollContainer, useShellScrolled } from 'frappe-ui'
import { useIsMobile } from '@/utils/useIsMobile'
import { provideRichQuotes } from '@/components/RichQuoteExtension/useRichQuotes'
import QuoteBacklinksPopover from '@/components/RichQuoteExtension/QuoteBacklinksPopover.vue'
import { refreshUnreadCountForProjects } from '@/data/unreadCount'
import { useSessionUser } from '@/data/users'
import {
  canDeleteContent,
  canModerateSpace,
  canEditContent,
  canHighlightComment,
  canMoveOrPinContent,
  canMoveContentToSpace,
} from '@/utils/permissions'
import { captureError } from '@/utils/errorReporting'
import type { GPPoll } from '@/types/doctypes'
import {
  POLL_FIELDS,
  isPollDraftReady,
  contentHasPoll,
  pollDraftInContent,
  postedPollInContent,
  threadPollsKey,
} from '@/components/PollBlock/poll-draft'
import { useCommandPaletteCommands } from './CommandPalette/registry'
import { useOwnedRouteWrites } from '@/composables/useOwnedRouteWrites'
import { isAnonymousVisitor } from '@/utils/publicAccess'
import CensoredText from '@/components/CensoredText.vue'

const props = defineProps<{
  postId: string
  readOnlyMode?: boolean
}>()

const router = useRouter()
const route = useRoute()
const spaceRoute = computed(() => ({
  name: 'SpaceDiscussions',
  params: { communityId: route.params.communityId, spaceId: route.params.spaceId },
}))
// This view also renders behind the settings overlay, where the URL belongs to /settings/*.
// Rewriting it from there would both throw (no postId param to spread) and navigate the app
// off the settings route, closing the dialog. A page may only rewrite a URL it owns.
const runWhenOwned = useOwnedRouteWrites(() => route.name === 'Discussion')
const isMobileViewport = useIsMobile()
const commentsArea = useTemplateRef('commentsArea')
const scrollToTopControl = useTemplateRef<HTMLElement>('scrollToTopControl')
const postEditor = useTemplateRef<{ editor: Editor | null }>('postEditor')
const mainPostContentEl = ref<HTMLElement | null>(null)
const postTitleEl = useTemplateRef<HTMLElement>('postTitleEl')

const scrollToTopThreshold = 200
const scrollToTopRestingOffset = 12
const scrollToTopComposerGap = 4
const isScrolled = useShellScrolled({ threshold: scrollToTopThreshold })
const scrollContainerEl = shellScrollContainer
const showScrollToTop = ref(false)
const scrollToTopBottomOffset = ref(scrollToTopRestingOffset)
let scrollToTopPlacementFrame = 0

function scheduleScrollToTopPlacement() {
  if (scrollToTopPlacementFrame) return
  scrollToTopPlacementFrame = requestAnimationFrame(() => {
    scrollToTopPlacementFrame = requestAnimationFrame(() => {
      scrollToTopPlacementFrame = 0
      // Composer layout can clamp scrollTop without dispatching a scroll event.
      // Read it after the layout has painted, then let the control mount before measuring.
      showScrollToTop.value = (scrollContainerEl.value?.scrollTop ?? 0) > scrollToTopThreshold
      nextTick(updateScrollToTopPlacement)
    })
  })
}

function updateScrollToTopPlacement() {
  const control = scrollToTopControl.value
  const composer = commentsArea.value?.composerElement
  if (!control || !composer || !showScrollToTop.value) {
    scrollToTopBottomOffset.value = scrollToTopRestingOffset
    return
  }

  const controlRect = control.getBoundingClientRect()
  const composerRect = composer.getBoundingClientRect()
  // Test the control where it would sit without the composer. Measuring the
  // already-raised rect would make the result oscillate between the two positions.
  const restingBottom = window.innerHeight - scrollToTopRestingOffset
  const restingTop = restingBottom - controlRect.height
  const overlapsHorizontally =
    controlRect.left < composerRect.right && controlRect.right > composerRect.left
  const overlapsVertically = restingTop < composerRect.bottom && restingBottom > composerRect.top
  scrollToTopBottomOffset.value =
    overlapsHorizontally && overlapsVertically
      ? window.innerHeight - composerRect.top + scrollToTopComposerGap
      : scrollToTopRestingOffset
}

watch(isScrolled, scheduleScrollToTopPlacement)
useEventListener(window, 'resize', scheduleScrollToTopPlacement)

function scrollToTop() {
  shellScrollContainer.value?.scrollTo({ top: 0, behavior: 'smooth' })
}
const discussion = useDiscussion(props.postId)
// In-app navigation skips the router's server canonicalization for speed, so a stale link to a
// discussion deleted or moved out of reach after local data loaded would otherwise render a blank
// detail view. Show a not-found state in place (keeping the URL) rather than redirecting to the
// NotFound route: the URL stays valid, so refreshing re-runs the load and recovers if access was
// only transiently denied (e.g. a just-joined community still propagating). Only a definitive
// missing/forbidden response counts — never a transient network/5xx error, which would wrongly
// bury a valid discussion.
const notFound = computed(() => isMissingOrForbidden(discussion.error))
function isMissingOrForbidden(error: unknown): boolean {
  // useDoc surfaces a FrappeResponseError whose `type` is the backend exception name (there's no
  // HTTP status on it). A deleted/never-existed doc is DoesNotExistError; one in a now-inaccessible
  // space is PermissionError. Anything else (network/5xx) is transient and must NOT bury a valid
  // discussion behind the not-found state.
  const type = (error as { type?: string } | null)?.type
  return type === 'DoesNotExistError' || type === 'PermissionError'
}
const isOfflineFailure = computed(() => isOfflineError(discussion.error))
const showTitleInMobileHeader = ref(false)
const mobileHeaderTitle = computed(() =>
  showTitleInMobileHeader.value ? discussion.doc?.title || 'Discussion' : 'Discussion',
)

provideThreadReactions('GP Discussion', props.postId)
const richQuotes = provideRichQuotes()
richQuotes.setPostContentEl(() => mainPostContentEl.value)

function scrollToQuotingComment(commentId: string) {
  commentsArea.value?.scrollToCommentById(commentId)
}

const editingPost = ref(false)
const postDiscardError = ref<unknown>(null)
// snapshot of title/content captured when edit mode opens, so we can detect
// unsaved changes and confirm before discarding them
const editSnapshot = ref<{ title: string; content: string } | null>(null)
const discussionMoveDialog = reactive<{
  show: boolean
  project: string | null
}>({
  show: false,
  project: null,
})
const pinDialog = reactive<{
  show: boolean
  pinToCategory: boolean
}>({
  show: false,
  pinToCategory: false,
})
const showSlowMode = ref(false)
const showRevisionsDialog = ref(false)

// The poll written into the opening post. The thread's polls come from CommentsArea; this
// one renders inside the post, so the post's own editor needs it provided here.
const openingPolls = useList<GPPoll>({
  doctype: 'GP Poll',
  fields: POLL_FIELDS,
  filters: { discussion: props.postId, opening_post: 1 },
  limit: 1,
  transform: (data) => data.map((d) => ({ ...d, doctype: 'GP Poll' })),
})
provide(threadPollsKey, {
  polls: openingPolls,
  space: () => space.value,
  readOnlyMode: () => props.readOnlyMode,
})

// While the post is being edited, its title/body live in an auto-saved draft instead of
// being mutated on discussion.doc directly. The draft survives reloads and navigation, and
// silently restores if the edit is reopened. Dormant until editingPost flips true.
const originalEdit = ref<{ title: string; content: string; modified: string } | null>(null)
const savingWatchedEdit = ref(false)
const postDraft = useDraftSync({
  identity: () => ({
    type: 'Discussion',
    mode: 'Edit',
    referenceDoctype: 'GP Discussion',
    referenceName: props.postId,
  }),
  enabled: editingPost,
  initialPayload: () => ({
    title: originalEdit.value?.title ?? discussion.doc?.title ?? '',
    content: originalEdit.value?.content ?? discussion.doc?.content ?? '',
  }),
})
const postDraftData = postDraft.data
const isPostDraftLoading = postDraft.isLoading

// Writable view of the draft's title. The input keeps its place in the layout while the
// draft resolves, so it has to read as empty and swallow writes until then.
const postTitle = computed({
  get: () => postDraftData.value?.title ?? '',
  set: (value: string) => {
    if (postDraftData.value) postDraftData.value.title = value
  },
})

function onPostEditorChange(value: string) {
  // Ignored unless this editor is in edit mode with a resolved draft behind it — while it
  // displays the saved post, or while the draft is still loading, it owns no buffer.
  if (!editingPost.value || !postDraftData.value) return
  postDraftData.value.content = value
}

// The scroll container is owned by the shell (Desktop/MobileShell) and registers
// asynchronously — and re-registers across desktop↔mobile layout swaps — so bind the
// scroll listener reactively as the element becomes available rather than once at mount.
watch(
  scrollContainerEl,
  (el, prev) => {
    prev?.removeEventListener('scroll', updateMobileHeaderTitle)
    el?.addEventListener('scroll', updateMobileHeaderTitle)
    updateMobileHeaderTitle()
  },
  { immediate: true },
)

onMounted(() => {
  scrollToUnread()
})

onBeforeUnmount(() => {
  cancelAnimationFrame(scrollToTopPlacementFrame)
  scrollContainerEl.value?.removeEventListener('scroll', updateMobileHeaderTitle)
})

function updateMobileHeaderTitle() {
  if (!isMobileViewport.value) {
    showTitleInMobileHeader.value = false
    return
  }

  const titleElement = postTitleEl.value
  if (!titleElement || editingPost.value) {
    showTitleInMobileHeader.value = false
    return
  }

  const scrollContainer = scrollContainerEl.value
  if (!scrollContainer) return
  const containerTop = scrollContainer.getBoundingClientRect().top
  const mobileHeaderHeight = parseFloat(
    getComputedStyle(document.documentElement).getPropertyValue('--mobile-header-height'),
  )

  showTitleInMobileHeader.value =
    titleElement.getBoundingClientRect().bottom <= containerTop + mobileHeaderHeight
}

watch([() => discussion.doc?.title, editingPost, isMobileViewport], () => {
  nextTick(updateMobileHeaderTitle)
})

async function scrollToUnread() {
  if (!discussion.doc) {
    // Wait for the doc to load, but give up the moment it resolves to missing/forbidden — both so
    // we don't await a doc that will never arrive, and so we stop reading the errored resource
    // (which throws once its store entry is dropped). notFound is checked first so the `||`
    // short-circuits before touching discussion.doc when the fetch failed.
    await until(() => notFound.value || Boolean(discussion.doc)).toBeTruthy()
    if (notFound.value || !discussion.doc) return
  }

  canonicalizeRoute()

  let doc = discussion.doc
  if (
    !isAnonymousVisitor() &&
    route.name === 'Discussion' &&
    !route.query.comment &&
    !route.query.poll &&
    !route.query.fromSearch &&
    (doc?.last_unread_comment || doc?.last_unread_poll)
  ) {
    if (doc.last_unread_comment) {
      router.replace({
        query: {
          comment: doc.last_unread_comment || undefined,
        },
      })
    } else if (doc.last_unread_poll) {
      router.replace({
        query: {
          poll: doc.last_unread_poll || undefined,
        },
      })
    }
  }

  if (!isAnonymousVisitor() && route.name === 'Discussion' && route.params.postId === doc?.name) {
    whenOnline(() =>
      discussion.trackVisit
        .submit()
        .then(() => refreshUnreadCountForProjects([doc.project]))
        .catch(() => {}),
    )
  }
}

// Methods
function copyLink() {
  let location = window.location
  let url = `${location.origin}${location.pathname}`
  copyToClipboard(url)
}

function routeParam(value: string | string[] | undefined) {
  return Array.isArray(value) ? value[0] : value
}

function moveToSpace() {
  const targetSpace = discussionMoveDialog.project
  if (targetSpace) {
    discussion.moveToProject
      .submit({
        project: targetSpace,
      })
      .then(() => {
        nextTick(() => {
          discussionMoveDialog.show = false
          discussionMoveDialog.project = null

          // Route to the space we asked for, not the one read back off the doc: the doc's
          // refetch lands after this callback, so reading discussion.doc.project here still
          // returns the old space and the URL stays on it - leaving the sidebar highlighting
          // a space the discussion no longer belongs to.
          //
          // The slug has to be passed too. A move never changes it, but the canonical-route
          // guard treats a missing slug as "not canonical yet" and falls back to fetching the
          // discussion from the server - a request it memoizes for a second, so a move made
          // soon after the page loaded is answered with the pre-move copy and the URL bounces
          // straight back to the old space.
          router.replace({
            name: 'Discussion',
            params: {
              communityId: getSpace(targetSpace)?.team,
              spaceId: targetSpace,
              postId: discussion.doc?.name,
              slug: route.params.slug,
            },
          })
        })
      })
      .catch(() => {
        discussionMoveDialog.show = true
      })
  }
}

// A post needs both halves: saving an empty body over a real one leaves a post that renders
// as a blank page for everyone, with no way back except the revision history.
const postPollDraft = computed(() => pollDraftInContent(postDraftData.value?.content))
const postUploading = computed(() => hasPendingUpload(postDraftData.value?.content))
const canSavePost = computed(
  () =>
    !postUploading.value &&
    Boolean(postDraftData.value?.title?.trim()) &&
    !isEditorContentEmpty(postDraftData.value?.content) &&
    (!postPollDraft.value || isPollDraftReady(postPollDraft.value)),
)
// Only the author adds a poll to their post, as in a reply, and a post holds one.
const canAddPostPoll = computed(
  () =>
    discussion.doc?.owner === useSessionUser().name &&
    !contentHasPoll(postDraftData.value?.content),
)

// The header button takes focus off the text, so the poll goes at the end of the post.
function addPostPoll() {
  postEditor.value?.editor?.chain().focus('end').insertPollBlock().run()
}

// Read content from the editor's own serializer rather than discussion.doc.content:
// the editor re-normalizes HTML on load and writes it back, so the stored value
// drifts from the server copy without any user edit. Comparing getHTML() to
// getHTML() keeps both sides on the same normalization.
function currentPostContent() {
  return postEditor.value?.editor?.getHTML() ?? discussion.doc?.content ?? ''
}

async function startEditingPost() {
  try {
    originalEdit.value = await moderationCall('gameplan.watched_word_edits.original', {
      doctype: 'GP Discussion',
      name: props.postId,
    })
  } catch (e) {
    toast.error(extractServerMessage(e) || 'Could not open this edit')
    return
  }
  editSnapshot.value = {
    title: originalEdit.value?.title ?? discussion.doc?.title ?? '',
    content: originalEdit.value?.content ?? currentPostContent(),
  }
  editingPost.value = true
  // The options dropdown restores focus to its trigger as it closes, which would
  // otherwise swallow the editor focus (and the Esc/⌘+Enter shortcuts). Focus the
  // editor on the next frame, after that restore has settled.
  nextTick(() => {
    requestAnimationFrame(() => postEditor.value?.editor?.commands.focus())
  })
}

function isPostDirty() {
  if (!editSnapshot.value) return false
  return (
    (postDraftData.value?.title ?? '') !== editSnapshot.value.title ||
    currentPostContent() !== editSnapshot.value.content
  )
}

async function closeEditor() {
  postDiscardError.value = null
  try {
    if (!(await postDraft.clear())) return
    editingPost.value = false
    editSnapshot.value = null
    discussion.reload()
  } catch (error) {
    postDiscardError.value = error
  }
}

function cancelEdit() {
  if (!editingPost.value) return
  if (isPostDirty()) {
    dialog.danger({
      title: 'Discard changes',
      worksOffline: true,
      message: 'You have unsaved changes. Are you sure you want to discard them?',
      confirmLabel: 'Discard changes',
      cancelLabel: 'Keep editing',
      onConfirm: closeEditor,
    })
  } else {
    closeEditor()
  }
}

function updatePost() {
  if (!editingPost.value || !canSavePost.value || savingWatchedEdit.value || refuseOffline()) return
  // Saving without the poll block deletes the poll and its votes, and a stray Backspace is
  // enough to remove the block, so ask first, as editing a reply does.
  const poll = postedPollInContent(discussion.doc?.content)
  if (poll && postedPollInContent(postDraftData.value?.content) !== poll) {
    dialog.danger({
      title: 'Remove poll',
      message: 'Saving this post deletes its poll and all its votes. This cannot be undone.',
      confirmLabel: 'Remove poll',
      onConfirm: savePost,
    })
    return
  }
  savePost()
}

async function savePost() {
  postDiscardError.value = null
  savingWatchedEdit.value = true
  try {
    const draftName = await postDraft.flush()
    const result = await moderationCall<{ doctype: string }>('gameplan.watched_word_edits.submit', {
      doctype: 'GP Discussion',
      name: props.postId,
      expected_modified: originalEdit.value?.modified,
      title: postDraftData.value?.title,
      content: postDraftData.value?.content,
      draft: draftName || '',
    })
    if (result.doctype === 'GP Submission') {
      await postDraft.forget()
      toast.success('Edit submitted for moderator approval. Find it in My submissions.')
    } else {
      await postDraft.commit()
    }
    editingPost.value = false
    editSnapshot.value = null
    tags.reload()
    await discussion.reload()
  } catch (e) {
    toast.error(extractServerMessage(e) || 'Could not save the post')
  } finally {
    savingWatchedEdit.value = false
  }
}

// Runs once per visit, when the doc resolves — so if the URL is not ours at that moment,
// the correction has to wait for it rather than be dropped for the rest of the visit.
function canonicalizeRoute() {
  runWhenOwned(applyCanonicalRoute)
}

function applyCanonicalRoute() {
  let doc = discussion.doc
  if (!doc) return

  // A discussion moved to another space keeps its postId, so an in-app link (which the router
  // fast path trusts without a server check) can land on a stale spaceId/communityId. Rewrite
  // to the document's real space here so route params — and the actions that read them, like
  // creating from the space context — target the current space, not the old one.
  const canonicalSpaceId = doc.project
  const canonicalCommunityId = canonicalSpaceId ? getSpace(canonicalSpaceId)?.team : undefined
  // Only rewrite the space when its community resolves locally too — otherwise we'd strand the
  // new spaceId under the old communityId. If the space isn't cached yet, leave the route as-is
  // (the slug is independent and always safe to correct).
  //
  // KNOWN LIMITATION: when the destination space is NOT in the local cache, the route keeps the
  // stale spaceId/communityId. The discussion body still renders (it reads doc.project directly),
  // but route-param-derived actions (e.g. "new discussion in this space", sidebar active-space)
  // target the OLD space until the new one happens to be cached. Self-corrects on a refresh, which
  // routes through the server canonicalization. Acceptable because moving a discussion is rare and
  // the alternative (stranding the new space under the wrong community) is worse. If this becomes a
  // real problem, fetch the destination space here instead of relying on it already being cached.
  // Spaces autoname to integers, so doc.project arrives as a number while route params are
  // always strings - compare them as strings or every load looks like a mismatch.
  const spaceMismatch =
    canonicalSpaceId &&
    canonicalCommunityId &&
    routeParam(route.params.spaceId) !== String(canonicalSpaceId)
  const slugMismatch = !route.params.slug || route.params.slug !== doc.slug
  if (!spaceMismatch && !slugMismatch) return

  nextTick(() => {
    router.replace({
      name: 'Discussion',
      params: {
        ...route.params,
        ...(spaceMismatch ? { communityId: canonicalCommunityId, spaceId: canonicalSpaceId } : {}),
        slug: doc.slug,
      },
      query: route.query,
    })
  })
}

const space = useSpace(() => discussion.doc?.project)
const community = useCommunity(() => discussion.doc?.team)
const communityTitle = computed(() => community.value?.title ?? '')
const currentSpaceId = computed(() => {
  if (discussion.doc?.project) return discussion.doc.project
  if (typeof route.params.spaceId === 'string') return route.params.spaceId
  return ''
})

const spaceOptions = useGroupedSpaceOptions({
  filterFn: (target) =>
    !target.archived_at &&
    target.name !== discussion.doc?.project &&
    canMoveContentToSpace(space.value, target, useSessionUser()),
})

// Edit and close/re-open change the post itself, so they follow the same business
// rule as editing: hidden from guests on posts they don't own. Mirrors backend
// can_edit_content (see utils/permissions.ts).
const canEditDiscussion = computed(() =>
  canEditContent(discussion.doc, space.value, useSessionUser()),
)
// Pin and move are narrower than edit: a guest may edit their own post but may not
// move it to another space or pin it.
const canMoveOrPinDiscussion = computed(() =>
  canMoveOrPinContent(discussion.doc, space.value, useSessionUser()),
)
const canHighlightComments = computed(() => canHighlightComment(discussion.doc, useSessionUser()))
const highlightedReply = computed(() => discussion.doc?.highlighted_reply ?? null)
const activityVersion = computed(
  () => `${discussion.doc?.modified}|${highlightedReply.value?.highlighted_at ?? ''}`,
)

function moderateDiscussion(spam = false) {
  const restore = !spam && Boolean(discussion.doc?.hidden_at || discussion.doc?.spam_removed_at)
  const label = restore ? 'Restore discussion' : spam ? 'Delete spam' : 'Hide discussion'
  const automatic = restore && Boolean(discussion.doc?.auto_hidden)
  dialog.prompt({
    title: label,
    message: restore
      ? automatic
        ? 'Member reports hid this discussion automatically. Restoring it dismisses those reports, and it will not hide automatically again.'
        : 'Make this discussion visible again?'
      : 'This discussion and its replies will be unavailable to ordinary readers. You can restore it from Removed content.',
    fields: restore
      ? automatic
        ? [{ name: 'reason', label: 'Note for the review', type: 'textarea' }]
        : []
      : [{ name: 'reason', label: 'Reason', type: 'textarea', required: true }],
    confirmLabel: label,
    onConfirm: async ({ values, close }) => {
      await moderationCall(
        `/api/v2/document/GP Discussion/${props.postId}/method/${
          restore ? 'restore' : spam ? 'delete_spam' : 'hide'
        }`,
        restore ? { reason: values.reason || '' } : { reason: values.reason },
      )
      reloadDiscussionLists()
      await discussion.reload()
      close()
      await router.push({
        name: 'CommunityModeration',
        params: { communityId: space.value?.team },
        query: { tab: 'removed' },
      })
    },
  })
}

const showReport = ref(false)

const actions = computed(() => [
  {
    label: 'Report',
    icon: 'lucide-flag',
    onClick: () => {
      showReport.value = true
    },
    condition: () => canReport(discussion.doc, space.value),
  },
  {
    label: 'Slow mode',
    icon: 'lucide-timer',
    onClick: () => (showSlowMode.value = true),
    condition: () => canModerateSpace(space.value, useSessionUser()),
  },
  {
    label: 'Moderation history',
    icon: 'lucide-history',
    onClick: () =>
      router.push({
        name: 'CommunityModeration',
        params: { communityId: space.value?.team },
        query: { tab: 'history', kind: 'discussion', target: String(discussion.doc?.name) },
      }),
    condition: () => canModerateSpace(space.value, useSessionUser()),
  },
  {
    label:
      discussion.doc?.hidden_at || discussion.doc?.spam_removed_at
        ? 'Restore discussion'
        : 'Hide discussion',
    icon: 'lucide-eye-off',
    onClick: () => moderateDiscussion(),
    condition: () => canModerateSpace(space.value, useSessionUser()),
  },
  {
    label: 'Delete spam',
    icon: 'lucide-trash',
    onClick: () => moderateDiscussion(true),
    condition: () =>
      canModerateSpace(space.value, useSessionUser()) && !discussion.doc?.spam_removed_at,
  },
  {
    label: 'Edit',
    icon: 'lucide-edit',
    onClick: startEditingPost,
    condition: () => canEditDiscussion.value,
    hideInHeader: true,
  },
  {
    label: 'Revisions',
    icon: 'lucide-rotate-ccw',
    onClick: () => (showRevisionsDialog.value = true),
    hideInHeader: true,
  },
  {
    label: 'References',
    icon: 'lucide-corner-down-right',
    onClick: () => (showBacklinksDialog.value = true),
  },
  {
    label: 'Copy link',
    icon: 'lucide-link',
    onClick: copyLink,
  },
  {
    label: 'Mark as unread',
    icon: 'lucide-mail',
    onClick: () => {
      discussion.markAsUnread
        .submit()
        .then(() => {
          if (discussion.doc?.project) {
            refreshUnreadCountForProjects([discussion.doc.project])
          }
        })
        .catch(() => {})
    },
  },
  {
    label: 'Bookmark',
    icon: 'lucide-bookmark',
    onClick: () => {
      discussion.addBookmark
        .submit()
        .catch((error) => captureError(error, { action: 'add-bookmark', discussion: props.postId }))
    },
    condition: () => !discussion.doc?.is_bookmarked,
  },
  {
    label: 'Pin discussion...',
    icon: 'lucide-arrow-up-left',
    condition: () => canMoveOrPinDiscussion.value && !discussion.doc?.pinned_at,
    onClick: () => {
      pinDialog.show = true
    },
  },
  {
    label: 'Unpin discussion...',
    icon: 'lucide-arrow-down-left',
    condition: () => canMoveOrPinDiscussion.value && !!discussion.doc?.pinned_at,
    onClick: () => {
      const pinScope = discussion.doc?.pin_scope
      const scopeText =
        pinScope === 'Category'
          ? `This discussion is pinned across the ${communityTitle.value} community.`
          : `This discussion is pinned in ${space.value?.title} only.`

function unhighlightComment(comment: string) {
  discussion.unhighlightComment.submit({ comment })
}

function onNewActivity(action: string) {
  if (action === 'Comment Highlighted' || action === 'Comment Unhighlighted') discussion.reload()
}

function toggleBookmark() {
  const bookmarked = Boolean(discussion.doc?.is_bookmarked)
  const request = bookmarked ? discussion.removeBookmark : discussion.addBookmark
  request.submit().catch((error) =>
    captureError(error, {
      action: bookmarked ? 'remove-bookmark' : 'add-bookmark',
      discussion: props.postId,
    }),
  )
}

function markAsUnread() {
  discussion.markAsUnread
    .submit()
    .then(() => {
      if (discussion.doc?.project) refreshUnreadCountForProjects([discussion.doc.project])
    })
    .catch(() => {})
}

function confirmUnpin() {
  const where =
    discussion.doc?.pin_scope === 'Category'
      ? `all ${communityTitle.value} discussions`
      : `${space.value?.title ?? 'this space'}`
  dialog.confirm({
    title: 'Unpin this discussion?',
    message: `It will no longer show at the top of ${where}.`,
    confirmLabel: 'Unpin',
    onConfirm: () => discussion.unpinDiscussion.submit(),
  })
}

function confirmClose() {
  dialog.confirm({
    title: 'Close this discussion?',
    message: 'No one can comment on it until it is re-opened.',
    confirmLabel: 'Close',
    onConfirm: () => discussion.closeDiscussion.submit(),
  })
}

function confirmReopen() {
  dialog.confirm({
    title: 'Re-open this discussion?',
    message: 'Everyone can comment on it again.',
    confirmLabel: 'Re-open',
    onConfirm: reopenDiscussion,
  })
}

function reopenDiscussion() {
  return discussion.reopenDiscussion.submit()
}

function confirmDeleteDiscussion() {
  confirmDelete({
    title: 'Delete this discussion?',
    message: "The post and all its comments will be deleted. This can't be undone.",
    onDelete: async () => {
      await discussion.delete.submit()
      router.replace({
        name: 'Space',
        params: { communityId: route.params.communityId, spaceId: route.params.spaceId },
      })
    },
  })
}

interface DiscussionAction {
  label: string
  icon: string
  onClick: () => void
  condition?: () => boolean
  theme?: 'red'
}

// Grouped as everyday, management, then destructive. Items that open a dialog end in "…".
// Toggles (bookmark, pin, close) keep one slot and switch their label, so an item never
// jumps to another place in the menu after it is used.
const actionGroups = computed<DiscussionAction[][]>(() => [
  [
    {
      label: 'Edit',
      icon: 'lucide-edit',
      onClick: startEditingPost,
      condition: () => canEditDiscussion.value && !editingPost.value,
    },
    { label: 'Copy link', icon: 'lucide-link', onClick: copyLink },
    { label: 'Mark as unread', icon: 'lucide-mail', onClick: markAsUnread },
    {
      label: discussion.doc?.is_bookmarked ? 'Remove bookmark' : 'Bookmark',
      icon: discussion.doc?.is_bookmarked ? 'lucide-bookmark-minus' : 'lucide-bookmark',
      onClick: toggleBookmark,
    },
  },
  {
    label: 'Remove Bookmark',
    icon: 'lucide-bookmark',
    onClick: () => {
      discussion.removeBookmark
        .submit()
        .catch((error) =>
          captureError(error, { action: 'remove-bookmark', discussion: props.postId }),
        )
    },
    condition: () => Boolean(discussion.doc?.is_bookmarked),
  },
  {
    label: 'Move to...',
    icon: 'lucide-log-out',
    condition: () => canMoveOrPinDiscussion.value,
    onClick: () => {
      discussionMoveDialog.show = true
    },
  },
  {
    label: 'Delete',
    icon: 'lucide-trash',
    condition: () => canDeleteContent(discussion.doc, space.value, useSessionUser()),
    onClick: () => {
      dialog.danger({
        title: 'Delete',
        message: 'Are you sure you want to delete this post? This is irreversible!',
        onConfirm: async () => {
          await discussion.delete.submit()
          router.replace({
            name: 'Space',
            params: {
              communityId: route.params.communityId,
              spaceId: route.params.spaceId,
            },
          })
        },
  ],
  [
    {
      label: 'Report…',
      icon: 'lucide-flag',
      onClick: () => (showReport.value = true),
      condition: () => canReport(discussion.doc, space.value),
    },
    {
      label: 'Revisions…',
      icon: 'lucide-rotate-ccw',
      onClick: () => (showRevisionsDialog.value = true),
    },
    {
      label: 'Move to…',
      icon: 'lucide-folder-input',
      onClick: () => (discussionMoveDialog.show = true),
      condition: () => canMoveOrPinDiscussion.value,
    },
  ],
  // Moderation, for the Space's moderators.
  [
    {
      label: 'Slow mode…',
      icon: 'lucide-timer',
      onClick: () => (showSlowMode.value = true),
      condition: () => canModerateSpace(space.value, useSessionUser()),
    },
    {
      label: 'Moderation history',
      icon: 'lucide-history',
      onClick: () =>
        router.push({
          name: 'CommunityModeration',
          params: { communityId: space.value?.team },
          query: { tab: 'history', kind: 'discussion', target: String(discussion.doc?.name) },
        }),
      condition: () => canModerateSpace(space.value, useSessionUser()),
    },
    {
      label:
        discussion.doc?.hidden_at || discussion.doc?.spam_removed_at
          ? 'Restore discussion…'
          : 'Hide discussion…',
      icon: 'lucide-eye-off',
      onClick: () => moderateDiscussion(),
      condition: () => canModerateSpace(space.value, useSessionUser()),
    },
    {
      label: 'Delete spam…',
      icon: 'lucide-trash',
      theme: 'red',
      onClick: () => moderateDiscussion(true),
      condition: () =>
        canModerateSpace(space.value, useSessionUser()) && !discussion.doc?.spam_removed_at,
    },
  ],
  [
    discussion.doc?.closed_at
      ? {
          label: 'Re-open discussion…',
          icon: 'lucide-unlock',
          onClick: confirmReopen,
          condition: () => canEditDiscussion.value,
        }
      : {
          label: 'Close discussion…',
          icon: 'lucide-lock',
          onClick: confirmClose,
          condition: () => canEditDiscussion.value,
        },
    {
      label: 'Delete…',
      icon: 'lucide-trash',
      theme: 'red',
      onClick: confirmDeleteDiscussion,
      condition: () => canDeleteContent(discussion.doc, space.value, useSessionUser()),
    },
  ],
])

const actionMenu = computed(() =>
  actionGroups.value.map((options, index) => ({ group: String(index), hideLabel: true, options })),
)

useCommandPaletteCommands(
  computed(() => {
    if (props.readOnlyMode || !discussion.doc) return []

    return actionGroups.value.flat().map((action) => {
      const title = cleanCommandTitle(action.label)
      return {
        title,
        name: `discussion-${title.toLowerCase().replace(/\s+/g, '-')}`,
        group: 'Discussion',
        icon: action.icon,
        aliases: discussionCommandAliases(title),
        onClick: action.onClick,
        condition: action.condition,
        defaultScore: title === 'Copy link' ? 3 : 2,
      }
    })
  }),
)

function cleanCommandTitle(title: string) {
  return title.replace(/…$/, '')
}

function discussionCommandAliases(title: string) {
  const aliases: Record<string, string[]> = {
    Edit: ['edit post', 'edit discussion'],
    Revisions: ['history', 'version history', 'edits'],
    'Copy link': ['copy url', 'share link'],
    'Mark as unread': ['unread', 'remind me'],
    Bookmark: ['save', 'save for later'],
    'Remove bookmark': ['unsave', 'remove saved'],
    'Pin discussion': ['pin', 'keep on top'],
    'Unpin discussion': ['unpin', 'remove pin'],
    'Close discussion': ['lock discussion', 'disable comments'],
    'Re-open discussion': ['reopen', 'unlock discussion'],
    'Move to': ['move discussion', 'change space'],
    Delete: ['delete discussion', 'remove discussion'],
  }

  return aliases[title] || []
}

// Page Meta
usePageMeta(() => {
  if (!discussion.doc) return
  let space = useSpace(() => discussion.doc?.project)
  if (!space) return
  return {
    title: [discussion.doc.title, space.value?.title].filter(Boolean).join(' - '),
  }
})
</script>
