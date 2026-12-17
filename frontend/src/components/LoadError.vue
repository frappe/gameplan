<template>
  <EmptyStateBox icon="lucide-cloud-alert" :description="message" role="alert">
    <div class="mt-4 flex flex-wrap justify-center gap-2">
      <Button variant="subtle" icon-left="lucide-rotate-ccw" label="Retry" @click="emit('retry')" />
      <!-- Other ways forward, such as Log in for a visitor. -->
      <slot />
    </div>
  </EmptyStateBox>
</template>

<script setup lang="ts">
// Stands in for content whose first load failed. Pass `message` through `errorText`.
import { Button } from 'frappe-ui'
import EmptyStateBox from './EmptyStateBox.vue'

defineProps<{
  message: string
}>()

const emit = defineEmits<{ retry: [] }>()
</script>
