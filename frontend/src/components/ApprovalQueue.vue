<template>
  <template v-if="!dialogOnly">
    <Teleport v-if="communityId" defer to="#moderation-review-toolbar">
      <slot name="actions" />
    </Teleport>
    <div v-else class="flex items-center justify-between gap-3 pb-3">
      <TabButtons
        v-model="status"
        :options="
          ['Pending', 'Approved', 'Rejected', 'Withdrawn'].map((v) => ({ label: v, value: v }))
        "
      />
      <slot name="actions" />
    </div>
    <ErrorMessage
      v-if="error"
      class="py-3"
      :message="extractServerMessage(error) || 'Could not load submissions'"
    />
    <p v-if="loading" role="status" class="py-6 text-base text-ink-gray-5">Loading submissions…</p>
    <div v-else-if="items.length" :class="{ 'border-t border-outline-gray-1': !communityId }">
      <ModerationRow
        v-for="item in items"
        :key="item.name"
        :class="
          communityId && [
            'cursor-pointer px-3',
            open && active === item.name ? 'bg-surface-gray-3' : 'hover:bg-surface-gray-1',
          ]
        "
        @click="communityId && inspect(item.name)"
      >
        <template #lead
          ><Avatar
            :image="useUser(item.owner).user_image"
            :label="useUser(item.owner).full_name"
            size="2xl"
        /></template>
        <template #title>
          <CensoredText
            :text="
              item.title ||
              (item.discussion_title
                ? `Reply in “${item.discussion_title}”`
                : `Reply to #${item.discussion}`)
            "
          />
        </template>
        <template v-if="item.excerpt" #detail><CensoredText :text="item.excerpt" /></template>
        <template #meta>
          {{ useUser(item.owner).full_name }} ·
          <template v-if="item.community">{{ getCommunity(item.community)?.title }} · </template>
          <span :title="dayjsLocal(item.creation).format('D MMM YYYY [at] h:mm A')">{{
            dayjsLocal(item.creation).fromNow()
          }}</span>
        </template>
        <template #status>
          <Badge v-if="item.edit_name" label="Edit" />
          <Badge v-else :label="item.discussion ? 'Reply' : 'Discussion'" />
        </template>
        <template v-if="!communityId" #actions>
          <Button variant="subtle" @click="inspect(item.name)">View</Button>
        </template>
      </ModerationRow>
    </div>
    <ModerationEmpty
      v-else-if="!error"
      icon="lucide-check-check"
      :title="`No ${status.toLowerCase()} submissions`"
      :description="
        communityId && status === 'Pending'
          ? 'Posts from new members appear here before they are published.'
          : undefined
      "
    />
    <ModerationPager
      :previous="start > 0"
      :next="hasMore"
      @previous="changePage(-40)"
      @next="changePage(40)"
    />
  </template>
  <ModerationDialog
    v-model:open="open"
    title="Review submission"
    :busy="saving"
    :content-key="active"
  >
    <template v-if="details">
      <p class="text-base-medium">
        {{ details.title || `Reply to discussion #${details.discussion}` }}
      </p>
      <p class="mt-2 text-base text-ink-gray-5">
        {{ details.status }} · {{ useUser(details.owner).full_name }}
      </p>
      <CommentEditor :key="details.name" :value="details.content" :editable="false" />
    </template>
    <template v-if="details?.status === 'Pending' && communityId" #decision>
      <Textarea
        v-model="note"
        label="Feedback visible to the author"
        placeholder="Required to reject"
        :maxlength="500"
        :disabled="saving"
      />
    </template>
    <template v-if="details" #sidebar>
      <div class="space-y-4 text-ink-gray-9">
        <p class="text-base-medium">{{ useUser(details.owner).full_name }}</p>
        <p class="text-base text-ink-gray-6">
          {{ details.status }} · {{ dayjsLocal(details.creation).format('D MMM YYYY') }}
        </p>
        <p v-if="details.decision_note" class="mt-4 whitespace-pre-wrap text-base">
          {{ details.decision_note }}
        </p>
        <Button v-if="details.status === 'Approved'" class="mt-4" :route="publishedRoute"
          >Open published post</Button
        >
      </div>
    </template>
    <ErrorMessage
      v-if="detailError"
      class="mt-3"
      :message="extractServerMessage(detailError) || 'Could not review this submission'"
    />
    <template #actions>
      <Button v-if="detailError" :disabled="saving" @click="inspect(active)"
        >Refresh submission</Button
      >
      <template v-if="details?.status === 'Pending' && communityId">
        <Button
          :loading="saving && decision === 'Reject'"
          :disabled="saving || !note.trim()"
          @click="resolve('Reject')"
          >Reject</Button
        >
        <Button
          variant="solid"
          :loading="saving && decision === 'Approve'"
          :disabled="saving"
          @click="resolve('Approve')"
          >Approve</Button
        >
      </template>
      <Button
        v-if="details?.status === 'Pending' && !communityId"
        :loading="saving"
        @click="withdraw"
        >Withdraw submission</Button
      >
    </template>
  </ModerationDialog>
