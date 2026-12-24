<template>
  <div class="flex flex-col">
    <div
      v-if="comments.data == null"
      class="flex animate-pulse items-start space-x-3 px-2 py-4 text-base"
    >
      <div class="h-8 w-8 rounded-full bg-surface-gray-3"></div>
      <div>
        <div class="flex h-8 flex-col justify-center">
          <div class="h-2 w-40 bg-surface-gray-3"></div>
        </div>
        <div class="flex flex-col gap-2">
          <div v-for="i in 4">
            <div
              class="h-2 bg-surface-gray-3"
              :style="{ width: `${Math.max(Math.random() * 800, 600)}px` }"
            ></div>
          </div>
        </div>
      </div>
    </div>
    <div class="comments-timeline" :style="{ paddingBottom: `${addCommentHeight + 80}px` }">
      <template v-for="(item, i) in timelineItems" :key="item.doctype + item.name">
        <div
          v-if="newMessagesFrom && newMessagesFrom == item.name"
          class="relative mb-4 mt-15"
          role="separator"
        >
          <div class="border-b border-outline-gray-3"></div>
          <span
            class="absolute -top-2 left-1/2 -translate-x-1/2 bg-surface-base px-2 text-sm-medium text-ink-gray-7"
          >
            New comments
          </span>
        </div>
        <!-- On mobile the sticky post header has no top padding, so the gap lives here. -->
        <Comment
          v-if="item.doctype == 'GP Comment'"
          class="pt-14 sm:pt-0"
          :ref="($comment) => setItemRef($comment, item)"
          :comment="item"
          :space="space"
          :highlight="
            highlightedItem?.doctype == item.doctype && highlightedItem?.name == item.name
          "
          :readOnlyMode="readOnlyMode"
          :comments="comments"
          :bookmarks="bookmarks"
          :can-highlight="canHighlightComments"
          :highlighted-reply="highlightedReply"
          @highlight="emit('highlight-comment', String(item.name))"
          @unhighlight="emit('unhighlight-comment', String(item.name))"
        />
        <Activity
          :class="[
            {
              'pt-3': timelineItems[i - 1]?.doctype == 'GP Activity',
              'pt-15': timelineItems[i - 1]?.doctype != 'GP Activity',
            },
          ]"
          v-else-if="item.doctype == 'GP Activity'"
          :activity="item"
          @open-comment="scrollToCommentById"
        />
        <Poll
          v-else-if="item.doctype == 'GP Poll'"
          class="pt-14 sm:pt-0"
          :ref="($poll) => setItemRef($poll, item)"
          :highlight="
            highlightedItem?.doctype == item.doctype && highlightedItem?.name == item.name
          "
          :poll="item"
          :space="space"
          :readOnlyMode="readOnlyMode"
        />
      </template>
    </div>

    <PublicPager
      v-if="isAnonymousVisitor() && comments.data != null"
      class="mb-6"
      :previous="replyPageStart > 0"
      :next="Boolean(comments.hasNextPage || polls.hasNextPage)"
    />
    <div v-if="readOnlyMode && isAnonymousVisitor()" class="mb-20">
      <Alert title="Log in to participate" :icon="false">
        <template #actions><PublicLoginButtons /></template>
      </Alert>
    </div>

    <!-- In an installed PWA the collapsed button clears the home indicator: the 1rem
         the bottom nav uses on other pages, or the safe-area inset where that is larger. -->
    <div
      v-if="!readOnlyMode && !hideNewComment"
      class="pointer-events-none fixed bottom-0 left-0 right-0 z-[2] w-full print:hidden sm:left-[274px] sm:right-1 sm:w-auto"
      :class="[
        isComposerFullscreen ? 'top-[var(--mobile-header-height)] z-20' : 'mt-2',
        isComposerCollapsed
          ? 'standalone:bottom-[max(1rem,env(safe-area-inset-bottom))] standalone:sm:bottom-0'
          : '',
      ]"
      ref="addComment"
    >
      <div class="pointer-events-auto" :class="{ 'h-full': isComposerFullscreen }">
        <div
          ref="composerSurface"
          data-comment-composer-surface
          class="discussion-container"
          :class="[
            isComposerFullscreen ? 'h-full py-0' : 'py-3',
            isComposerCollapsed ? '' : 'bg-surface-base sm:bg-transparent',
          ]"
        >
          <div
            v-if="closed"
            class="flex items-center gap-2 rounded-6 bg-surface-gray-2 py-1 ps-3 pe-1 text-base text-ink-gray-6 sm:-mx-3"
            :class="{ 'py-2': !canReopen }"
          >
            <span class="lucide-lock size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
            <span class="min-w-0 flex-1 truncate">This discussion is closed</span>
            <Button
              v-if="canReopen"
              class="shrink-0"
              variant="ghost"
              label="Re-open"
              :loading="reopening"
              @click="emit('reopen')"
            />
          </div>
          <div v-else-if="!showCommentBox" class="sm:-mx-3">
            <button
              type="button"
              class="flex w-full items-center rounded-6 bg-surface-elevation-2 px-2 py-2 text-start text-base text-ink-gray-5 shadow-md hover:bg-surface-elevation-3"
              @click="openCommentBox"
            >
              <UserAvatar class="me-3" :user="$user().name" size="sm" />
              {{ inPublicSpace ? 'Add a public comment' : 'Add a comment' }}
            </button>
          </div>
          <div
            v-else-if="composerMinimized"
            class="flex cursor-pointer items-center rounded-6 bg-surface-elevation-2 py-1 ps-2 pe-1 text-start text-base text-ink-gray-5 shadow-md hover:bg-surface-elevation-3 focus:bg-surface-elevation-3 focus:outline-none sm:-mx-3"
            role="button"
            tabindex="0"
            @click="restoreComposer"
            @keydown.enter.prevent="restoreComposer"
            @keydown.space.prevent="restoreComposer"
          >
            <UserAvatar class="me-3" :user="$user().name" size="sm" />
            <span class="min-w-0 flex-1 truncate text-ink-gray-6">
              {{ minimizedLabel }}
            </span>
            <Tooltip text="Expand">
              <Button
                class="shrink-0"
                variant="ghost"
                icon="lucide-maximize-2"
                label="Expand comment box"
                @click.stop="expandComposer"
              />
            </Tooltip>
          </div>
          <div
            v-else
            class="group/comment-composer relative -mx-3 bg-surface-base p-4 sm:bg-surface-elevation-2 sm:p-3 sm:shadow-md"
            :class="
              isComposerFullscreen
                ? 'flex h-full flex-col'
                : 'border-t border-outline-gray-2 sm:rounded-6 sm:border-t-0'
            "
            :aria-busy="isDraftLoading"
            :inert="isDraftLoading"
            @keydown.ctrl.enter.capture.stop="submitComment"
            @keydown.meta.enter.capture.stop="submitComment"
          >
            <div v-if="isDraftLoading" role="status" class="mb-2 text-sm text-ink-gray-5">
              Loading draft…
            </div>
            <button
              type="button"
              class="absolute left-1/2 top-0 z-10 hidden h-6 w-24 -translate-x-1/2 cursor-ns-resize touch-none items-center justify-center rounded-full opacity-60 transition-opacity hover:opacity-100 focus:opacity-100 group-hover/comment-composer:opacity-100 sm:flex"
              aria-label="Resize comment box"
              @pointerdown.stop="startComposerResize"
            >
              <span class="h-1 w-10 rounded-full bg-surface-gray-4" />
            </button>
            <div class="mb-3 flex items-center gap-2">
              <UserAvatar class="sm:hidden" :user="$user().name" size="lg" />
              <UserAvatar class="hidden sm:inline-block" :user="$user().name" size="md" />
              <span
                class="min-w-0 flex-1 truncate text-md-medium text-ink-gray-8 sm:text-base-medium"
              >
                {{ $user().full_name }}
              </span>
              <Tooltip :text="isComposerFullscreen ? 'Minimize' : 'Expand'">
                <Button
                  class="sm:hidden"
                  variant="ghost"
                  :icon="isComposerFullscreen ? 'lucide-minimize-2' : 'lucide-maximize-2'"
                  :label="isComposerFullscreen ? 'Minimize comment box' : 'Expand comment box'"
                  @click="toggleMobileComposerFullscreen"
                />
              </Tooltip>
              <Tooltip text="Minimize">
                <Button
                  class="hidden sm:inline-flex"
                  variant="ghost"
                  icon="lucide-minimize-2"
                  label="Minimize comment box"
                  @click="minimizeComposer"
                />
              </Tooltip>
            </div>
            <CommentEditor
              ref="newCommentEditor"
              :key="commentEditorKey"
              :value="draftData?.content"
              @change="onNewCommentChange"
              :submitButtonProps="{
                variant: 'solid',
                onClick: submitComment,
                loading: isPosting,
                disabled: !canSubmit,
              }"
              :discardButtonProps="{
                onClick: discardComment,
                disabled: isPosting,
              }"
              :error="postErrorText"
              :editable="!isDraftLoading"
              :max-height="activeComposerEditorMaxHeightStyle"
              :min-height="activeComposerEditorMinHeightStyle"
              v-model:toolbar-expanded="composerToolbarExpanded"
              can-attach-poll
              :placeholder="inPublicSpace ? 'Add a public comment...' : 'Add a comment...'"
            />
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import {
  ref,
  computed,
  nextTick,
  onMounted,
  onUnmounted,
  provide,
  watch,
  watchEffect,
  useTemplateRef,
} from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useDebounceFn, useEventListener } from '@vueuse/core'
import { useList, Button, Tooltip, dialog } from 'frappe-ui'
import CommentEditor from '@/components/editor/CommentEditor.vue'
import Comment from './Comment.vue'
import Activity from './Activity.vue'
import Poll from './Poll.vue'
import UserAvatar from './UserAvatar.vue'
import { Alert, shellScrollContainer } from 'frappe-ui'
import { onDocEvent, subscribeToDoc } from '@/socket'
import { GPActivity, GPBookmark, GPComment, GPPoll } from '@/types/doctypes'
import type { Editor } from '@tiptap/vue-3'
import { tags } from '@/data/tags'
import { useRichQuotes } from '@/components/RichQuoteExtension/useRichQuotes'
import { useDraftSync } from '@/data/useDraftSync'
import { refuseOffline } from '@/data/offline/requests'
import {
  ACTIVITY_FIELDS,
  COMMENT_FIELDS,
  POLL_FIELDS,
  activitiesCacheKey,
  commentsCacheKey,
  pollsCacheKey,
} from '@/data/discussionTimeline'
import { useSessionUser } from '@/data/users'
import type { Space } from '@/data/spaces'
import { useIsMobile } from '@/utils/useIsMobile'
import { errorText, hasPendingUpload } from '@/utils'
import {
  isPollDraftReady,
  pollDraftInContent,
  threadPollsKey,
} from '@/components/PollBlock/poll-draft'
import {
  isAnonymousVisitor,
  publicListUrl,
  publicPageStart,
  PUBLIC_PAGE_SIZE,
} from '@/utils/publicAccess'
import PublicLoginButtons from '@/components/Public/PublicLoginButtons.vue'
import PublicPager from '@/components/Public/PublicPager.vue'
import { notableAudience, VISIBILITY_PUBLIC } from '@/utils/visibility'

