<template>
  <Dialog
    :title="`Visibility of ${title}`"
    v-model:open="show"
    :actions="actions"
    padding-top="max(1rem, min(20vh, 100vh - 44rem))"
  >
    <div class="mt-2 space-y-4">
      <p v-if="!canChange" class="rounded bg-surface-gray-2 px-3 py-2 text-p-sm text-ink-gray-6">
        Only Gameplan Admins can change this.
      </p>

      <div>
        <RadioGroup
          :model-value="selected"
          :disabled="!canChange || saving"
          label="Who can read"
          padded
          @update:model-value="choose($event as Visibility)"
        >
          <Radio
            v-for="tier in tiers"
            :key="tier.value"
            :value="tier.value"
            :label="tierLabel(tier.value) + (tier.value === current ? ' (current)' : '')"
            :description="tier.description"
            :disabled="tier.disabled"
            @click="impactError && selected === tier.value && choose(tier.value)"
          />
        </RadioGroup>
        <p v-if="blockedReason" class="mt-1 px-1.5 text-p-sm text-ink-gray-6">
          {{ blockedReason }}
        </p>
      </div>

      <Alert
        v-if="blockedBy.length"
        :title="`${title} has Public Spaces`"
        :description="`Make ${blockedBy.length === 1 ? 'this Space' : 'these Spaces'} General or Members only first: ${blockedBy.join(', ')}.`"
      />
      <div
        v-else-if="changing"
        class="space-y-1.5 rounded-6 border border-outline-gray-2 px-3 py-2.5"
      >
        <div class="text-base-medium text-ink-gray-8">What this changes</div>
        <div v-if="impactLoading" class="text-p-sm text-ink-gray-5">Checking…</div>
        <div v-else-if="impactError" class="flex items-center justify-between gap-3" role="alert">
          <p class="text-p-sm text-ink-gray-6">{{ impactError }}</p>
          <Button
            size="sm"
            variant="subtle"
            icon-left="lucide-rotate-ccw"
            label="Retry"
            @click="choose(selected)"
          />
        </div>
        <ul v-else class="list-disc space-y-1 pl-4 text-p-sm text-ink-gray-7">
          <li v-for="line in impactLines" :key="line">{{ line }}</li>
        </ul>
      </div>

      <ErrorMessage :message="error" />
    </div>
  </Dialog>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  Alert,
  Button,
  Dialog,
  ErrorMessage,
  Radio,
  RadioGroup,
  toast,
  useDoctype,
} from 'frappe-ui'
import { isGameplanAdmin } from '@/data/users'
import { errorText } from '@/utils'
import { publicAccessEnabled } from '@/utils/publicAccess'
import {
  type CommunityContext,
  publicBlockedReason,
  tierLabel,
  tiersFor,
  visibilityDescription,
  VISIBILITY_MEMBER_ACCESS,
  VISIBILITY_PUBLIC,
  type Visibility,
  visibilityTier,
} from '@/utils/visibility'

interface Impact {
  blocked_by: string[]
  users_gaining_access: number
  users_losing_access: number
  users_losing_access_names: string[]
  losing_access_are_guests: boolean
  readers_after: number | null
  discussions_revealed: number
  discussions_made_public: number
  discussions_no_longer_public: number
  spaces_losing_readers: number
  leaving_public: boolean
}

const props = defineProps<{
  doctype: 'GP Team' | 'GP Project'
  name: string
  title: string
  visibility?: string | null
  community?: CommunityContext
}>()
const emit = defineEmits<{ (event: 'changed', visibility: Visibility): void }>()
const show = defineModel<boolean>()

const documents = useDoctype(props.doctype)
const canChange = computed(() => isGameplanAdmin())
const current = computed(() => visibilityTier(props.visibility))
const selected = ref<Visibility>(current.value)
const changing = computed(() => selected.value !== current.value)
const impact = ref<Impact | null>(null)
const previewedTier = ref<Visibility | null>(null)
const impactLoading = ref(false)
const error = ref('')
const impactError = ref('')
let previewVersion = 0

const tiers = computed(() =>
  tiersFor(props.doctype).map((value) => ({
    value,
    disabled:
      value === VISIBILITY_PUBLIC &&
      value !== current.value &&
      Boolean(publicBlockedReason(props.community)),
    description: visibilityDescription(props.doctype, value, props.community),
  })),
)
const blockedReason = computed(() =>
  tiers.value.some((tier) => tier.disabled) ? publicBlockedReason(props.community) : '',
)
const saving = computed(() => documents.runDocMethod.isLoading(props.name, 'set_visibility'))
const blockedBy = computed(() => impact.value?.blocked_by ?? [])
const canSave = computed(
  () =>
    canChange.value &&
    changing.value &&
    !impactLoading.value &&
    previewedTier.value === selected.value &&
    !blockedBy.value.length,
)
const actions = computed(() => [
  { label: 'Cancel' },
  {
    label: 'Change visibility',
    variant: 'solid' as const,
    disabled: !canSave.value,
    onClick: save,
  },
])

