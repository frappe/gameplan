<template>
  <section v-if="progress" class="mb-5 mt-5" data-testid="my-trust-level">
    <h2 class="text-base font-medium text-ink-gray-9">Your level</h2>
    <button
      type="button"
      class="mt-2 flex w-full items-center justify-between gap-3 rounded-5 border border-outline-gray-1 px-4 py-3 text-start transition-colors hover:bg-surface-gray-1 focus-visible:focus-ring"
      aria-haspopup="dialog"
      @click="open = true"
    >
      <span class="text-base text-ink-gray-9">{{ LEVEL_NAMES[progress.level] }}</span>
      <span class="flex items-center gap-2">
        <Badge :label="`Level ${progress.level}`" />
        <span class="lucide-chevron-right size-4 text-ink-gray-5" aria-hidden="true" />
      </span>
    </button>
    <Dialog v-model:open="open" :title="LEVEL_NAMES[progress.level]">
      <p class="mb-3 text-p-sm text-ink-gray-7">{{ levelDescriptions[progress.level] }}</p>
      <TrustRequirements :progress="progress" />
    </Dialog>
  </section>
</template>
<script setup lang="ts">
import { Badge, Dialog, useCall } from 'frappe-ui'
import { computed, ref } from 'vue'
import TrustRequirements from '@/components/TrustRequirements.vue'
import { LEVEL_NAMES, levelDescriptions, type LevelProgress } from '@/data/trustLevels'

// POST: the first read can store the member's level, and a GET would discard it.
const request = useCall<({ enabled: 1 } & LevelProgress) | { enabled: 0 }>({
  url: '/api/v2/method/gameplan.trust_levels.my_level',
  method: 'POST',
  immediate: true,
})
const progress = computed(() => {
  const data = request.data
  return data && data.enabled ? (data as LevelProgress) : null
})
const open = ref(false)
</script>