interface Props {
  doctype: string
  name: string
  // The space this thread lives in, used to derive community-admin moderation
  // rights for deleting others' comments/polls.
  space?: Space | null
  newCommentsFrom?: string
  // Whether `newCommentsFrom` and the URL hold the reader's current unread reply or poll.
  unreadReady?: boolean
  readOnlyMode?: boolean
  // A closed discussion takes no new comments; the composer becomes a notice bar.
  closed?: boolean
  // Whether the viewer may re-open it from that bar.
  canReopen?: boolean
  reopening?: boolean
  // transient: hide the fixed comment bar while the post itself is being edited
  hideNewComment?: boolean
  // Any value that changes whenever this client's own action adds an activity (e.g. the
  // doc's `modified` plus fields that change without bumping it). Lets the timeline
  // refresh for the acting user without waiting on the `new_activity` socket echo — see
  // the watch below.
  activityVersion?: string | number
  canHighlightComments?: boolean
  highlightedReply?: string | null
}

interface ComposerUiState {
  open?: boolean
  minimized?: boolean
  toolbarExpanded?: boolean
  editorMaxHeight?: number
  editorMinHeight?: number | null
}

const DEFAULT_COMPOSER_EDITOR_HEIGHT = 560
// Floor for the open composer: it never renders (or restores) shorter than this.
const MIN_COMPOSER_EDITOR_HEIGHT = 100
// Drag the resize handle so the editor shrinks past this height and the composer collapses
// instead of shrinking further. Deliberately 0: the composer only gives way to the
// collapsed bar once it has shrunk all the way down, which tested as the more natural
// hand-off than collapsing early. (Intentional — not the unreachable-threshold bug it looks like.)
const MINIMIZE_COMPOSER_THRESHOLD = 0
const MAX_COMPOSER_EDITOR_VIEWPORT_RATIO = 0.72

