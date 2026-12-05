<template>
  <div class="divide-y divide-outline-gray-1">
    <AdminSettingField
      :id="`admin-setting-${toggle.key}`"
      v-model="draft[toggle.key]"
      :setting="toggle"
      :unsaved="unsaved.includes(toggle.key)"
      data-testid="trust-levels-switch"
    />
  </div>
  <div class="mt-6">
    <Tabs v-if="enabled" v-model="level">
      <TabList variant="underline">
        <TabTrigger
          v-for="(name, index) in LEVEL_NAMES"
          :key="name"
          :value="String(index)"
          :label="name"
        />
      </TabList>
    </Tabs>
    <h2 v-else class="text-lg-semibold text-ink-gray-8">Level 0 limits</h2>
    <div :class="enabled ? 'pt-5' : 'pt-1'">
      <p class="text-p-base text-ink-gray-6">
        <template v-if="!enabled">
          Trust levels are off. These limits still apply to guests who post in public Spaces.
        </template>
        <template v-else>
          <template v-if="shown === 0">{{ startingSentence }} </template>
          {{ levelDescriptions[shown] }}
        </template>
      </p>
      <div v-if="group" class="mt-3 divide-y divide-outline-gray-1">
        <section v-for="part in sections" :key="part.title" class="pt-6 pb-4">
          <h3 class="text-md-semibold text-ink-gray-9">{{ part.title }}</h3>
          <p v-if="part.description" class="mt-1 text-p-sm text-ink-gray-6">
            {{ part.description }}
          </p>
          <div class="mt-2">
            <SettingsRow
              v-for="([field], index) in part.fields"
              :key="field"
              :title="settingFor(field).label"
              class="!py-2 [&_label]:!font-normal [&_label]:text-ink-gray-7"
              :class="{
                'unsaved-row': unsaved.includes(trustPrefix + field),
                'item-line': index > 0,
              }"
            >
              <Select
                v-if="STARTING_LEVEL_FIELDS.includes(field)"
                :id="`admin-setting-${trustPrefix}${field}`"
                class="w-40"
                :model-value="String(draft[trustPrefix + field] ?? 0)"
                :options="STARTING_LEVEL_OPTIONS"
                @update:model-value="draft[trustPrefix + field] = Number($event)"
              />
              <TextInput
                v-else
                :id="`admin-setting-${trustPrefix}${field}`"
                v-model="draft[trustPrefix + field]"
                class="w-24"
                type="number"
                :step="field.endsWith('_multiplier') ? 0.1 : 1"
                :min="ranges[field]?.[0]"
                :max="ranges[field]?.[1]"
              />
            </SettingsRow>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>
<script setup lang="ts">
import { computed, ref } from 'vue'
import { Select, SettingsRow, TabList, TabTrigger, Tabs, TextInput } from 'frappe-ui'
import AdminSettingField from '@/components/AdminSettings/AdminSettingField.vue'
import { draft } from '@/components/AdminSettings/draft'
import { trustPrefix, type AdminSetting } from '@/components/AdminSettings/sections'
import {
  LEVEL_NAMES,
  SETTING_GROUPS,
  STARTING_LEVEL_FIELDS,
  STARTING_LEVEL_OPTIONS,
  levelDescriptions,
  type LevelNumber,
} from '@/data/trustLevels'

const props = defineProps<{
  settings: AdminSetting[]
  ranges: Record<string, [number, number]>
  unsaved: string[]
}>()

const toggle = computed(() => props.settings.find((s) => s.key === `${trustPrefix}enabled`)!)
const enabled = computed(() => Boolean(draft[toggle.value.key]))
const level = ref('1')
// With levels off only the Level 0 limits apply, and only to Guests in public Spaces.
const shown = computed(() => (enabled.value ? Number(level.value) : 0) as LevelNumber)
const group = computed(() => SETTING_GROUPS.find((item) => item.title === LEVEL_NAMES[shown.value]))

// Starting levels mean nothing while levels are off.
const sections = computed(
  () =>
    group.value?.sections.filter(
      (part) =>
        enabled.value || !part.fields.some(([field]) => STARTING_LEVEL_FIELDS.includes(field)),
    ) ?? [],
)

const startingSentence = computed(() => {
  const name = (field: string) => LEVEL_NAMES[Number(draft[trustPrefix + field]) || 0]
  return `People who sign up start at ${name('signup_start_level')}. Invited accounts start at ${name('invited_start_level')}.`
})

function settingFor(field: string) {
  return props.settings.find((s) => s.key === trustPrefix + field)!
}
</script>
<style scoped>
.item-line {
  @apply relative;
}
.item-line::before {
  content: '';
  @apply absolute inset-x-0 top-0 border-t border-outline-gray-1 opacity-60;
}
.unsaved-row > :deep(div:first-child > :first-child::after) {
  content: '';
  @apply ms-1.5 inline-block size-1.5 rounded-full bg-surface-gray-7 align-middle;
}
</style>
