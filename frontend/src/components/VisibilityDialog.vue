<template>
  <!-- Top-aligned so the preview below the options grows downward and the options stay put.
       The gap above shrinks on short screens so the buttons stay in view (the dialog is
       about 44rem tall at its longest). -->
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
  /** For a space: its community, which decides whether it may be Public and who General means. */
  community?: CommunityContext
}>()
const emit = defineEmits<{ (event: 'changed', visibility: Visibility): void }>()
const show = defineModel<boolean>()

const isCommunity = computed(() => props.doctype === 'GP Team')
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
// Said below the options, not in the disabled one's description: that is dimmed too far to read.
const blockedReason = computed(() =>
  tiers.value.some((tier) => tier.disabled) ? publicBlockedReason(props.community) : '',
)

const documents = useDoctype(props.doctype)
const canChange = computed(() => isGameplanAdmin())
const current = computed(() => visibilityTier(props.visibility))
const selected = ref<Visibility>(current.value)
const changing = computed(() => selected.value !== current.value)
const impact = ref<Impact | null>(null)
const previewedTier = ref<Visibility | null>(null)
let previewVersion = 0
const impactLoading = ref(false)
const saving = computed(() => documents.runDocMethod.isLoading(props.name, 'set_visibility'))
const error = ref('')
const impactError = ref('')
const canSave = computed(
  () =>
    canChange.value &&
    changing.value &&
    !impactLoading.value &&
    previewedTier.value === selected.value &&
    !blockedBy.value.length,
)
const blockedBy = computed(() => impact.value?.blocked_by ?? [])
const actions = computed(() => [
  { label: 'Cancel' },
  {
    label: 'Change visibility',
    variant: 'solid' as const,
    disabled: !canSave.value,
    onClick: save,
  },
])

watch([show, () => props.name], () => {
  previewVersion++
  selected.value = current.value
  impact.value = null
  previewedTier.value = null
  impactLoading.value = false
  error.value = ''
  impactError.value = ''
})

async function choose(tier: Visibility) {
  if (!canChange.value || saving.value) return
  const version = ++previewVersion
  selected.value = tier
  impact.value = null
  previewedTier.value = null
  impactLoading.value = false
  error.value = ''
  impactError.value = ''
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
    if (version !== previewVersion) return
    impactError.value = errorText(e, 'Could not work out what this changes')
  } finally {
    if (version === previewVersion) impactLoading.value = false
  }
}

const becomingPublic = computed(
  () =>
    selected.value === VISIBILITY_PUBLIC &&
    current.value !== VISIBILITY_PUBLIC &&
    publicAccessEnabled(),
)

const impactLines = computed(() => {
  const i = impact.value
  if (!i) return []
  if (becomingPublic.value) {
    // Once anyone can read it, a count of signed-in people gaining access understates
    // who can see it, so say who can and how much is exposed.
    const lines = [
      'Anyone on the internet can read it without logging in, and search engines can list it.',
      'Anyone can sign up and reply, with limits on new accounts.',
    ]
    if (i.discussions_made_public) {
      lines.push(
        `${countLabel(i.discussions_made_public, 'discussion')} and ${
          i.discussions_made_public === 1 ? 'its' : 'their'
        } replies ${verb(i.discussions_made_public, 'becomes', 'become')} Public.`,
      )
    }
    return lines
  }
  const lines = [
    i.users_gaining_access &&
      `${countLabel(i.users_gaining_access, 'person', 'people')} will be able to read it.`,
    i.discussions_revealed &&
      `They can read ${countLabel(i.discussions_revealed, 'more discussion', 'more discussions')}, with all their replies.`,
    // Readable without logging in only matters while the site lets visitors in.
    publicAccessEnabled() &&
      i.discussions_made_public &&
      `${countLabel(i.discussions_made_public, 'discussion')} ${verb(
        i.discussions_made_public,
        'becomes',
        'become',
      )} readable by anyone on the internet, without logging in.`,
    i.users_losing_access && losingAccessLine(i),
    i.readers_after !== null &&
      selected.value === VISIBILITY_MEMBER_ACCESS &&
      `Only ${countLabel(i.readers_after, 'person', 'people')} will be able to read it: its members, invited guests and Gameplan Admins.`,
    publicAccessEnabled() &&
      i.discussions_no_longer_public &&
      `${countLabel(i.discussions_no_longer_public, 'discussion')} ${verb(
        i.discussions_no_longer_public,
        'stops',
        'stop',
      )} being readable without logging in.`,
  ].filter((line): line is string => typeof line === 'string')
  if (i.leaving_public && publicAccessEnabled()) {
    lines.push(
      'Anything that was Public may already have been read, copied or indexed elsewhere. Changing it back does not undo that.',
    )
  }
  if (!lines.length) lines.push('Nobody gains or loses access.')
  return lines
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
    // Leaving Public: these joined from the public site, or are guests of other spaces.
    return `${who}, who ${many ? 'are' : 'is'} not ${many ? 'Gameplan members' : 'a Gameplan member'}, will no longer be able to read or reply here. Their existing posts stay.`
  }
  const where = isCommunity.value ? ` to ${countLabel(i.spaces_losing_readers, 'Space')}` : ''
  return `${who} will lose access${where}, and their follows and unread markers there.`
}

function verb(n: number, one: string, many: string) {
  return n === 1 ? one : many
}
function countLabel(n: number, one: string, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`
}
</script>