function resetPreview(tier: Visibility) {
  previewVersion++
  selected.value = tier
  impact.value = null
  previewedTier.value = null
  impactLoading.value = false
  error.value = ''
  impactError.value = ''
  return previewVersion
}

watch([show, () => props.name], () => resetPreview(current.value))

async function choose(tier: Visibility) {
  if (!canChange.value || saving.value) return
  const version = resetPreview(tier)
  if (!changing.value) return
  impactLoading.value = true
  try {
    const result = (await documents.runDocMethod.submit({
      name: props.name,
      method: 'get_visibility_change_impact',
      params: { visibility: tier },
    })) as unknown as Impact
    if (version !== previewVersion || !show.value) return
    if (!result) throw new Error('Could not work out what this changes')
    impact.value = result
    previewedTier.value = tier
  } catch (e) {
    if (version === previewVersion) {
      impactError.value = errorText(e, 'Could not work out what this changes')
    }
  } finally {
    if (version === previewVersion) impactLoading.value = false
  }
}

const plural = (n: number, one: string, many = `${one}s`) => (n === 1 ? one : many)
const countLabel = (n: number, one: string, many = `${one}s`) => `${n} ${plural(n, one, many)}`

const impactLines = computed(() => {
  const i = impact.value
  if (!i) return []
  const publicOn = publicAccessEnabled()
  if (publicOn && selected.value === VISIBILITY_PUBLIC && current.value !== VISIBILITY_PUBLIC) {
    const lines = [
      'Anyone on the internet can read it without logging in, and search engines can list it.',
      'Anyone can sign up and reply, with limits on new accounts.',
    ]
    if (i.discussions_made_public) {
      lines.push(
        `${countLabel(i.discussions_made_public, 'discussion')} and ${plural(i.discussions_made_public, 'its', 'their')} replies ${plural(i.discussions_made_public, 'becomes', 'become')} Public.`,
      )
    }
    return lines
  }
  const lines = [
    i.users_gaining_access &&
      `${countLabel(i.users_gaining_access, 'person', 'people')} will be able to read it.`,
    i.discussions_revealed &&
      `They can read ${countLabel(i.discussions_revealed, 'more discussion', 'more discussions')}, with all their replies.`,
    publicOn &&
      i.discussions_made_public &&
      `${countLabel(i.discussions_made_public, 'discussion')} ${plural(i.discussions_made_public, 'becomes', 'become')} readable by anyone on the internet, without logging in.`,
    i.users_losing_access && losingAccessLine(i),
    i.readers_after !== null &&
      selected.value === VISIBILITY_MEMBER_ACCESS &&
      `Only ${countLabel(i.readers_after, 'person', 'people')} will be able to read it: its members, invited guests and Gameplan Admins.`,
    publicOn &&
      i.discussions_no_longer_public &&
      `${countLabel(i.discussions_no_longer_public, 'discussion')} ${plural(i.discussions_no_longer_public, 'stops', 'stop')} being readable without logging in.`,
    publicOn &&
      i.leaving_public &&
      'Anything that was Public may already have been read, copied or indexed elsewhere. Changing it back does not undo that.',
  ].filter((line): line is string => typeof line === 'string')
  return lines.length ? lines : ['Nobody gains or loses access.']
})

async function save() {
  if (!canSave.value || saving.value) return
  const tier = selected.value
  error.value = ''
  try {
    await documents.runDocMethod.submit({
      name: props.name,
      method: 'set_visibility',
      params: { visibility: tier },
    })
    emit('changed', tier)
    toast.success(`${props.title} is now ${tierLabel(tier)}`)
    show.value = false
  } catch (e) {
    error.value = errorText(e, 'Could not change visibility')
  }
}

function losingAccessLine(i: Impact) {
  const names = i.users_losing_access_names
  const who = names.length
    ? names.length === 1
      ? names[0]
      : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`
    : countLabel(i.users_losing_access, 'person', 'people')
  const many = i.users_losing_access !== 1
  if (i.losing_access_are_guests) {
    return `${who}, who ${many ? 'are' : 'is'} not ${many ? 'Gameplan members' : 'a Gameplan member'}, will no longer be able to read or reply here. Their existing posts stay.`
  }
  const where =
    props.doctype === 'GP Team' ? ` to ${countLabel(i.spaces_losing_readers, 'Space')}` : ''
  return `${who} will lose access${where}, and their follows and unread markers there.`
}
</script>