const props = withDefaults(defineProps<Props>(), {
  readOnlyMode: false,
  closed: false,
  canReopen: false,
  reopening: false,
  hideNewComment: false,
})

const inPublicSpace = computed(() => notableAudience(props.space?.visibility) === VISIBILITY_PUBLIC)

const emit = defineEmits<{
  'composer-resize': []
  reopen: []
  'highlight-comment': [comment: string]
  'unhighlight-comment': [comment: string]
  'new-activity': [action: string]
}>()

const router = useRouter()
const route = useRoute()
const replyPageStart = publicPageStart(route.query.page)
let unsubscribeFromDoc: (() => void) | null = null
let stopActivityUpdates: (() => void) | null = null
const sessionUser = useSessionUser()
const isMobileViewport = useIsMobile()

const showCommentBox = ref(false)
const discardError = ref<unknown>(null)
const composerMinimized = ref(false)
const mobileComposerFullscreen = ref(false)
const composerToolbarExpanded = ref(false)
const composerEditorMaxHeight = ref(DEFAULT_COMPOSER_EDITOR_HEIGHT)
const composerEditorMinHeight = ref<number | null>(null)
const composerStateLoaded = ref(false)

// The new-comment composer is an auto-saved draft, keyed to this discussion so it
// survives reloads and restores across tabs. One draft per (user, discussion).
const draft = useDraftSync({
  identity: () => ({
    type: 'Comment',
    mode: 'New',
    referenceDoctype: props.doctype,
    referenceName: props.name,
  }),
  enabled: () => !props.readOnlyMode && !isAnonymousVisitor(),
  initialPayload: () => ({ content: '' }),
})
const draftData = draft.data
const isPosting = draft.committing
const isDraftLoading = draft.isLoading
const newMessagesFrom = ref<string>()
const highlightedItem = ref<{ doctype: string; name: string } | null>(null)
const addCommentHeight = ref(0)
const newCommentEditor = useTemplateRef('newCommentEditor')
const addComment = useTemplateRef('addComment')
const composerSurface = useTemplateRef('composerSurface')
let mutationObserver: MutationObserver | undefined
let resizeObserver: ResizeObserver | undefined
const commentEditorKey = ref(0)

