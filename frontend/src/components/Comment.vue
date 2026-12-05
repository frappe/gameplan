<template>
  <div class="relative" :data-id="comment.name">
    <div
      v-if="highlight"
      class="absolute inset-0 translate-y- z-[5] rounded-4 border-2 -mx-4 -mb-4 mt-11 pointer-events-none"
    />
    <!--
      The author row is opaque, so while it is sticky it paints over the top of
      the comment's own body once the comment is taller than the scrollport —
      fine when reading, but it buries the line you are typing while editing
      (worst on a phone, where it eats ~56px of a keyboard-shrunk viewport).
      Same treatment the post editor already gets in DiscussionView.

      The negative margins widen the opaque row out to the container's padding
      edge. A selected image paints a ring 4px outside its own box, and that box
      is already the full column width, so a row that stopped at the column edge
      let the ring show above it. Same fix as DiscussionView.
    -->
    <div
      class="flex items-center bg-surface-base pb-2 pt-2 text-md text-ink-gray-8 sm:pt-14 sm:text-base"
      :class="{
        'sticky -top-px z-[1] -mx-3 px-3 sm:-mx-5 sm:px-5 sm:top-0': !isEditing,
      }"
    >
      <UserProfileLink class="me-3" :user="author.name">
        <UserAvatarWithHover class="sm:hidden" size="xl" :user="author.name" />
        <UserAvatarWithHover class="hidden sm:inline-flex" size="lg" :user="author.name" />
      </UserProfileLink>
      <div class="md:flex md:items-center">
        <UserProfileLink
          class="text-md-medium hover:text-ink-gray-9 sm:text-base sm:font-medium"
          :user="author.name"
        >
          {{ author.full_name }}
          <span class="hidden md:inline">&nbsp;&middot;&nbsp;</span>
        </UserProfileLink>
        <div>
          <Tooltip :text="fullTimestamp(comment.creation)">
            <time class="text-p-base text-ink-gray-5 sm:text-base" :datetime="comment.creation">
              {{ relativeTimestamp(comment.creation) }}
            </time>
          </Tooltip>
          <Tooltip v-if="comment.edited_at" :text="fullTimestamp(comment.edited_at)">
            <span class="text-ink-gray-5"> &nbsp;&middot; Edited </span>
          </Tooltip>
          <Badge
            v-if="isHighlighted"
            class="ml-2 align-middle"
            theme="gray"
            variant="subtle"
            size="md"
            label="Accepted answer"
          >
            <template #prefix>
              <span class="lucide-badge-check size-2.5" />
            </template>
          </Badge>
          <span v-if="isUpdating" class="italic text-ink-gray-5"> &nbsp;&middot; Sending… </span>
        </div>
      </div>
      <Dropdown
        v-if="!isEditing && !isUpdating"
        class="ms-auto print:hidden"
        align="end"
        :button="{
          icon: 'lucide-more-horizontal',
          variant: 'ghost',
          label: 'Comment options',
          disabled: isUpdating,
        }"
        :options="dropdownOptions"
      />
      <StickyRowFade v-if="!isEditing" />
    </div>
    <div class="flex-1" :aria-busy="isDraftLoading" :inert="isDraftLoading">
      <div v-if="isDraftLoading" role="status" class="mb-2 text-sm text-ink-gray-5">
        Loading draft…
      </div>
      <div
        :class="{
          'w-full rounded-6 border bg-surface-base p-4 focus-within:border-outline-gray-3':
            isEditing,
        }"
        @keydown.ctrl.enter.capture.stop="updateComment()"
        @keydown.meta.enter.capture.stop="updateComment()"
      >
        <div v-if="comment.hidden_at || comment.spam_removed_at" class="text-base text-ink-gray-5">
          <p>
            {{
              comment.spam_removed_at
                ? 'This reply was removed by a moderator.'
                : comment.auto_hidden
                  ? 'This reply was hidden after member reports and is waiting for review.'
                  : 'This reply was hidden by a moderator.'
            }}
          </p>
          <Button v-if="canModerate" class="mt-2" variant="ghost" @click="toggleHiddenContent">
            {{ hiddenContent ? 'Close preview' : 'View hidden reply' }}
          </Button>
          <CommentEditor v-if="hiddenContent" :value="hiddenContent" :editable="false" />
        </div>
        <div
          v-else-if="comment.deleted_at == null && !editorMounted && !isEditing"
          ref="contentPreview"
          data-slot="editor-content"
          class="ProseMirror prose-v3 max-w-none relative !whitespace-normal"
          v-html="comment.content"
        />
        <CommentEditor
          v-else-if="comment.deleted_at == null"
          :quote-source-id="`comment:${comment.name}`"
          :author="comment.owner"
          :value="isEditing && draftData ? draftData.content : comment.content"
          @change="onEditorChange"
          :editable="isEditing && !isDraftLoading"
          :submitButtonProps="{
            onClick: () => updateComment(),
            loading: isUpdating,
          }"
          :discardButtonProps="{
            onClick: () => discardEdit(),
            disabled: isUpdating,
          }"
          :error="updateErrorText"
        />
        <span class="text-base italic text-ink-gray-5" v-else> This message is deleted </span>
        <div
          class="mt-3"
          v-if="!comment.deleted_at && !comment.hidden_at && !comment.spam_removed_at && !isEditing"
        >
          <Reactions
            doctype="GP Comment"
            :name="comment.name"
            :read-only-mode="
              readOnlyMode ||
              Boolean(comment.hidden_at || comment.spam_removed_at || comment.deleted_at)
            "
          />
        </div>
      </div>
    </div>
    <RevisionsDialog
      v-model="showRevisionsDialog"
      doctype="GP Comment"
      :name="comment.name"
      fieldname="content"
    />
    <ReportDialog
      v-if="showReport"
      v-model:open="showReport"
      doctype="GP Comment"
      :name="String(comment.name)"
    />
  </div>
