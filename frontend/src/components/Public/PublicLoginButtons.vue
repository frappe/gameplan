<template>
  <Button :size="size" variant="subtle" label="Log in" :href="loginUrl()" target="_self" />
</template>

<script setup lang="ts">
import { Button } from 'frappe-ui'
import { loginUrl } from '@/utils/publicAccess'

withDefaults(defineProps<{ size?: 'sm' | 'md' }>(), { size: 'sm' })
</script>
