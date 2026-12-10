<template>
  <div class="flex min-h-screen items-center justify-center bg-surface-base p-6 text-ink-gray-9">
    <div class="flex max-w-md flex-col items-center gap-4 text-center">
      <span class="lucide-log-out size-8 text-ink-gray-5" aria-hidden="true" />
      <div class="flex flex-col gap-2">
        <h1 class="text-md font-semibold text-ink-gray-9">You're logged out on this device</h1>
        <p class="text-p-base text-ink-gray-6">
          Nothing from your account is kept here. Gameplan finishes logging you out as soon as it's
          back online.
        </p>
      </div>
      <Button v-if="online" variant="solid" icon-left="lucide-refresh-cw" @click="reload">
        Try again
      </Button>
    </div>
  </div>
</template>

<script setup lang="ts">
// Mounted in place of the app (main.ts), so it must not read any of the account's data.
import { watch } from 'vue'
import { Button } from 'frappe-ui'
import { isOnline as online } from '@/data/online'

// The reload finishes the logout (finishPendingLogout) and goes on to the login page.
function reload() {
  window.location.reload()
}

watch(online, (isOnline) => isOnline && reload())
</script>