</template>

<script setup lang="ts">
import ReportDialog from './ReportDialog.vue'
import { canReport } from '@/data/reporting'
import { ref, computed, defineAsyncComponent, useTemplateRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useIntersectionObserver } from '@vueuse/core'
import { Button, Dropdown, Tooltip, shellScrollContainer, useDoctype, call, toast } from 'frappe-ui'
import { useList } from 'frappe-ui'
import {
  copyToClipboard,
  errorText,
  extractServerMessage,
  fullTimestamp,
  hasPendingUpload,
  relativeTimestamp,
} from '@/utils'
import UserProfileLink from './UserProfileLink.vue'
import CommentEditor from './editor/CommentEditor.vue'
import Reactions from './Reactions.vue'
import StickyRowFade from './StickyRowFade.vue'
// Lazy: htmldiff-js + motion-v only load when a viewer opens edit history.
const RevisionsDialog = defineAsyncComponent(() => import('./RevisionsDialog.vue'))
import UserAvatarWithHover from './UserAvatarWithHover.vue'
import { GPBookmark, GPComment } from '@/types/doctypes'
import { dialog } from 'frappe-ui'
import { tags } from '@/data/tags'
import { useDraftSync } from '@/data/useDraftSync'
import { refuseOffline } from '@/data/offline/requests'
import { useUser, useSessionUser } from '@/data/users'
import type { Space } from '@/data/spaces'
import { canDeleteContent, canModerateSpace, postActions } from '@/utils/permissions'
import { postedPollInContent } from '@/components/PollBlock/poll-draft'
import { captureError } from '@/utils/errorReporting'
import { isAnonymousVisitor } from '@/utils/publicAccess'
import { confirmDelete } from '@/utils/confirmDelete'

// Only the fields this component reads, so the task timeline can pass its slimmer rows.
type CommentRow = Pick<
  GPComment,
  | 'name'
  | 'content'
  | 'owner'
  | 'creation'
  | 'edited_at'
  | 'deleted_at'
  | 'hidden_at'
  | 'auto_hidden'
  | 'spam_removed_at'
  | 'reference_doctype'
>

interface Props {
  comment: CommentRow
  readOnlyMode?: boolean
  highlight?: boolean
  comments: Pick<ReturnType<typeof useList<GPComment>>, 'reload' | 'delete'>
  bookmarks?: ReturnType<typeof useList<GPBookmark>>
  // Space the comment's thread belongs to, for community-admin delete moderation.
  space?: Space | null
  canHighlight?: boolean
  highlightedReply?: string | null
}

const props = defineProps<Props>()
const showReport = ref(false)
const router = useRouter()
const emit = defineEmits<{
  highlight: []
  unhighlight: []
}>()
const isHighlighted = computed(() => props.highlightedReply === String(props.comment.name))
const contentPreview = useTemplateRef<HTMLElement>('contentPreview')
const editorMounted = ref(false)
const { stop: stopObservingPreview } = useIntersectionObserver(
  contentPreview,
  ([entry]) => {
    if (!entry?.isIntersecting) return
    editorMounted.value = true
    stopObservingPreview()
  },
  { root: shellScrollContainer, rootMargin: '100% 0px' },
)
const showRevisionsDialog = ref(false)
const commentType = useDoctype<GPComment>('GP Comment')
const hiddenContent = ref('')
const canModerate = computed(
  () =>
    props.comment.reference_doctype === 'GP Discussion' &&
    canModerateSpace(props.space, useSessionUser()),
)
watch(
  () => [props.comment.hidden_at, props.comment.spam_removed_at],
  () => {
    hiddenContent.value = ''
  },
)

