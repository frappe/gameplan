<template>
  <!-- Phones draw a second line of details under the name, so the row grows to fit;
       desktop keeps its one-line 40px. -->
  <ListRow class="max-md:h-auto max-md:py-3" :class="asPage ? 'md:h-12' : 'md:h-10'">
    <ListCell>
      <IconPicker :modelValue="space.icon || ''" @update:modelValue="updateIcon">
        <template #default="{ togglePopover }">
          <Button
            variant="ghost"
            size="xs"
            class="shrink-0"
            tooltip="Edit icon"
            :disabled="!canEditSpace"
            @click="togglePopover()"
          >
            <template #icon>
              <SpaceIcon :icon="space.icon" class="size-4 text-ink-gray-6" />
            </template>
          </Button>
        </template>
      </IconPicker>

      <div class="min-w-0 flex-1">
        <div class="flex min-w-0 items-center gap-1.5">
          <input
            v-model="title"
            aria-label="Space title"
            class="h-7 min-w-0 flex-1 rounded-4 border border-transparent bg-transparent py-0 ps-1 pe-2 text-base text-ink-gray-8 outline-none ring-0 transition-colors hover:border-outline-gray-2 focus:border-outline-gray-3 focus:ring-0 disabled:cursor-not-allowed disabled:text-ink-gray-6 disabled:hover:border-transparent"
            :disabled="!canEditSpace"
            @blur="saveTitle"
            @keydown.enter.prevent="saveTitle"
          />
          <span
            v-if="isMemberAccess(space.visibility)"
            class="lucide-lock size-3.5 shrink-0 text-ink-gray-5"
          />
        </div>
        <div class="mt-0.5 truncate text-sm text-ink-gray-5 md:hidden">
          {{
            [visibilityTier(space.visibility), !asPage && contentLabel, guestsLabel]
              .filter(Boolean)
              .join(' · ')
          }}
        </div>
      </div>
    </ListCell>

    <ListCell v-if="asPage" class="max-md:hidden">
      <Button
        v-if="canChangeVisibility"
        size="xs"
        variant="ghost"
        :label="visibilityTier(space.visibility)"
        icon-right="lucide-arrow-up-right text-ink-gray-5"
        @click="showAccessDialog = true"
      />
      <div v-else class="w-full truncate px-1.5 text-sm text-ink-gray-5">
        {{ visibilityTier(space.visibility) }}
      </div>
      <SpaceAccessDialog
        v-if="canChangeVisibility"
        v-model="showAccessDialog"
        :spaceId="space.name"
      />
    </ListCell>
    <ListCell v-else class="max-md:hidden">
      <div class="w-full truncate text-sm text-ink-gray-5">{{ contentLabel }}</div>
    </ListCell>

    <ListCell v-if="showGuests" class="max-md:hidden">
      <div class="w-full truncate text-sm text-ink-gray-5">{{ guestsLabel }}</div>
    </ListCell>

    <ListCell class="justify-end gap-1">
      <Button
        v-if="!space.archived_at && !asPage"
        variant="ghost"
        :icon="isSpaceNotifying(space.name) ? 'lucide-bell' : 'lucide-bell-off'"
        :tooltip="isSpaceNotifying(space.name) ? 'Notifications on' : 'Notifications off'"
        @click="toggleSpaceNotifications(space.name)"
      />
      <Button
        v-if="space.archived_at && canRestoreSpace"
        variant="ghost"
        icon="lucide-archive-restore"
        tooltip="Unarchive space"
        :loading="isDocMethodLoading(space.name, 'unarchive')"
        @click="restoreSpace"
      />
      <SpaceOptions v-else-if="!space.archived_at" align="end" :spaceId="space.name" />
    </ListCell>
  </ListRow>
</template>

<script setup lang="ts">
import { computed, ref, watch, inject } from 'vue'
import { panelAsPage } from '@/components/Settings'
import { Button, useDoctype } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'
import IconPicker from '@/components/IconPicker.vue'
import SpaceAccessDialog from '@/components/SpaceAccessDialog.vue'
import SpaceIcon from '@/components/SpaceIcon.vue'
import SpaceOptions from '@/components/SpaceOptions.vue'
import { isSpaceNotifying, toggleSpaceNotifications } from '@/data/spaceNotifications'
import {
  isDocMethodLoading,
  spaces,
  type Space,
  unarchiveSpace,
  useSpacePermissions,
} from '@/data/spaces'
import { readOnlyMode } from '@/data/readOnlyMode'
import { useSessionUser } from '@/data/users'
import type { GPProject } from '@/types/doctypes'
import { canManageSpace, canMoveContentToSpace } from '@/utils/permissions'
import { isMemberAccess, visibilityTier } from '@/utils/visibility'

const props = defineProps<{
  space: Space
  pagesCount: number
  guestsCount: number
  showGuests: boolean
}>()

const project = useDoctype<GPProject>('GP Project')
const title = ref(props.space.title)
const savingTitle = ref(false)
const sessionUser = useSessionUser()
// The title field and the icon picker write GP Project, which the backend gates with
// can_manage_space. Every member can read a public space here, so being on this screen
// says nothing about being allowed to rename what is on it.
const canManageSpaceSettings = computed(
  () => !readOnlyMode && canManageSpace(props.space, sessionUser),
)
const canEditSpace = computed(() => canManageSpaceSettings.value && !props.space.archived_at)
const canRestoreSpace = computed(
  () =>
    canManageSpaceSettings.value &&
    canMoveContentToSpace(null, { ...props.space, archived_at: undefined }, sessionUser),
)
const contentLabel = computed(() => {
  const counts = [
    formatNonZeroCount(props.space.discussions_count ?? 0, 'post'),
    formatNonZeroCount(props.pagesCount, 'page'),
    formatNonZeroCount(props.space.tasks_count ?? 0, 'task'),
  ].filter((count): count is string => Boolean(count))

  return counts.length ? counts.join(' / ') : 'No content'
})
const guestsLabel = computed(() =>
  props.guestsCount > 0 ? formatCount(props.guestsCount, 'guest') : '',
)

watch(
  () => props.space.title,
  (value) => {
    title.value = value
  },
)

async function updateIcon(icon: string) {
  if (!canEditSpace.value || icon === props.space.icon) return
  await project.setValue.submit({
    name: props.space.name,
    icon,
  })
  await spaces.reload()
}

async function saveTitle() {
  const nextTitle = title.value.trim()
  if (savingTitle.value || !canEditSpace.value || !nextTitle || nextTitle === props.space.title) {
    title.value = props.space.title
    return
  }

  savingTitle.value = true
  try {
    await project.setValue.submit({
      name: props.space.name,
      title: nextTitle,
    })
    await spaces.reload()
  } finally {
    savingTitle.value = false
  }
}

async function restoreSpace() {
  await unarchiveSpace(props.space)
  await spaces.reload()
}

function formatCount(count: number, label: string) {
  return `${count} ${count === 1 ? label : `${label}s`}`
}

function formatNonZeroCount(count: number, label: string) {
  return count > 0 ? formatCount(count, label) : null
}

const asPage = inject(panelAsPage, false)
const showAccessDialog = ref(false)
const { canManageAccess } = useSpacePermissions(() => props.space.name)
const canChangeVisibility = computed(() => !props.space.archived_at && canManageAccess.value)
</script>
