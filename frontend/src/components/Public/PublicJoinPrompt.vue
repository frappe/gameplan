<template>
  <Alert title="Log in to reply, react and follow along." :icon="false">
    <template #actions><PublicLoginButtons /></template>
  </Alert>
</template>

<script setup lang="ts">
import { Alert } from 'frappe-ui'
import PublicLoginButtons from './PublicLoginButtons.vue'
</script>