async function toggleHiddenContent() {
  updateError.value = null
  try {
    hiddenContent.value = hiddenContent.value
      ? ''
      : await commentType.runDocMethod.submit({
          name: props.comment.name,
          method: 'get_hidden_content',
        })
  } catch (error) {
    updateError.value = error
  }
}

function moderateReply(spam = false) {
  const restore = !spam && Boolean(props.comment.hidden_at || props.comment.spam_removed_at)
  const automatic = restore && Boolean(props.comment.auto_hidden)
  dialog.prompt({
    title: restore ? 'Restore reply' : spam ? 'Delete spam' : 'Hide reply',
    message: restore
      ? automatic
        ? 'Member reports hid this reply automatically. Restoring it dismisses those reports, and it will not hide automatically again.'
        : 'Make this reply visible again?'
      : spam
        ? 'The reply will disappear from the thread and can be restored from Removed content.'
        : 'The reply will show a placeholder. Existing quotations in other posts stay unchanged.',
    fields: restore
      ? automatic
        ? [{ name: 'reason', label: 'Note for the review', type: 'textarea' }]
        : []
      : [{ name: 'reason', label: 'Reason', type: 'textarea', required: true }],
    confirmLabel: restore ? 'Restore reply' : spam ? 'Delete spam' : 'Hide reply',
    onConfirm: async ({ values }) => {
      await commentType.runDocMethod.submit({
        name: props.comment.name,
        method: restore ? 'restore' : spam ? 'delete_spam' : 'hide',
        params: { reason: values.reason || '' },
      })
      hiddenContent.value = ''
      await props.comments.reload()
    },
  })
}
const isEditing = ref(false)
const isUpdating = ref(false)
const updateError = ref<unknown>(null)
// What failed, so the fallback text names it. The server's own message still wins, such as a
// new account's 24-hour edit window.
const failedAction = ref<'save' | 'discard'>('save')
const updateErrorText = computed(() =>
  updateError.value
    ? errorText(
        updateError.value,
        `Couldn't ${failedAction.value} your changes. Your text is kept, so try again.`,
      )
    : null,
)
const author = computed(() => useUser(props.comment.owner))

// While editing, the comment body is an auto-saved draft: it survives reloads and
// silently restores if the edit is reopened. Dormant until the editor is open.
const originalEdit = ref<{ content: string; modified: string } | null>(null)
const draft = useDraftSync({
  identity: () => ({
    type: 'Comment',
    mode: 'Edit',
    referenceDoctype: 'GP Comment',
    referenceName: props.comment.name,
  }),
  enabled: isEditing,
  initialPayload: () => ({ content: originalEdit.value?.content ?? props.comment.content ?? '' }),
})
const draftData = draft.data
const isDraftLoading = draft.isLoading

const onEditorChange = (value: string) => {
  // Ignored unless this editor is in edit mode with a resolved draft behind it — while it
  // displays the saved comment, or while the draft is still loading, it owns no buffer.
  if (!isEditing.value || !draftData.value) return
  draftData.value.content = value
}

const startEditing = async () => {
  try {
    originalEdit.value = await call('gameplan.watched_word_edits.original', {
      doctype: 'GP Comment',
      name: props.comment.name,
    })
    isEditing.value = true
  } catch (e) {
    toast.error(extractServerMessage(e) || 'Could not open this edit')
  }
}

const discardEdit = async () => {
  try {
    // Offline, an edit saved to the server is kept, and the toast says why.
    if (!(await draft.clear())) return
    isEditing.value = false
    updateError.value = null
  } catch (error) {
    failedAction.value = 'discard'
    updateError.value = error
  }
}

const updateComment = () => {
  const content = draftData.value?.content
  if (!content?.trim() || hasPendingUpload(content) || refuseOffline()) return

  // Saving without the poll block deletes the poll and its votes, and a stray
  // Backspace is enough to remove the block, so ask first.
  const poll = postedPollInContent(props.comment.content)
  if (poll && postedPollInContent(content) !== poll) {
    dialog.danger({
      title: 'Remove poll',
      message: 'Saving this comment deletes its poll and all its votes. This cannot be undone.',
      confirmLabel: 'Remove poll',
      onConfirm: () => saveComment(content),
    })
    return
  }
  return saveComment(content)
}

const saveComment = async (content: string) => {
  isUpdating.value = true
  failedAction.value = 'save'
  updateError.value = null

  try {
    const draftName = await draft.flush()
    const result = await call<{ doctype: string }>('gameplan.watched_word_edits.submit', {
      doctype: 'GP Comment',
      name: props.comment.name,
      expected_modified: originalEdit.value?.modified,
      content,
      draft: draftName || '',
    })
    if (result.doctype === 'GP Submission') {
      await draft.forget()
      toast.success('Edit submitted for moderator approval. Find it in My submissions.')
    } else {
      await draft.commit()
    }
    await props.comments.reload()
    isEditing.value = false
    tags.reload()
  } catch (error) {
    updateError.value = error
  } finally {
    isUpdating.value = false
  }
}

