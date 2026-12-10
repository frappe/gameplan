<template>
  <Dialog
    v-model:open="open"
    :title="`Communities ${user.full_name} moderates`"
    :dismissible="!saving"
  >
    <p class="text-p-sm text-ink-gray-6">
      Moderators review reports, remove posts and ban members in the Communities you pick. Only
      Communities they belong to are listed.
    </p>
    <p v-if="user.role === 'Gameplan Admin'" class="mt-2 text-p-sm text-ink-gray-6">
      They will stop being an admin.
    </p>
    <p v-if="loading" role="status" class="mt-4 text-p-sm text-ink-gray-5">Loading…</p>
    <div v-else-if="communities.length" class="mt-4 divide-y divide-outline-gray-1">
      <div v-for="community in communities" :key="community.name" class="py-2.5">
        <Checkbox
          :label="community.title"
          :model-value="picked.has(community.name)"
          :disabled="saving"
          @update:model-value="toggle(community.name, $event)"
        />
      </div>
    </div>
    <p v-else class="mt-4 text-p-sm text-ink-gray-5">
      They don't belong to any Community yet. Add them to one from its Members list first.
    </p>
    <ErrorMessage v-if="error" class="mt-3" :message="error" />
    <template #actions>
      <Button
        v-if="!loading && !communities.length"
        variant="solid"
        icon-left="lucide-building-2"
        :route="{ name: 'SettingsTab', params: { tab: 'communities' } }"
        @click="open = false"
        >Open Communities</Button
      >
      <Button
        v-else
        variant="solid"
        :disabled="loading || !picked.size"
        :loading="saving"
        @click="save"
        >Save</Button
      >
    </template>
  </Dialog>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { Button, Checkbox, Dialog, ErrorMessage, call } from 'frappe-ui'
import type { UserInfo } from '@/data/users'
import { extractServerMessage } from '@/utils'

const props = defineProps<{ user: Pick<UserInfo, 'name' | 'full_name' | 'role'> }>()
const emit = defineEmits<{ saved: [user: UserInfo | null, moderates: boolean] }>()
const open = defineModel<boolean>('open', { default: false })

type Row = { name: string; title: string; is_moderator: number }
const communities = ref<Row[]>([])
const picked = ref(new Set<string>())
const loading = ref(false)
const saving = ref(false)
const error = ref('')

watch(
  open,
  async (value) => {
    if (!value) return
    error.value = ''
    loading.value = true
    try {
      communities.value = await call<Row[]>('gameplan.moderators.moderator_communities', {
        user: props.user.name,
      })
      picked.value = new Set(
        communities.value.filter((row) => row.is_moderator).map((row) => row.name),
      )
    } catch (e) {
      error.value = extractServerMessage(e) || 'Could not load Communities'
    } finally {
      loading.value = false
    }
  },
  { immediate: true },
)

function toggle(name: string, checked: unknown) {
  const next = new Set(picked.value)
  if (checked) next.add(name)
  else next.delete(name)
  picked.value = next
}

async function save() {
  saving.value = true
  error.value = ''
  try {
    let updated: UserInfo | null = null
    if (props.user.role !== 'Gameplan Member') {
      updated = await call<UserInfo>('gameplan.api.change_user_role', {
        user: props.user.name,
        role: 'Gameplan Member',
      })
    }
    await call('gameplan.moderators.set_moderated_communities', {
      user: props.user.name,
      communities: [...picked.value],
    })
    emit('saved', updated, true)
    open.value = false
  } catch (e) {
    error.value = extractServerMessage(e) || 'Could not save'
  } finally {
    saving.value = false
  }
}
</script>