const richQuotes = useRichQuotes()

const composerStorageKey = computed(() => {
  return ['gameplan', 'comment-composer', sessionUser.name, props.doctype, props.name].join(':')
})

const comments = useList<GPComment>({
  doctype: 'GP Comment',
  url: publicListUrl('GP Comment'),
  cacheKey: isAnonymousVisitor() ? undefined : commentsCacheKey(props.doctype, props.name),
  fields: COMMENT_FIELDS,
  transform(data) {
    return data.map((d) => ({ ...d, doctype: 'GP Comment' }))
  },
  filters: {
    reference_doctype: props.doctype,
    reference_name: props.name,
  },
  orderBy: 'creation asc, name asc',
  start: replyPageStart,
  limit: isAnonymousVisitor() ? PUBLIC_PAGE_SIZE : 99999,
  onSuccess() {
    commentsLoaded = true
    positionReader()
  },
})

const bookmarks = useList<GPBookmark>({
  immediate: !isAnonymousVisitor(),
  doctype: 'GP Bookmark',
  fields: ['name', 'comment'],
  filters: { discussion: props.name },
  limit: 99999,
})

let commentsLoaded = false
let positionedFor: string | null = null

/**
 * Scrolls to where the reader should start. The comments, the polls and the unread reply
 * arrive in any order, so each of them calls this and the last one scrolls.
 */
function positionReader() {
  // Reconnect and socket refreshes must preserve the reader's scroll position.
  if (!props.unreadReady || !commentsLoaded || positionedFor === String(props.name)) return
  if (route.query.comment) {
    if (route.query.comment === 'first_post') {
      router.replace({ query: route.query.page ? { page: route.query.page } : {} })
      positionedFor = String(props.name)
      return
    }
    const comment = comments.data?.find((c) => String(c.name) === route.query.comment)
    if (!comment) return
    scrollToItem(comment)
  } else if (route.query.poll) {
    const poll = [...(polls.data ?? []), ...(embeddedPolls?.data ?? [])].find(
      (p) => String(p.name) === route.query.poll,
    )
    const item = poll?.comment
      ? comments.data?.find((c) => String(c.name) === String(poll.comment))
      : poll
    if (!item) return
    scrollToItem(item)
  } else {
    // Signed-in readers land on the newest reply. Logged-out readers have no read
    // history, so they start at the top of the post like any public page.
    if (route.query.fromSearch || isAnonymousVisitor() || !comments.data?.length) return
    scrollToEnd()
  }
  positionedFor = String(props.name)
}

watch(
  () => props.unreadReady,
  (ready) => {
    if (!ready) return
    newMessagesFrom.value = props.newCommentsFrom
    positionReader()
  },
  { immediate: true },
)

const activities = useList<GPActivity>({
  doctype: 'GP Activity',
  immediate: !isAnonymousVisitor(),
  cacheKey: isAnonymousVisitor() ? undefined : activitiesCacheKey(props.doctype, props.name),
  fields: ACTIVITY_FIELDS,
  filters: {
    reference_doctype: props.doctype,
    reference_name: props.name,
  },
  orderBy: 'creation asc',
  limit: 99999,
  transform(activities) {
    return activities.map((activity) => ({
      ...activity,
      doctype: 'GP Activity',
      data: activity.data ? JSON.parse(activity.data as string) : null,
    }))
  },
})

// The timeline normally updates live via the `new_activity` socket event (see
// onMounted). Independent of that server round trip, the user who just
// renamed/closed/moved the discussion should see their own action recorded at once.
// `activityVersion` changes on every such action, so reload the timeline when it
// changes (skipping the initial undefined -> value transition on first load, when the
// list has already fetched on mount).
// This and the `new_activity` socket event can fire for the same action; one debounced
// reload keeps the second from aborting the first and leaving the cached timeline up.
const reloadActivities = useDebounceFn(() => activities.reload(), 100)
watch(
  () => props.activityVersion,
  (next, prev) => {
    if (prev !== undefined && next !== prev && !isAnonymousVisitor()) reloadActivities()
  },
)