const commentDoctype = useDoctype<GPComment>('GP Comment')

const isBookmarked = computed(() =>
  Boolean(props.bookmarks?.data?.some((b) => String(b.comment) === String(props.comment.name))),
)

const runBookmark = (method: 'add_bookmark' | 'remove_bookmark') =>
  commentDoctype.runDocMethod
    .submit({ name: props.comment.name, method })
    .then(() => props.bookmarks?.reload())
    .catch((error) =>
      captureError(error, { action: method.replace('_', '-'), comment: props.comment.name }),
    )

const copyLink = (comment: CommentRow) => {
  const location = window.location
  const url = `${location.origin}${location.pathname}?comment=${comment.name}`
  copyToClipboard(url)
}

const dropdownOptions = computed(() => [
  {
    label: 'Report',
    icon: 'lucide-flag',
    onClick: () => {
      showReport.value = true
    },
    condition: () =>
      props.comment.reference_doctype === 'GP Discussion' && canReport(props.comment, props.space),
  },
  {
    label: 'Moderation history',
    icon: 'lucide-history',
    onClick: () =>
      router.push({
        name: 'CommunityModeration',
        params: { communityId: props.space?.team },
        query: { tab: 'history', kind: 'reply', target: String(props.comment.name) },
      }),
    condition: () => canModerate.value,
  },
  {
    label:
      props.comment.hidden_at || props.comment.spam_removed_at ? 'Restore reply' : 'Hide reply',
    icon: props.comment.hidden_at ? 'lucide-eye' : 'lucide-eye-off',
    onClick: () => moderateReply(),
    condition: () => canModerate.value && !props.comment.deleted_at && !props.readOnlyMode,
  },
  {
    label: 'Delete spam',
    icon: 'lucide-trash',
    onClick: () => moderateReply(true),
    condition: () =>
      canModerate.value &&
      !props.comment.spam_removed_at &&
      !props.comment.deleted_at &&
      !props.readOnlyMode,
  },
  {
    label: 'Edit',
    icon: 'lucide-edit',
    onClick: () => startEditing(),
    condition: () =>
      !isEditing.value &&
      !isUpdating.value &&
      !props.comment.deleted_at &&
      !props.comment.hidden_at &&
      !props.comment.spam_removed_at &&
      !props.readOnlyMode &&
      postActions(props.comment, props.space, useSessionUser()).includes('edit'),
  },
  {
    label: 'Revisions',
    icon: 'lucide-rotate-ccw',
    onClick: () => (showRevisionsDialog.value = true),
    condition: () =>
      !props.readOnlyMode &&
      !isAnonymousVisitor() &&
      !props.comment.hidden_at &&
      !props.comment.spam_removed_at &&
      Boolean(props.comment.edited_at),
  },
  {
    label: 'Copy link',
    icon: 'lucide-link',
    onClick: () => copyLink(props.comment),
  },
  {
    label: isBookmarked.value ? 'Remove bookmark' : 'Bookmark',
    icon: isBookmarked.value ? 'lucide-bookmark-minus' : 'lucide-bookmark',
    onClick: () => runBookmark(isBookmarked.value ? 'remove_bookmark' : 'add_bookmark'),
    condition: () => Boolean(props.bookmarks) && (isBookmarked.value || !props.comment.deleted_at),
  },
  {
    label: 'Accept as answer',
    icon: 'lucide-badge-check',
    onClick: () => emit('highlight'),
    condition: () =>
      props.canHighlight &&
      !isHighlighted.value &&
      !props.comment.deleted_at &&
      !props.readOnlyMode,
  },
  {
    label: 'Remove accepted answer',
    icon: 'lucide-badge-x',
    onClick: () => emit('unhighlight'),
    condition: () => props.canHighlight && isHighlighted.value && !props.readOnlyMode,
  },
  {
    label: 'Delete',
    icon: 'lucide-trash',
    theme: 'red' as const,
    onClick: () => {
      confirmDelete({
        title: 'Delete this comment?',
        message: "The comment will be deleted. This can't be undone.",
        onDelete: () => props.comments.delete.submit({ name: props.comment.name }),
      })
    },
    condition: () =>
      !isEditing.value &&
      !isUpdating.value &&
      canDeleteContent(props.comment, props.space, useSessionUser()) &&
      props.comment.deleted_at == null &&
      !props.comment.hidden_at &&
      !props.comment.spam_removed_at &&
      !props.readOnlyMode,
  },
])
</script>
