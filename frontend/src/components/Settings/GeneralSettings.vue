<template>
  <PanelHeader title="General" />

  <PanelBody>
    <div class="space-y-11 pt-6">
      <section>
        <div class="divide-y divide-outline-gray-1">
          <SettingsRow
            title="Tasks and Pages"
            description="Show Tasks and Pages in every space and in the menus. Tasks and Pages are deprecated and will be removed soon."
          >
            <Switch v-model="enabled" :disabled="saving || readOnlyMode" />
          </SettingsRow>
          <!-- A site setting, not something this page can change, so it only shows the state. -->
          <SettingsRow title="Public reading" :description="publicReadingDescription">
            <Badge :label="publicReading ? 'On' : 'Off'" theme="gray" />
          </SettingsRow>
        </div>
      </section>
    </div>
  </PanelBody>
</template>

<script setup lang="ts">
// Declared so the parent's @close-dialog isn't treated as a failed attribute
// fallthrough (this component renders a fragment); it simply isn't emitted here.
defineEmits<{ (e: 'close-dialog'): void }>()
import { computed, ref } from 'vue'
import { Badge, SettingsRow, Switch, toast } from 'frappe-ui'
import PanelHeader from './PanelHeader.vue'
import PanelBody from './PanelBody.vue'
import { readOnlyMode } from '@/data/readOnlyMode'
import { setTasksAndPagesEnabled, tasksAndPagesEnabled } from '@/data/tasksAndPages'
import { errorText } from '@/utils'
import { publicAccessEnabled } from '@/utils/publicAccess'

const publicReading = publicAccessEnabled()
const publicReadingDescription = publicReading
  ? 'Anyone on the internet can read Public Spaces without logging in. Turned on by gameplan_public_access_enabled in site_config.json.'
  : 'Public Spaces are hidden from people who are not logged in. Turn on gameplan_public_access_enabled in site_config.json to open them.'

const saving = ref(false)

const enabled = computed({
  get: () => tasksAndPagesEnabled.value,
  set: save,
})

async function save(value: boolean) {
  if (saving.value || value === tasksAndPagesEnabled.value) return
  saving.value = true
  try {
    await setTasksAndPagesEnabled(value)
  } catch (error) {
    toast.error(errorText(error, 'Could not save the setting.'))
  } finally {
    saving.value = false
  }
}
</script>
