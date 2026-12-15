<template>
  <Alert
    v-if="becomesPublic"
    class="mt-3"
    theme="amber"
    title="This will be public"
    :description="description"
  />
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { Alert } from 'frappe-ui'
import { useSpace } from '@/data/spaces'
import { isAnonymousEligibleSpace } from '@/utils/permissions'
import { publicAccessEnabled } from '@/utils/publicAccess'

const props = withDefaults(
  defineProps<{
    from: string | undefined
    to: string | null | undefined
    count?: number
  }>(),
  { count: 1 },
)

const source = useSpace(() => props.from)
const target = useSpace(() => props.to ?? undefined)

// Moving out of a public space, or between two public ones, changes nothing for readers
// who are not signed in, so only the move into public view gets a warning.
const becomesPublic = computed(
  () =>
    publicAccessEnabled() &&
    isAnonymousEligibleSpace(target.value) &&
    !isAnonymousEligibleSpace(source.value),
)

const description = computed(() => {
  const what = props.count === 1 ? 'This discussion' : `These ${props.count} discussions`
  return `${target.value?.title} is a public space. ${what} and all replies can be read by anyone on the internet without signing in, and search engines can list them.`
})
</script>