const polls = useList<GPPoll>({
  doctype: 'GP Poll',
  url: publicListUrl('GP Poll'),
  cacheKey: isAnonymousVisitor() ? undefined : pollsCacheKey(props.name),
  fields: POLL_FIELDS,
  // The opening post's poll renders inside the post (DiscussionView), not in the thread.
  filters: () => ({
    discussion: props.name,
    opening_post: 0,
    comment: isAnonymousVisitor() ? ['is', 'not set'] : undefined,
  }),
  orderBy: 'creation asc, name asc',
  start: replyPageStart,
  limit: isAnonymousVisitor() ? PUBLIC_PAGE_SIZE : 99999,
  transform(data) {
    return data.map((d) => ({ ...d, doctype: 'GP Poll' }))
  },
  onSuccess: positionReader,
})

const embeddedPolls = isAnonymousVisitor()
  ? useList<GPPoll>({
      doctype: 'GP Poll',
      url: publicListUrl('GP Poll'),
      fields: POLL_FIELDS,
      filters: () => ({
        discussion: props.name,
        comment: ['in', (comments.data ?? []).filter((c) => !c.deleted_at).map((c) => c.name)],
      }),
      limit: PUBLIC_PAGE_SIZE,
      onSuccess: positionReader,
    })
  : undefined

provide(threadPollsKey, {
  polls,
  embeddedPolls,
  space: () => props.space,
  readOnlyMode: () => props.readOnlyMode,
})

watchEffect(() => {
  if (richQuotes) {
    richQuotes.commentsData.value = comments.data ?? null
  }
})

// Computed
const timelineItems = computed(() => {
  let items: Array<GPComment | GPActivity | GPPoll> = []
  if (comments.data?.length) {
    items = items.concat(comments.data)
  }
  if (activities.data?.length) {
    items = items.concat(activities.data)
  }
  if (polls.data?.length) {
    items = items.concat(polls.data.filter((poll) => !poll.comment))
  }
  return items.sort((a, b) => new Date(a.creation).valueOf() - new Date(b.creation).valueOf())
})

const commentEmpty = computed(() => {
  return !draftData.value?.content || draftData.value.content === '<p></p>'
})

const pollDraft = computed(() => pollDraftInContent(draftData.value?.content))

// The server text is often "Internal Server Error", which tells the reader nothing.
const postErrorText = computed(() => {
  if (discardError.value) {
    return errorText(discardError.value, "Couldn't discard your draft. Try again.")
  }
  return comments.insert.error
    ? errorText(
        comments.insert.error,
        "Couldn't post your comment. Your text is kept, so try again.",
      )
    : null
})

const canSubmit = computed(
  () =>
    !commentEmpty.value &&
    !hasPendingUpload(draftData.value?.content) &&
    (!pollDraft.value || isPollDraftReady(pollDraft.value)),
)

const editorObject = computed<Editor | null>(() => {
  return newCommentEditor.value?.editor || null
})

const minimizedLabel = computed(() => {
  return draftContentPreview.value || pollDraft.value?.title || 'Add a comment'
})

const draftContentPreview = computed(() => {
  const text = firstTextBlock(draftData.value?.content ?? '')
  return text ? `${text}...` : ''
})

const composerEditorMaxHeightStyle = computed(() => `${composerEditorMaxHeight.value}px`)
// Before an explicit resize (min unset) the composer still keeps a floor so it
// never opens shorter than the resize minimum — that's what makes drag-resizing
// start from a stable height instead of snapping up from a content-sized box.
const composerEditorMinHeightStyle = computed(
  () => `${composerEditorMinHeight.value ?? MIN_COMPOSER_EDITOR_HEIGHT}px`,
)
// 9.75rem is everything in the full page composer that is not the editor: 9rem of
// card padding, author row and actions, plus the 0.75rem the expanded composer keeps
// under its actions row (`py-3`), so Discard and Submit do not move between the two.
const mobileComposerEditorHeightStyle = 'calc(100dvh - var(--mobile-header-height) - 9.75rem)'
const mobileComposerEditorShortHeightStyle = '12rem'
const isComposerCollapsed = computed(() => !showCommentBox.value || composerMinimized.value)
const isComposerFullscreen = computed(
  () =>
    isMobileViewport.value &&
    showCommentBox.value &&
    !composerMinimized.value &&
    mobileComposerFullscreen.value,
)
const activeComposerEditorMaxHeightStyle = computed(() =>
  isMobileViewport.value
    ? mobileComposerFullscreen.value
      ? mobileComposerEditorHeightStyle
      : mobileComposerEditorShortHeightStyle
    : composerEditorMaxHeightStyle.value,
)
const activeComposerEditorMinHeightStyle = computed(() =>
  isMobileViewport.value
    ? mobileComposerFullscreen.value
      ? mobileComposerEditorHeightStyle
      : undefined
    : composerEditorMinHeightStyle.value,
)

defineExpose({
  editorObject,
  get composerHeight() {
    return addCommentHeight.value
  },
  get composerElement() {
    return composerSurface.value
  },
  openCommentBox,
  scrollToCommentById,
  getCommentContentElement,
  highlightComment,
})

function openCommentBox() {
  showCommentBox.value = true
  composerMinimized.value = false
  mobileComposerFullscreen.value = false
}

