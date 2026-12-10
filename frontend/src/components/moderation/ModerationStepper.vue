<template>
  <div class="flex items-center gap-1">
    <Button
      variant="ghost"
      icon="lucide-chevron-left"
      :label="previousLabel"
      :disabled="disabled || position === 1"
      @click="$emit('step', -1)"
    />
    <span class="text-p-sm text-ink-gray-6">{{ position }} of {{ total }}</span>
    <Button
      variant="ghost"
      icon="lucide-chevron-right"
      :label="nextLabel"
      :disabled="disabled || position === total"
      @click="$emit('step', 1)"
    />
  </div>
</template>
<script setup lang="ts">
import { Button } from 'frappe-ui'

defineProps<{
  position: number
  total: number
  previousLabel: string
  nextLabel: string
  disabled?: boolean
}>()
defineEmits<{ step: [delta: number] }>()
</script>
