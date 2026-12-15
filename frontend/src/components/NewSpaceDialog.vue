<template>
  <Dialog title="New Space" v-model:open="show">
    <p class="text-p-base text-ink-gray-6">
      Spaces keep discussions, tasks, and pages in one place. Use them to group by community,
      project, or any topic.
    </p>
    <div class="mt-3 space-y-2">
      <div class="space-x-2 flex items-center w-full">
        <IconPicker v-model="newSpace.doc.icon" v-slot="{ togglePopover }">
          <Button @click="togglePopover()">
            <template #icon>
              <SpaceIcon v-if="newSpace.doc.icon" :icon="newSpace.doc.icon" class="size-4" />
              <span v-else class="lucide-plus h-4 w-4" />
            </template>
          </Button>
        </IconPicker>
        <TextInput
          class="w-full"
          placeholder="Space name"
          id="new-space-name"
          v-model="newSpace.doc.title"
          autofocus
        />
      </div>
      <div v-if="!isCommunityLocked" class="flex gap-2">
        <div class="size-7 shrink-0"></div>
        <div class="w-full">
          <Combobox
            placeholder="Community"
            :options="communityOptions"
            v-model="selectedCommunity"
          />
        </div>
      </div>
      <div class="flex items-center space-x-2">
        <div class="w-7 h-7"></div>
        <div class="w-full">
          <FormControl
            type="select"
            label="Visibility"
            :options="visibilityOptions"
            :description="selectedVisibilityDescription"
            v-model="newSpace.doc.visibility"
          />
          <Alert
            v-if="newSpace.doc.visibility === VISIBILITY_PUBLIC && publicAccessEnabled()"
            class="mt-3"
            theme="amber"
            title="This will be public"
            description="Anyone on the internet will be able to read this Space and everything posted in it, without signing in. Search engines can list it."
          />
        </div>
      </div>
    </div>
    <div class="mt-4">
      <ErrorMessage :message="newSpace.error" />
    </div>

    <template #actions>
      <div class="flex items-center space-x-2 justify-end">
        <Button>Cancel</Button>
        <Button variant="solid" @click="submit" :loading="newSpace.loading">Create Space</Button>
      </div>
    </template>
  </Dialog>
</template>
<script setup lang="ts">
import {
  Alert,
  Dialog,
  ErrorMessage,
  FormControl,
  TextInput,
  Combobox,
  type ComboboxOption,
} from 'frappe-ui'
import IconPicker from './IconPicker.vue'
import SpaceIcon from './SpaceIcon.vue'
import { useNewDoc } from 'frappe-ui'
import { GPProject, GPTeam } from '@/types/doctypes'
import { spaces } from '@/data/spaces'
import { computed, h, ref, watch } from 'vue'
import { activeCommunities, communities } from '@/data/communities'
import { isGameplanAdmin } from '@/data/users'
import { until } from '@vueuse/core'
import { getCommunity } from '@/data/communities'
import { publicAccessEnabled } from '@/utils/publicAccess'
import {
  creatableVisibilityOptions,
  VISIBILITY_GENERAL,
  VISIBILITY_PUBLIC,
} from '@/utils/visibility'

const props = defineProps<{
  // When set, the dialog always creates in this community and hides the community picker.
  lockedCommunityId?: string
}>()

const show = defineModel<boolean>()
const newSpace = useNewDoc<GPProject>('GP Project', {
  title: '',
  icon: '',
  team: '',
  visibility: VISIBILITY_GENERAL,
})
const selectedCommunity = ref<string | null>(null)
// General by default. Gameplan Admins may also create a Public space, but only in a
// community that all members can read.
const visibilityOptions = computed(() =>
  creatableVisibilityOptions(
    'GP Project',
    isGameplanAdmin(),
    getCommunity(props.lockedCommunityId || selectedCommunity.value || ''),
  ),
)
const selectedVisibilityDescription = computed(
  () =>
    visibilityOptions.value.find((option) => option.value === newSpace.doc.visibility)?.description,
)
watch(visibilityOptions, (options) => {
  if (!options.some((option) => option.value === newSpace.doc.visibility)) {
    newSpace.doc.visibility = VISIBILITY_GENERAL
  }
})

const isCommunityLocked = computed(() => Boolean(props.lockedCommunityId))

watch(show, (value: boolean) => {
  if (value) {
    if (props.lockedCommunityId) {
      selectCommunity(props.lockedCommunityId)
    } else {
      selectedCommunity.value = null
    }
  }
})

const communityOptions = computed((): ComboboxOption[] => {
  let options = activeCommunities.value.map((community) => ({
    label: community.title,
    value: community.name,
  }))

  // Users can create spaces, but creating a new community is global-admin only.
  if (!isGameplanAdmin()) return options

  const createNewOption = {
    type: 'custom' as const,
    key: 'create_new',
    label: 'Create new',
    slots: {
      prefix: () => h('span', { class: 'lucide-plus' }),
      label: ({ query }) => `Create New: ${query}`,
    },
    condition: ({ query }) =>
      query.length > 0 &&
      !activeCommunities.value.map((community) => community.title).includes(query),
    onClick: async ({ query }) => {
      let currentActiveCommunitiesCount = activeCommunities.value.length
      const community = (await communities.insert.submit({ title: query })) as unknown as GPTeam
      if (community) {
        await until(
          () => activeCommunities.value.length > currentActiveCommunitiesCount,
        ).toBeTruthy()
        selectCommunity(community.name)
      }
    },
  } as ComboboxOption

  return [...options, createNewOption]
})

function selectCommunity(communityId: string) {
  let option = communityOptions.value.find((option) =>
    option.type === 'custom' ? option.key === communityId : option.value === communityId,
  )
  if (option && option.type !== 'custom') {
    selectedCommunity.value = option.value
  }
}

function submit() {
  const community = props.lockedCommunityId || selectedCommunity.value
  if (community) {
    newSpace.doc.team = community
  }
  newSpace
    .submit()
    .then(() => {
      // TODO: useNewDoc should automatically reload related resources
      spaces.reload()
      show.value = false
    })
    .catch(() => {})
}
</script>