</template>

<script setup lang="ts">
import CensoredText from '@/components/CensoredText.vue'
import { computed, ref, watch } from 'vue'
import {
  Avatar,
  Badge,
  Button,
  ErrorMessage,
  TabButtons,
  Textarea,
  call,
  dayjsLocal,
  dialog,
} from 'frappe-ui'
import ModerationEmpty from './moderation/ModerationEmpty.vue'
import ModerationPager from './moderation/ModerationPager.vue'
import ModerationRow from './moderation/ModerationRow.vue'
import ModerationDialog from './ModerationDialog.vue'
import CommentEditor from '@/components/editor/CommentEditor.vue'
import { useUser } from '@/data/users'
import { getCommunity } from '@/data/communities'
import { communityScope } from '@/data/moderationActivity'
import { reloadDiscussionLists } from '@/data/discussions'
import { extractServerMessage } from '@/utils'
const props = defineProps<{ communityId?: string; dialogOnly?: boolean }>()
const emit = defineEmits<{ changed: [] }>()
const open = ref(false)
type Submission = {
  name: string
  edit_name?: string
  title?: string
  discussion?: string
  discussion_title?: string
  excerpt?: string
  owner: string
  creation: string
  status: string
  modified: string
  content: string
  decision_note?: string
  published_doctype?: string
  published_name?: string
  current_project: string
  current_community: string
  community?: string
}
const items = ref<Submission[]>([]),
  details = ref<Submission | null>(null)
const status = ref('Pending'),
  start = ref(0),
  hasMore = ref(false),
  loading = ref(false),
  saving = ref(false)
const error = ref<unknown>(null),
  detailError = ref<unknown>(null)
const active = ref(''),
  decision = ref('Approve'),
  note = ref('')
let listRequest = 0,
  detailRequest = 0
const publishedRoute = computed(() => ({
  name: 'Discussion',
  params: {
    communityId: details.value?.current_community,
    spaceId: details.value?.current_project,
    postId: details.value?.discussion || details.value?.published_name,
  },
  query: details.value?.discussion ? { comment: details.value.published_name } : {},
}))
async function load() {
  const current = ++listRequest
  items.value = []
  error.value = null
  loading.value = true
  try {
    const result = await call<{ items: Submission[]; has_more: boolean }>(
      'gameplan.approvals.queue',
      {
        ...communityScope(props.communityId || ''),
        status: status.value,
        start: start.value,
      },
    )
    if (current === listRequest) {
      items.value = result.items
      hasMore.value = result.has_more
    }
  } catch (e) {
    if (current === listRequest) error.value = e
  } finally {
    if (current === listRequest) loading.value = false
  }
}
watch(
  [() => props.communityId, status],
  () => {
    start.value = 0
    open.value = false
    detailRequest++
    if (!props.dialogOnly) load()
  },
  { immediate: true },
)
function changePage(delta: number) {
  start.value += delta
  load()
}
async function inspect(name: string) {
  const current = ++detailRequest
  active.value = name
  details.value = null
  detailError.value = null
  decision.value = 'Approve'
  note.value = ''
  open.value = true
  try {
    const result = await call<Submission>('gameplan.approvals.detail', { name })
    if (current === detailRequest) details.value = result
  } catch (e) {
    if (current === detailRequest) detailError.value = e
  }
}
async function resolve(action: string) {
  if (!details.value || saving.value) return
  saving.value = true
  decision.value = action
  detailError.value = null
  const index = items.value.findIndex((item) => item.name === active.value)
  try {
    await call('gameplan.approvals.decide', {
      name: details.value.name,
      decision: action,
      expected_modified: details.value.modified,
      note: note.value,
    })
    reloadDiscussionLists()
    emit('changed')
    await load()
    const next =
      props.communityId && index >= 0 ? items.value[index] || items.value.at(-1) : undefined
    if (next) inspect(next.name)
    else open.value = false
  } catch (e) {
    detailError.value = e
  } finally {
    saving.value = false
  }
}
defineExpose({ inspect })
function withdraw() {
  dialog.confirm({
    title: 'Withdraw submission',
    message: 'This submission will leave the approval queue. Its history stays available.',
    confirmLabel: 'Withdraw',
    onConfirm: () => resolve('Withdraw'),
  })
}
</script>
