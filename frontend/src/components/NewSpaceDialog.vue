<template>
  <Dialog :title="step === 'members' ? 'Add members' : 'New Space'" v-model:open="show">
    <template v-if="step === 'details'">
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
            @keydown.enter.prevent="next"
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
      </div>
      <RadioGroup v-model="newSpace.doc.visibility" class="mt-4" label="Who can read" padded>
        <Radio
          v-for="option in visibilityOptions"
          :key="option.value"
          :value="option.value"
          :label="option.label"
          :description="option.description"
          :disabled="option.disabled"
        />
      </RadioGroup>
      <p v-if="visibilityBlockedReason" class="mt-1 px-1.5 text-p-sm text-ink-gray-6">
        {{ visibilityBlockedReason }}
      </p>
      <Alert
        v-if="newSpace.doc.visibility === VISIBILITY_PUBLIC && publicAccessEnabled()"
        class="mt-3 w-full"
        title="This will be Public"
        description="Anyone on the internet can read this Space and everything in it without logging in, and search engines can list it."
      />
    </template>

    <!-- Step 2, for a Member Access Space only: nobody else can read it until added. -->
    <template v-else>
      <p class="text-p-base text-ink-gray-6">
        Only people you add can read {{ (newSpace.doc.title ?? '').trim() }}. You're already a
        member.
      </p>
      <Combobox
        class="mt-3 w-full"
        v-model="userToAdd"
        :options="addableUsers"
        placeholder="Add people"
        open-on-click
      >
        <template #item-prefix="{ item }">
          <UserAvatar :user="item.value" size="xs" />
        </template>
      </Combobox>
      <ul v-if="pickedUsers.length" class="mt-3 space-y-2">
        <li v-for="user in pickedUsers" :key="user" class="flex items-center gap-3">
          <UserAvatar :user="user" />
          <div class="min-w-0 flex-1 text-p-base">
            <div class="truncate text-ink-gray-8">{{ useUser(user).full_name }}</div>
            <div class="truncate text-sm text-ink-gray-5">{{ useUser(user).email }}</div>
          </div>
          <Button
            variant="ghost"
            icon="lucide-x"
            :label="`Remove ${useUser(user).full_name}`"
            @click="pickedUsers = pickedUsers.filter((picked) => picked !== user)"
          />
        </li>
      </ul>
      <p v-else class="mt-3 text-p-sm text-ink-gray-5">
        You can skip this and add people later from Manage access.
      </p>
    </template>

    <div class="mt-4">
      <ErrorMessage :message="newSpace.error" />
    </div>

    <template #actions>
      <div class="flex items-center gap-2">
        <Button v-if="step === 'members'" @click="step = 'details'">Back</Button>
        <div class="ms-auto flex items-center gap-2">
          <Button v-if="step === 'details'" @click="show = false">Cancel</Button>
          <Button
            variant="solid"
            :disabled="!canContinue"
            :loading="newSpace.loading"
            @click="next"
          >
            {{ primaryLabel }}
          </Button>
        </div>
      </div>
    </template>
  </Dialog>
</template>
<script setup lang="ts">
import {
  Alert,
  Dialog,
  ErrorMessage,
  Radio,
  RadioGroup,
  TextInput,
  Combobox,
  type ComboboxOption,
} from 'frappe-ui'
import IconPicker from './IconPicker.vue'
import SpaceIcon from './SpaceIcon.vue'
import UserAvatar from './UserAvatar.vue'
import { useNewDoc } from 'frappe-ui'
import { GPProject, GPTeam } from '@/types/doctypes'
import { spaces } from '@/data/spaces'
import { computed, h, ref, watch } from 'vue'
import { activeCommunities, communities } from '@/data/communities'
import { isGameplanAdmin, useSessionUser, useUser, users } from '@/data/users'
import { until } from '@vueuse/core'
import { getCommunity } from '@/data/communities'
import { publicAccessEnabled } from '@/utils/publicAccess'
import {
  creatableVisibilityOptions,
  VISIBILITY_GENERAL,
  VISIBILITY_MEMBER_ACCESS,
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
// community that is not Members only.
const visibilityOptions = computed(() =>
  creatableVisibilityOptions(
    'GP Project',
    isGameplanAdmin(),
    getCommunity(props.lockedCommunityId || selectedCommunity.value || ''),
  ),
)
const visibilityBlockedReason = computed(
  () => visibilityOptions.value.find((o) => o.disabledReason)?.disabledReason ?? '',
)
watch(visibilityOptions, (options) => {
  if (!options.some((o) => o.value === newSpace.doc.visibility && !o.disabled)) {
    newSpace.doc.visibility = VISIBILITY_GENERAL
  }
})

const isCommunityLocked = computed(() => Boolean(props.lockedCommunityId))

const step = ref<'details' | 'members'>('details')
const pickedUsers = ref<string[]>([])
const userToAdd = ref<string | null>(null)
const sessionUser = useSessionUser()
const communityId = computed(() => props.lockedCommunityId || selectedCommunity.value || '')
const needsMembers = computed(() => newSpace.doc.visibility === VISIBILITY_MEMBER_ACCESS)
const canContinue = computed(() => Boolean((newSpace.doc.title ?? '').trim() && communityId.value))
const primaryLabel = computed(() => {
  if (step.value === 'details' && needsMembers.value) return 'Next'
  if (step.value === 'members' && !pickedUsers.value.length) return 'Skip and create'
  return 'Create Space'
})

// The same people the Space access dialog offers: the Community's members, not guests.
const addableUsers = computed(() => {
  const communityMembers = new Set(
    (getCommunity(communityId.value)?.members || []).map((member) => member.user),
  )
  return (users.data || [])
    .filter((user) => user.enabled && user.isNotGuest && communityMembers.has(user.name))
    .filter((user) => user.name !== sessionUser.name && !pickedUsers.value.includes(user.name))
    .map((user) => ({ value: user.name, label: user.full_name }))
})

watch(userToAdd, (user) => {
  if (!user) return
  pickedUsers.value.push(user)
  userToAdd.value = null
})

function next() {
  if (!canContinue.value) return
  if (step.value === 'details' && needsMembers.value) {
    step.value = 'members'
    return
  }
  submit()
}

watch(show, (value: boolean) => {
  if (value) {
    step.value = 'details'
    pickedUsers.value = []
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
  newSpace.doc.members = needsMembers.value
    ? pickedUsers.value.map((user) => ({ user }) as GPProject['members'][number])
    : []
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
