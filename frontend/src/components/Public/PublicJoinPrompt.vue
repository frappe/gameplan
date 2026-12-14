<template>
  <Alert :title="title" :icon="false" description="Log in to reply, react and follow along.">
    <template #actions><PublicLoginButtons size="md" /></template>
  </Alert>
</template>

<script setup lang="ts">
import { Alert } from 'frappe-ui'
import PublicLoginButtons from './PublicLoginButtons.vue'

withDefaults(defineProps<{ title?: string }>(), { title: 'Join the conversation' })
</script>
