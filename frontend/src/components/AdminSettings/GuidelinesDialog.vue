<template>
  <Dialog v-model:open="open" title="Community guidelines" size="3xl" :actions="actions">
    <div
      class="rounded-5 border border-[--surface-gray-2] bg-surface-gray-2 px-3 py-2 transition-colors hover:border-outline-elevation-2 hover:bg-surface-gray-3 focus-within:border-outline-gray-4 focus-within:bg-surface-base focus-within:shadow-sm hover:focus-within:bg-surface-base"
      @keydown.esc="leaveEditor"
    >
      <ReadmeEditor
        v-if="open"
        v-model="text"
        max-height="55vh"
        :autofocus="Boolean(content)"
        placeholder="What's welcome here, what isn't, and what happens when someone crosses the line"
      />
    </div>
    <ErrorMessage v-if="error" class="mt-3" :message="error" />
  </Dialog>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { Dialog, ErrorMessage, call } from 'frappe-ui'
import { extractServerMessage } from '@/utils'

const ReadmeEditor = defineAsyncComponent(() => import('@/components/editor/ReadmeEditor.vue'))

const props = defineProps<{ content: string }>()
const emit = defineEmits<{ saved: [settings: Record<string, any>] }>()
const open = defineModel<boolean>('open', { required: true })

const text = ref('')
const saving = ref(false)
const error = ref('')

const actions = computed(() => [
  { label: 'Save', variant: 'solid' as const, loading: saving.value, onClick: save },
])

watch(open, (isOpen) => {
  if (!isOpen) return
  text.value = props.content
  error.value = ''
})

function leaveEditor(event: KeyboardEvent) {
  ;(event.target as HTMLElement).blur()
}

async function save() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    await call('gameplan.site_settings.save_settings', {
      values: { community_guidelines: text.value },
    })
    emit('saved', await call('gameplan.site_settings.get_settings'))
    open.value = false
  } catch (e) {
    error.value = extractServerMessage(e) || 'Could not save the guidelines'
  } finally {
    saving.value = false
  }
}
</script>
