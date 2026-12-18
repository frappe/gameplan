<template>
  <NodeViewWrapper class="not-prose my-3" contenteditable="false">
    <div
      v-if="node.attrs.poll"
      class="rounded-6 border border-outline-gray-2 px-4 pt-4 sm:min-w-[50%] sm:max-w-fit"
    >
      <Poll
        v-if="poll"
        embedded
        :poll="poll"
        :space="thread?.space()"
        :read-only-mode="thread?.readOnlyMode()"
      />
      <div v-else class="text-base text-ink-gray-5">Poll unavailable</div>
    </div>
    <div v-else-if="draft" class="space-y-4 rounded-6 border border-outline-gray-2 px-4 py-3">
      <FormControl
        ref="questionInput"
        type="text"
        label="Question"
        :model-value="draft.title"
        @update:model-value="update({ title: $event })"
      />
      <div ref="optionsList" class="space-y-2">
        <div class="text-sm leading-4 text-ink-gray-6">Options</div>
        <TextInput
          v-for="(option, i) in draft.options"
          :key="i"
          :placeholder="`Option ${i + 1}`"
          :model-value="option.title"
          @update:model-value="updateOption(i, $event)"
        >
          <template v-if="option.title" #suffix>
            <button
              type="button"
              class="-me-0.5 grid size-5 place-content-center rounded text-ink-gray-5 hover:text-ink-gray-8 focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
              :aria-label="`Remove option ${i + 1}`"
              @click="removeOption(i)"
            >
              <span class="lucide-x size-4" aria-hidden="true" />
            </button>
          </template>
        </TextInput>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <FormControl
          type="checkbox"
          label="Anonymous"
          :model-value="draft.anonymous"
          :disabled="draft.multiple_answers"
          @update:model-value="setAnonymous(Boolean($event))"
        />
        <FormControl
          type="checkbox"
          label="Multiple answers"
          :model-value="draft.multiple_answers"
          :disabled="draft.anonymous"
          @update:model-value="update({ multiple_answers: Boolean($event) })"
        />
        <Button variant="ghost" icon-left="lucide-clock" @click="showEndTime = true">
          {{ draft.stopped_at ? `Ends ${endTimeLabel(draft.stopped_at)}` : 'Set end time' }}
        </Button>
        <Button class="ms-auto" @click="deleteNode()">Remove poll</Button>
      </div>
      <PollEndDialog
        v-model="showEndTime"
        :initial="draft.stopped_at"
        :required="draft.anonymous"
        @schedule="setEndTime"
        @clear="setEndTime(null)"
      />
    </div>
  </NodeViewWrapper>
</template>
<script setup lang="ts">
import { computed, inject, nextTick, onMounted, ref, useTemplateRef } from 'vue'
import { NodeViewWrapper, nodeViewProps } from '@tiptap/vue-3'
import { Button, FormControl, TextInput, dayjsLocal } from 'frappe-ui'
import Poll from '../Poll.vue'
import PollEndDialog from '../PollEndDialog.vue'
import { endTimeLabel, toSiteTime } from '@/utils'
import { threadPollsKey, type PollDraft } from './poll-draft'

type InputRef = { focus: () => void } | null

const props = defineProps(nodeViewProps)

const thread = inject(threadPollsKey, null)
const questionInput = useTemplateRef<InputRef>('questionInput')
const optionsList = useTemplateRef<HTMLElement>('optionsList')

const showEndTime = ref(false)

const draft = computed<PollDraft | null>(() => props.node.attrs.draft)
const poll = computed(() => {
  const rows = thread?.embeddedPolls?.data ?? thread?.polls.data
  return rows?.find((p) => String(p.name) === String(props.node.attrs.poll))
})

onMounted(() => {
  // A frame later: the toolbar that inserted the block hands focus back to the editor
  // after its click, which would take it straight off the question.
  if (draft.value && !draft.value.title) {
    nextTick(() => requestAnimationFrame(() => questionInput.value?.focus()))
  }
  const resource = thread?.embeddedPolls ?? thread?.polls
  if (props.node.attrs.poll && resource && !poll.value && !resource.loading) {
    resource.reload()
  }
})

function update(patch: Partial<PollDraft>) {
  if (!draft.value) return
  props.updateAttributes({ draft: { ...draft.value, ...patch } })
}

const ANONYMOUS_POLL_DAYS = 7

function setAnonymous(anonymous: boolean) {
  if (!anonymous || draft.value?.stopped_at) return update({ anonymous })
  const inAWeek = dayjsLocal()
    .add(ANONYMOUS_POLL_DAYS, 'day')
    .startOf('hour')
    .format('YYYY-MM-DD HH:mm:ss')
  update({ anonymous, stopped_at: toSiteTime(inAWeek) })
}

function setEndTime(siteTime: string | null) {
  update({ stopped_at: siteTime })
  showEndTime.value = false
}

async function removeOption(index: number) {
  if (!draft.value) return
  const options = draft.value.options.filter((_, i) => i !== index)
  // Keep one empty row at the end to type the next option into, and at least two rows.
  while (options.at(-1)?.title === '') options.pop()
  options.push({ title: '' })
  while (options.length < 2) options.push({ title: '' })
  update({ options })
  // The cross unmounts or changes meaning (rows are keyed by index), so focus would be lost
  // or silently point at the next option.
  await nextTick()
  const inputs = optionsList.value?.querySelectorAll('input')
  inputs?.[Math.min(index, inputs.length - 1)]?.focus()
}

function updateOption(index: number, title: string) {
  if (!draft.value) return
  const options = draft.value.options.map((option, i) => (i === index ? { title } : option))
  if (options[options.length - 1].title) options.push({ title: '' })
  update({ options })
}
</script>
