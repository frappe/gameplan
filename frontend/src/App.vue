<template>
  <FrappeUIProvider>
    <div class="relative isolate h-full overflow-hidden">
      <!-- A signed-out visitor reads public pages inside the layout. The invalid-invitation page
           stands alone, whoever opens it, and so do the guidelines while public access is off. -->
      <router-view
        v-if="
          ['Onboarding', 'Login', 'InvitationInvalid'].includes($route.name) ||
          ($route.name === 'Guidelines' && !$session.isLoggedIn && !isPublicVisitor())
        "
      />
      <Layout v-else-if="$session.isLoggedIn || isPublicVisitor()">
        <!-- While on a /settings/* URL, keep rendering the page the dialog was
             opened over (displayedRoute) so it stays visible behind the overlay. -->
        <router-view :route="displayedRoute" />
      </Layout>
    </div>
    <NewTaskDialog v-if="taskDialogOpened" />
    <!-- usersReady, not sessionUserInfo.isFinished: a mid-session reload of the session user would
         flip isFinished back to false and unmount the open settings dialog.
         Phones have no dialog: a /settings/* URL is an ordinary page there
         (pages/SettingsPage.vue). -->
    <SettingsDialog v-if="$session.isLoggedIn && usersReady && !isMobileViewport" />
    <OfflineIndicator />
    <ChangelogDialog v-if="$session.isLoggedIn" />
  </FrappeUIProvider>
</template>

<script setup>
import { computed, defineAsyncComponent, nextTick, ref, shallowRef, watch } from 'vue'
import { loadRouteLocation, useRoute, useRouter } from 'vue-router'
import { FrappeUIProvider } from 'frappe-ui'
import { sessionUserInfo, settleUsersWithoutFetching, usersReady } from '@/data/users'
import { session } from '@/data/session'
import { useIsMobile } from '@/utils/useIsMobile'
import { useTheme } from '@/utils/useTheme'
import { useCursorStyle } from '@/utils/useCursorStyle'
import { showDialog as showNewTaskDialog } from './components/NewTaskDialog/state'
import SettingsDialog from './components/Settings/SettingsDialog.vue'
import OfflineIndicator from './components/OfflineIndicator.vue'
import ChangelogDialog from './components/Changelog/ChangelogDialog.vue'
import { settingsBackgroundPath } from './components/Settings'
import { isSettingsRoute } from './components/Settings/overlayHistory'
import { getHomeRoute } from '@/router'
import { isPublicVisitor } from '@/utils/publicAccess'

const isMobileViewport = useIsMobile()
const route = useRoute()
const router = useRouter()
useTheme()
useCursorStyle()
// The task dialog loads the first time it opens. Its date picker and combobox are
// large, and most sessions never open it. It stays mounted after that, so it can
// animate closed.
const NewTaskDialog = defineAsyncComponent(
  () => import('./components/NewTaskDialog/NewTaskDialog.vue'),
)
const taskDialogOpened = ref(false)
watch(showNewTaskDialog, (open) => {
  if (open) taskDialogOpened.value = true
})
const MobileLayout = defineAsyncComponent(() => import('./components/MobileLayout.vue'))
const DesktopLayout = defineAsyncComponent(() => import('./components/DesktopLayout.vue'))
const Layout = computed(() => {
  if (isMobileViewport.value) {
    return MobileLayout
  } else {
    return DesktopLayout
  }
})

// Someone reading a public space without signing in has no user list to load: the server
// refuses it, and the authors on the page are looked up by handle instead.
if (session.isLoggedIn) {
  sessionUserInfo.fetch()
} else {
  settleUsersWithoutFetching()
}

// Only desktop layers settings over a background page. On a phone the settings
// route renders its own page, so it is treated like any other route here.
const isSettingsOverlay = (r) => !isMobileViewport.value && isSettingsRoute(r)

// A resolved-but-never-navigated route still holds its lazy `() => import()`
// components unresolved, which <router-view :route> renders as "[object Promise]"
// (hit on a cold load / reload of a settings URL). loadRouteLocation() forces
// those imports to resolve before we hand the route to the view.
const isRouteLoaded = (target) =>
  target.matched.every((record) =>
    Object.values(record.components ?? {}).every((component) => typeof component !== 'function'),
  )

// On a /settings/* URL, render the page the dialog was opened over (or Home on a
// cold load) behind the overlay; otherwise render the current route normally.
//
// shallowRef (not ref): a route object holds its matched components, and deep
// reactivity would wrap those component definitions in a Proxy ("received a
// Component that was made into a reactive object" warning).
const displayedRoute = shallowRef(route)
watch(
  [() => route.fullPath, settingsBackgroundPath, isMobileViewport],
  () => {
    if (!isSettingsOverlay(route)) {
      displayedRoute.value = route
      return
    }
    const target = router.resolve(settingsBackgroundPath.value || getHomeRoute())
    // Point the view at the background page SYNCHRONOUSLY. `useRoute()` hands back one
    // live object whose properties are getters onto the router's current route, so
    // `displayedRoute` aliases it — yielding here (even for one microtask) lets the main
    // <router-view> render the /settings route first. Its only component is the no-op
    // RouteGuard, so the page behind the overlay is unmounted and then rebuilt a tick
    // later while the URL still says /settings. Pages that canonicalise their own URL on
    // mount then rewrite it off /settings and the dialog closes the frame it appeared.
    if (isRouteLoaded(target)) {
      displayedRoute.value = target
      return
    }
    // Cold load / reload on a /settings URL: no page is mounted yet, so there is nothing
    // to tear down and waiting for the lazy chunks is safe.
    loadRouteLocation(target).then(() => {
      // Closing the dialog nulls settingsBackgroundPath (router guard) a tick before
      // the URL leaves /settings, so this watcher can start resolving a background
      // page (falling back to Home) while still on the settings route. If the
      // overlay has since closed, the non-overlay branch already set the real route
      // — don't let this stale async result clobber it back to Home.
      if (!isSettingsOverlay(route)) return
      displayedRoute.value = target
    })
  },
  { immediate: true },
)

// Back-compat: ?settings=notifications deep links now redirect to the canonical
// settings URL.
watch(
  () => [route.query.settings, session.isLoggedIn, usersReady.value],
  async ([settings]) => {
    if (settings !== 'notifications' || !session.isLoggedIn || !usersReady.value) return

    await nextTick()
    router.replace({ name: 'SettingsTab', params: { tab: 'notifications' } })
  },
  { immediate: true },
)
</script>