function minimizeComposer() {
  if (isMobileViewport.value && mobileComposerFullscreen.value) {
    mobileComposerFullscreen.value = false
    return
  }
  composerMinimized.value = true
  mobileComposerFullscreen.value = false
}

function restoreComposer() {
  // Ignore the synthetic click that fires when a resize-drag is released on the
  // collapsed bar — that same gesture just minimized it.
  if (Date.now() - dragMinimizedAt < 300) return
  composerMinimized.value = false
  mobileComposerFullscreen.value = false
  nextTick(() => {
    editorObject.value?.commands.focus()
  })
}

function expandMobileComposer() {
  showCommentBox.value = true
  composerMinimized.value = false
  mobileComposerFullscreen.value = true
  nextTick(() => {
    editorObject.value?.commands.focus()
  })
}

function expandComposer() {
  if (isMobileViewport.value) {
    expandMobileComposer()
  } else {
    restoreComposer()
  }
}

function toggleMobileComposerFullscreen() {
  if (mobileComposerFullscreen.value) {
    minimizeComposer()
  } else {
    expandMobileComposer()
  }
}

function getCommentContentElement(id) {
  const comment = timelineItems.value?.find((c) => c.name === id)
  if (comment?.$el) {
    return comment.$el
  }
}

function highlightComment(id: string) {
  const comment = timelineItems.value?.find((c) => c.doctype == 'GP Comment' && c.name === id)
  if (comment) {
    highlightedItem.value = {
      doctype: comment.doctype,
      name: comment.name,
    }
    setTimeout(() => {
      highlightedItem.value = null
    }, 10000)
  }
}

function resetCommentState() {
  discardError.value = null
  showCommentBox.value = false
  composerMinimized.value = false
  mobileComposerFullscreen.value = false
  composerToolbarExpanded.value = false
  commentEditorKey.value++
  highlightedItem.value = null
}

async function submitComment() {
  if (!canSubmit.value || isPosting.value || refuseOffline()) return
  discardError.value = null

  const content = draftData.value?.content
  const comment = await draft
    .commit((draftField) =>
      comments.insert.submit({
        reference_doctype: props.doctype,
        reference_name: props.name,
        content,
        ...draftField,
      }),
    )
    .catch(() => null)
  if (!comment?.name) return
  if (pollDraft.value) polls.reload()

  resetCommentState()
  tags.reload()
}

async function scrollToEnd() {
  stopHolding()
  await wait(50)
  _scrollToEnd()
  await wait(100)
  const scrollContainer = shellScrollContainer.value
  if (!scrollContainer) return
  if (scrollContainer.scrollTop < scrollContainer.scrollHeight) {
    _scrollToEnd()
  }
}

function _scrollToEnd() {
  const scrollContainer = shellScrollContainer.value
  if (!scrollContainer) return
  scrollContainer.scrollTop = scrollContainer.scrollHeight
}

function scrollToCommentById(id: string) {
  const item = timelineItems.value.find(
    (item) => item.doctype === 'GP Comment' && String(item.name) === id,
  )
  if (item) {
    scrollToItem(item)
  }
}

async function scrollToItem(item: any) {
  if (!item) return
  await nextTick()
  if (item.$el) {
    scrollToElement(item.$el)
    highlightedItem.value = {
      doctype: item.doctype,
      name: item.name,
    }
  }
  setTimeout(() => {
    stopHolding()
    highlightedItem.value = null
    router.replace({ query: route.query.page ? { page: route.query.page } : {} })
  }, 10000)
}

let holdObserver: ResizeObserver | undefined

/** Scrolls to `$el` and keeps it there while images above it load, until the reader acts. */
async function scrollToElement($el: HTMLElement) {
  await wait(50)
  stopHolding()
  _scrollToElement($el)
  if (!$el.offsetParent) return
  // Its top is measured from offsetParent, which grows with everything above it.
  holdObserver = new ResizeObserver(() => _scrollToElement($el))
  holdObserver.observe($el.offsetParent)
}

function stopHolding() {
  holdObserver?.disconnect()
}

useEventListener(window, ['wheel', 'touchmove', 'pointerdown', 'keydown'], stopHolding, {
  passive: true,
})

function _scrollToElement($el: HTMLElement) {
  const scrollContainer = shellScrollContainer.value
  if (!scrollContainer) return
  const headerHeight = 64
  const top = $el.offsetTop - scrollContainer.scrollTop - headerHeight
  scrollContainer.scrollBy({ top, left: 0 })
}

function wait(ms: number) {
  return new Promise((resolve) => {
    setTimeout(resolve, ms)
  })
}

function setItemRef($component: any, item: any) {
  if ($component?.$el) {
    item.$el = $component.$el
  }
}

function onNewCommentChange(content: string) {
  // The editor emits on mount, before the draft has resolved. There is no buffer to write
  // into yet, and the composer is not editable, so the change is not the user's.
  if (!draftData.value) return
  draftData.value.content = content
}

