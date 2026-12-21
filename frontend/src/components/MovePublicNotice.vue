<template>
  <p v-if="publicSpacesHidden" class="mt-2 text-p-sm text-ink-gray-5">
    Only Gameplan Admins can move {{ count === 1 ? 'a discussion' : 'discussions' }} into a Public
    Space.
  </p>
  <Alert
    v-if="becomesPublic"
    class="mt-3"
    title="This will be Public"
    :description="`${target?.title} is Public. Anyone on the internet can read ${count === 1 ? 'this discussion and its replies' : `these ${count} discussions and their replies`} without logging in, and search engines can list them.`"
  />
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { Alert } from 'frappe-ui'
import { spaces, useSpace } from '@/data/spaces'
import { useSessionUser } from '@/data/users'
import { canMoveContentToSpace, isAnonymousEligibleSpace } from '@/utils/permissions'
import { publicAccessEnabled } from '@/utils/publicAccess'

const props = withDefaults(
  defineProps<{ from: string | undefined; to: string | null | undefined; count?: number }>(),
  { count: 1 },
)
const source = useSpace(() => props.from)
const target = useSpace(() => props.to ?? undefined)
const publicSpacesHidden = computed(() =>
  (spaces.data || []).some(
    (s) =>
      !s.archived_at &&
      s.team === source.value?.team &&
      !canMoveContentToSpace(source.value, s, useSessionUser()),
  ),
)
const becomesPublic = computed(
  () =>
    publicAccessEnabled() &&
    isAnonymousEligibleSpace(target.value) &&
    !isAnonymousEligibleSpace(source.value),
)
</script>
