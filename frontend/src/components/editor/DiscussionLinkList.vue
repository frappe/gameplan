<template>
  <div
    v-if="items.length"
    class="min-w-40 max-w-96 rounded-6 border border-outline-gray-2 bg-surface-elevation-2 p-1 text-base shadow-2xl"
  >
    <div
      v-for="(item, index) in items"
      :key="item.name"
      role="option"
      :aria-selected="index === selectedIndex"
      :class="[
        'flex w-full cursor-pointer items-center gap-3 whitespace-nowrap rounded-4 px-2 py-1.5 text-sm text-ink-gray-9',
        index === selectedIndex ? 'bg-surface-gray-2' : '',
      ]"
      @click="command(item)"
      @mouseover="selectedIndex = index"
    >
      <span class="truncate">{{ item.title }}</span>
      <span class="ms-auto shrink-0 text-ink-gray-5">{{ spacePath(item.project) }}</span>
    </div>
    <div class="mt-1 border-t border-outline-gray-1 px-2 pb-0.5 pt-1.5 text-xs text-ink-gray-5">
      ↵ link · ⇧↵ preview
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { spacePath } from '@/utils/discussionLinks'

export interface DiscussionLinkItem {
  name: string
  title: string
  project: string
  preview?: boolean
}

const props = defineProps<{
  items: DiscussionLinkItem[]
  command: (item: DiscussionLinkItem) => void
}>()

const selectedIndex = ref(0)

watch(
  () => props.items,
  () => {
    selectedIndex.value = 0
  },
)

function onKeyDown({ event }: { event: KeyboardEvent }) {
  const count = props.items.length
  if (!count) return event.key === 'Enter'

  if (event.key === 'ArrowUp') {
    selectedIndex.value = (selectedIndex.value + count - 1) % count
  } else if (event.key === 'ArrowDown') {
    selectedIndex.value = (selectedIndex.value + 1) % count
  } else if (event.key === 'Enter') {
    props.command({ ...props.items[selectedIndex.value], preview: event.shiftKey })
  } else {
    return false
  }
  return true
}

defineExpose({ onKeyDown })
</script>