async function discardComment() {
  discardError.value = null
  if (!editorObject.value?.isEmpty) {
    dialog.danger({
      title: 'Discard comment',
      worksOffline: true,
      message: 'Are you sure you want to discard your comment?',
      confirmLabel: 'Discard comment',
      cancelLabel: 'Keep comment',
      onConfirm: async () => {
        if (await draft.clear()) resetCommentState()
      },
    })
  } else {
    try {
      if (await draft.clear()) resetCommentState()
    } catch (error) {
      discardError.value = error
    }
  }
}

watch(showCommentBox, (val) => {
  if (val && !composerMinimized.value) {
    nextTick(() => {
      editorObject.value?.commands.focus()
      scrollToEnd()
    })
  }
})

watch(composerMinimized, (minimized) => {
  if (!minimized && showCommentBox.value) {
    nextTick(() => {
      editorObject.value?.commands.focus()
    })
  }
})

watch(
  [
    showCommentBox,
    composerMinimized,
    composerToolbarExpanded,
    composerEditorMaxHeight,
    composerEditorMinHeight,
  ],
  () => {
    saveComposerState()
  },
  { deep: true },
)

watch(
  composerStorageKey,
  () => {
    loadComposerState()
  },
  { immediate: true },
)

// Reopen the composer if a saved draft is restored for this discussion.
watch(
  draftData,
  (payload) => {
    if (payload && draft.restored.value) showCommentBox.value = true
  },
  { immediate: true },
)

// Opened from the Drafts list (?draft=comment): surface the restored reply by expanding
// and focusing the composer, then drop the flag so later edits don't re-trigger it.
watch(
  draftData,
  (payload) => {
    if (!payload || route.query.draft !== 'comment') return
    showCommentBox.value = true
    composerMinimized.value = false
    nextTick(() => {
      editorObject.value?.commands.focus('end')
      scrollToEnd()
    })
    const query = { ...route.query }
    delete query.draft
    router.replace({ query })
  },
  { immediate: true },
)

onMounted(() => {
  // Announce this area's reply box (quote insert target) and its comments (scroll
  // targets) to the rich-quote controller, instead of being reached into.
  richQuotes?.setReplyTarget({
    open: openCommentBox,
    getEditor: () => editorObject.value,
  })
  richQuotes?.setCommentNavigator({
    getCommentEl: getCommentContentElement,
    scrollToComment: scrollToCommentById,
    highlightComment,
  })
  if (!isAnonymousVisitor()) unsubscribeFromDoc = subscribeToDoc(props.doctype, String(props.name))
  stopActivityUpdates = onDocEvent('new_activity', (data) => {
    if (isAnonymousVisitor()) return
    // The payload stringifies the id (activity.py) but doctypes that autoname to an
    // integer hand this component a number, so a strict compare never matches and the
    // timeline silently stops updating. Compare as strings.
    if (data.reference_doctype === props.doctype && data.reference_name === String(props.name)) {
      reloadActivities()
      emit('new-activity', data.action)
    }
  })
})

onUnmounted(() => {
  richQuotes?.setReplyTarget(null)
  richQuotes?.setCommentNavigator(null)
  stopActivityUpdates?.()
  unsubscribeFromDoc?.()
  mutationObserver?.disconnect()
  resizeObserver?.disconnect()
  stopHolding()
  stopComposerResize()
})

watch(
  addComment,
  ($el) => {
    mutationObserver?.disconnect()
    resizeObserver?.disconnect()

    if (!$el) {
      addCommentHeight.value = 0
      emit('composer-resize')
      return
    }

    setupComposerMeasurement($el)
  },
  { immediate: true, flush: 'post' },
)

function setupComposerMeasurement($el: HTMLElement) {
  updateComposerHeight()

  mutationObserver = new MutationObserver(updateComposerHeight)
  mutationObserver.observe($el, { childList: true, subtree: true })

  resizeObserver = new ResizeObserver(updateComposerHeight)
  resizeObserver.observe($el)
}

function updateComposerHeight() {
  addCommentHeight.value = addComment.value?.clientHeight ?? 0
  emit('composer-resize')
}

function loadComposerState() {
  composerStateLoaded.value = false
  const state = readComposerState()
  showCommentBox.value = Boolean(state.open)
  composerMinimized.value = Boolean(state.minimized)
  composerToolbarExpanded.value = Boolean(state.toolbarExpanded)
  composerEditorMaxHeight.value = normalizeComposerHeight(state.editorMaxHeight)
  composerEditorMinHeight.value =
    state.editorMinHeight == null ? null : normalizeComposerHeight(state.editorMinHeight)
  composerStateLoaded.value = true
}

function saveComposerState() {
  if (!composerStateLoaded.value) return
  localStorage.setItem(
    composerStorageKey.value,
    JSON.stringify({
      open: showCommentBox.value,
      minimized: composerMinimized.value,
      toolbarExpanded: composerToolbarExpanded.value,
      editorMaxHeight: composerEditorMaxHeight.value,
      editorMinHeight: composerEditorMinHeight.value,
    } satisfies ComposerUiState),
  )
}

