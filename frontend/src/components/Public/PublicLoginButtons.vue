<template>
  <Button :size="size" variant="subtle" label="Log in" :href="loginHref" target="_self" />
</template>

<script setup lang="ts">
import { Button } from 'frappe-ui'
import { useLoginUrl } from '@/utils/publicAccess'

withDefaults(defineProps<{ size?: 'sm' | 'md' }>(), { size: 'sm' })

const loginHref = useLoginUrl()
</script>
