<template>
  <Alert title="Log in to participate" :icon="false">
    <template #actions><PublicLoginButtons /></template>
  </Alert>
</template>

<script setup lang="ts">
import { Alert } from 'frappe-ui'
import PublicLoginButtons from './PublicLoginButtons.vue'
</script>
