<template>
  <div class="divide-y divide-outline-gray-1">
    <SettingsRow
      title="Save for offline reading"
      description="Keep the newest discussions of the past month from your Spaces on this device, so they open without a connection"
    >
      <Switch :model-value="offlineDownloadsEnabled" @update:model-value="toggle" />
    </SettingsRow>

    <div>
      <SettingsRow title="On this device" :description="status" />
      <Progress v-if="downloads.syncing" class="pb-3.5" :value="progress" size="sm" />
      <div v-if="offlineDownloadsEnabled" class="flex flex-wrap gap-2 pb-3.5">
        <Button :disabled="downloads.syncing" @click="syncOfflineDownloadsNow">Sync now</Button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { computedAsync } from '@vueuse/core'
import { Button, Progress, SettingsRow, Switch, dayjs, dialog } from 'frappe-ui'
import {
  downloadedBytes,
  downloads,
  offlineDownloadsEnabled,
  setOfflineDownloads,
  syncOfflineDownloadsNow,
} from '@/data/offlineDownloads'

function toggle(enabled: boolean) {
  if (enabled) return setOfflineDownloads(true)
  dialog.confirm({
    title: 'Stop saving for offline?',
    worksOffline: true,
    message:
      'Downloaded discussions are removed from this device. Discussions you open are still kept, so they open offline too.',
    confirmLabel: 'Stop and remove',
    cancelLabel: 'Cancel',
    onConfirm: () => {
      setOfflineDownloads(false)
    },
  })
}

// Read again whenever a sync, a removal or the worker's image saves change what is held.
const size = computedAsync(async () => {
  void [downloads.count, downloads.syncing, downloads.imagesSavedAt]
  const bytes = await downloadedBytes().catch(() => 0)
  if (!bytes) return null
  return bytes < 1024 * 1024
    ? `${Math.round(bytes / 1024)} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`
}, null)

const status = computed(() => {
  if (!offlineDownloadsEnabled.value) return 'Only discussions you open are kept'
  if (downloads.syncing) {
    return downloads.total
      ? `Downloading ${downloads.done} of ${downloads.total} discussions…`
      : 'Checking for changes…'
  }
  if (downloads.storageLow) {
    const paused = 'This device is low on storage, so new downloads are paused'
    return downloads.count ? `${saved()}. ${paused}.` : `${paused}.`
  }
  if (!downloads.count && !downloads.lastSyncedAt) return 'Nothing downloaded yet'
  const parts = [downloads.incomplete ? `${saved()} so far` : saved()]
  if (downloads.lastSyncedAt) parts.push(`synced ${dayjs(downloads.lastSyncedAt).fromNow()}`)
  // The downloads themselves: the discussions with their comments, activity and polls, and
  // the images saved with them. Not the app's own files, which are not the person's to keep.
  if (size.value) parts.push(size.value)
  if (downloads.error) parts.push('last sync failed')
  return parts.join(' · ')
})

function saved() {
  return downloads.count === 1 ? '1 discussion saved' : `${downloads.count} discussions saved`
}

const progress = computed(() =>
  downloads.total ? Math.round((downloads.done / downloads.total) * 100) : 0,
)
</script>
