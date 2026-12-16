<template>
  <Alert
    v-if="becomesPublic"
    class="mt-3"
    theme="amber"
    title="This will be Public"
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
  const what =
    props.count === 1
      ? 'this discussion and its replies'
      : `these ${props.count} discussions and their replies`
  return `${target.value?.title} is Public. Anyone on the internet can read ${what} without logging in, and search engines can list them.`
})
</script>
