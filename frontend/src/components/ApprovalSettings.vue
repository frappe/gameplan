<template>
  <Button variant="subtle" icon-left="lucide-settings-2" @click="show">Approval settings</Button>
  <Dialog v-model:open="open" title="Community post approval" :dismissible="!saving">
    <p class="mb-4 text-base text-ink-gray-6">
      Review posts from new members before they go live. Community staff are exempt.
    </p>
    <div ref="firstField" autofocus>
      <template v-if="levelsEnabled">
        <Select
          v-model="minLevel"
          label="Hold posts for approval from"
          :options="levelPolicies"
          :disabled="loading || saving"
          data-testid="approval-level"
        />
      </template>
      <Checkbox
        v-else
        v-model="enabled"
        label="Require approval for new contributors"
        :disabled="loading || saving"
      />
    </div>
    <TextInput
      v-if="enabled && !levelsEnabled"
      v-model="count"
      class="mt-4"
      label="Accepted contributions needed to post freely"
      type="number"
      :min="1"
      :max="100"
      :disabled="loading || saving"
    />
    <section class="mt-6 border-t border-outline-gray-1 pt-5" aria-labelledby="auto-hide-title">
      <div class="flex items-start justify-between gap-4">
        <div>
          <h3 id="auto-hide-title" class="text-base font-medium text-ink-gray-8">Auto-hide</h3>
          <p class="mt-1 text-p-sm text-ink-gray-6">
            Hide a post until review once enough members report it as spam or abuse.
          </p>
        </div>
        <Switch
          v-model="autoHideEnabled"
          aria-label="Hide reported posts automatically"
          :disabled="loading || saving || (!levelsEnabled && !autoHideEnabled)"
          data-testid="auto-hide-switch"
        />
      </div>
      <p v-if="!levelsEnabled" class="mt-2 text-p-sm text-ink-gray-6">
        Needs trust levels, which a global admin turns on in Admin settings.
      </p>
      <TextInput
        v-if="autoHideEnabled"
        v-model="threshold"
        class="mt-4"
        type="number"
        :min="3"
        :max="30"
        :disabled="loading || saving"
        data-testid="auto-hide-threshold"
      >
        <template #label>
          <span class="inline-flex items-center gap-1">
            Report weight that hides a post
            <Tooltip v-if="weightRows.length" :hover-delay="200">
              <button
                type="button"
                class="lucide-info size-3.5 text-ink-gray-5"
                aria-label="What each report counts"
                data-testid="report-weights"
              />
              <template #content>
                <div class="py-0.5">
                  <div class="font-medium">Each report counts</div>
                  <div v-for="row in weightRows" :key="row.names" class="mt-0.5 opacity-80">
                    {{ row.names }}: {{ row.weight }}
                  </div>
                </div>
              </template>
            </Tooltip>
          </span>
        </template>
      </TextInput>
    </section>
    <ErrorMessage
      v-if="error"
      class="mt-3"
      :message="extractServerMessage(error) || 'Could not update approval settings'"
    />
    <template #actions
      ><Button
        variant="solid"
        :disabled="
          loading ||
          !loaded ||
          (enabled &&
            !levelsEnabled &&
            (!Number.isInteger(Number(count)) || Number(count) < 1 || Number(count) > 100)) ||
          !thresholdValid
        "
        :loading="saving"
        @click="save"
        >Save approval policy</Button
      ></template
    >
  </Dialog>
</template>
<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import {
  Button,
  Checkbox,
  Dialog,
  ErrorMessage,
  Select,
  Switch,
  TextInput,
  Tooltip,
  call,
  toast,
} from 'frappe-ui'
import { LEVEL_NAMES } from '@/data/trustLevels'
import { extractServerMessage } from '@/utils'
const props = defineProps<{ communityId: string }>()
const levelPolicies = [
  { label: 'Nobody', value: '' },
  { label: 'Level 0 members', value: 'Level 1' },
  { label: 'Level 0 and Level 1 members', value: 'Level 2' },
]
const loaded = ref(false)
const firstField = ref<HTMLElement | null>(null)
const open = ref(false),
  enabled = ref(false),
  count = ref('3'),
  levelsEnabled = ref(false),
  minLevel = ref(''),
  loading = ref(false),
  saving = ref(false),
  error = ref<unknown>(null)
const autoHideEnabled = ref(false),
  threshold = ref('6')
const thresholdValid = computed(() => {
  const number = Number(threshold.value)
  return Number.isInteger(number) && number >= 3 && number <= 30
})
type AutoHideSettings = {
  enabled: number
  threshold: number
  weights: { levels: number[]; staff: number }
}
const weights = ref<AutoHideSettings['weights'] | null>(null)
// Levels with the same weight share a line: "Level 0, Level 1: 1".
const weightRows = computed(() => {
  if (!weights.value) return []
  const rows: { names: string; weight: number }[] = []
  weights.value.levels.forEach((weight, level) => {
    const last = rows.at(-1)
    if (last?.weight === weight) last.names += `, ${LEVEL_NAMES[level]}`
    else rows.push({ names: LEVEL_NAMES[level], weight })
  })
  return [...rows, { names: 'Community staff', weight: weights.value.staff }]
})
async function show() {
  open.value = true
  error.value = null
  loading.value = true
  loaded.value = false
  try {
    const [value, levels, autoHide] = await Promise.all([
      call<number>('gameplan.approval_policy.get_policy', { community: props.communityId }),
      call<{ levels_enabled: boolean; min_level: string }>(
        'gameplan.approval_policy.get_level_policy',
        { community: props.communityId },
      ),
      call<AutoHideSettings>('gameplan.auto_hide.get_settings', { community: props.communityId }),
    ])
    autoHideEnabled.value = Boolean(autoHide.enabled)
    threshold.value = String(autoHide.threshold)
    weights.value = autoHide.weights
    levelsEnabled.value = Boolean(levels.levels_enabled)
    minLevel.value = levels.min_level
    loaded.value = true
    enabled.value = value > 0
    count.value = String(value || 3)
  } catch (e) {
    error.value = e
  } finally {
    loading.value = false
  }
  await nextTick()
  if (open.value) {
    firstField.value
      ?.querySelector<HTMLElement>('button:not([disabled]), input:not([disabled])')
      ?.focus()
  }
}
async function save() {
  saving.value = true
  error.value = null
  try {
    if (levelsEnabled.value)
      await call('gameplan.approval_policy.set_level_policy', {
        community: props.communityId,
        min_level: minLevel.value,
      })
    else
      await call('gameplan.approval_policy.set_policy', {
        community: props.communityId,
        count: enabled.value ? Number(count.value) : 0,
      })
    await call('gameplan.auto_hide.save_settings', {
      community: props.communityId,
      enabled: autoHideEnabled.value ? 1 : 0,
      threshold: Number(threshold.value),
    })
    open.value = false
    toast.success('Approval policy saved.')
  } catch (e) {
    error.value = e
  } finally {
    saving.value = false
  }
}
</script>