function readComposerState(): ComposerUiState {
  try {
    return JSON.parse(localStorage.getItem(composerStorageKey.value) || '{}')
  } catch {
    return {}
  }
}

function firstTextBlock(html: string) {
  const doc = new DOMParser().parseFromString(html, 'text/html')
  const blocks = Array.from(doc.body.querySelectorAll('p, li, blockquote, h1, h2, h3, h4, h5, h6'))
  const firstBlock = blocks.find((block) => block.textContent?.trim())
  return firstBlock?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
}

let resizeStartY = 0
let resizeStartHeight = DEFAULT_COMPOSER_EDITOR_HEIGHT
let resizeHandle: HTMLElement | null = null
let resizePointerId: number | null = null
// Timestamp of a drag that ended in the minimized state — used to swallow the
// click the browser synthesizes on release so it doesn't instantly reopen.
let dragMinimizedAt = 0

function startComposerResize(event: PointerEvent) {
  event.preventDefault()
  // Capture on the stable composer container, not the handle button — the button
  // unmounts when the drag minimizes the composer, but the container stays put, so
  // capture (and thus an upward drag back to reopen) survives the collapse.
  resizeHandle = addComment.value ?? (event.currentTarget as HTMLElement)
  resizePointerId = event.pointerId
  resizeHandle.setPointerCapture?.(event.pointerId)
  resizeStartY = event.clientY
  // Seed from the editor's actual rendered height (not the stored max), so the
  // drag continues smoothly from where the box currently is instead of jumping
  // to the cap on the first pointer move.
  const editorEl = editorObject.value?.view?.dom as HTMLElement | undefined
  resizeStartHeight = editorEl?.getBoundingClientRect().height ?? composerEditorMaxHeight.value
  document.body.style.cursor = 'ns-resize'
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', resizeComposer)
  window.addEventListener('pointerup', stopComposerResize)
  window.addEventListener('pointercancel', stopComposerResize)
}

function resizeComposer(event: PointerEvent) {
  const nextHeight = resizeStartHeight + resizeStartY - event.clientY
  // Below the threshold the composer collapses, but the drag stays live: keep
  // tracking so pulling back up past the threshold reopens and resizes it.
  if (nextHeight < MINIMIZE_COMPOSER_THRESHOLD) {
    composerMinimized.value = true
    // Heights shrank with the drag; reset them so a later restore (or a drag back
    // up) reopens at the normal size instead of the ~50px we collapsed through.
    composerEditorMinHeight.value = null
    composerEditorMaxHeight.value = DEFAULT_COMPOSER_EDITOR_HEIGHT
    return
  }
  composerMinimized.value = false
  const viewportMax = Math.floor(window.innerHeight * MAX_COMPOSER_EDITOR_VIEWPORT_RATIO)
  const height = Math.min(nextHeight, viewportMax)
  composerEditorMaxHeight.value = height
  composerEditorMinHeight.value = height
}

function stopComposerResize() {
  if (
    resizeHandle &&
    resizePointerId != null &&
    resizeHandle.hasPointerCapture?.(resizePointerId)
  ) {
    resizeHandle.releasePointerCapture(resizePointerId)
  }
  resizeHandle = null
  resizePointerId = null
  // Arm the click-swallow only when the drag actually left the composer collapsed.
  if (composerMinimized.value) dragMinimizedAt = Date.now()
  document.body.style.cursor = ''
  document.body.style.userSelect = ''
  window.removeEventListener('pointermove', resizeComposer)
  window.removeEventListener('pointerup', stopComposerResize)
  window.removeEventListener('pointercancel', stopComposerResize)
}

function normalizeComposerHeight(height?: number) {
  const viewportMaxHeight = Math.floor(window.innerHeight * MAX_COMPOSER_EDITOR_VIEWPORT_RATIO)
  const maxHeight = Math.max(MIN_COMPOSER_EDITOR_HEIGHT, viewportMaxHeight)
  return Math.min(
    Math.max(Math.round(height || DEFAULT_COMPOSER_EDITOR_HEIGHT), MIN_COMPOSER_EDITOR_HEIGHT),
    maxHeight,
  )
}

// Re-clamp a previously-sized composer when the window shrinks, so a tall box
// never spills past the (smaller) viewport. normalizeComposerHeight folds in the
// current viewport cap; the min is only touched when it was explicitly set
// (coupled by a resize) — grow mode leaves it null so the floor still applies.
function clampComposerToViewport() {
  composerEditorMaxHeight.value = normalizeComposerHeight(composerEditorMaxHeight.value)
  if (composerEditorMinHeight.value != null) {
    composerEditorMinHeight.value = normalizeComposerHeight(composerEditorMinHeight.value)
  }
}
useEventListener(window, 'resize', clampComposerToViewport)
</script>
