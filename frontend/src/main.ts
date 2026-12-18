import { createApp } from 'vue'
import {
  Button,
  TextInput,
  ErrorMessage,
  Dialog,
  Badge,
  frappeRequest,
  setConfig,
  useCall,
} from 'frappe-ui'
import router, { prefetchPages } from './router'
import App from './App.vue'
import './index.css'
import { getPlatform } from './utils'
import { useUser, users } from './data/users'
import { finishPendingLogout, isSessionUser, LOGGED_OUT_OFFLINE, session } from './data/session'
import { initSocket } from './socket'
import { installErrorReporting } from './utils/errorReporting'
import { clearCachesOnUserSwitch, setupOfflineSupport } from './offline'
import { setupOfflineDownloads } from './data/offlineDownloads'
import CleanupFailure from './components/CleanupFailure.vue'
import PendingLogout from './components/PendingLogout.vue'

// Not FormControl: it imports every input frappe-ui has (date, time, combobox,
// multi-select), so registering it here put all of them in the first download.
let globalComponents = {
  Button,
  TextInput,
  ErrorMessage,
  Dialog,
  Badge,
}
let app = createApp(App)
app.use(router)
router.isReady().then(prefetchPages)
// Installed before anything else runs, so an error thrown during setup is reported too.
installErrorReporting(app, router)
for (let [key, component] of Object.entries(globalComponents)) {
  app.component(key, component)
}

app.config.globalProperties.$log = console.log.bind(console)
app.config.globalProperties.$user = useUser
app.config.globalProperties.$users = users
app.config.globalProperties.$session = session
app.config.globalProperties.$readOnlyMode = window.read_only_mode
app.config.globalProperties.$platform = getPlatform()
app.config.globalProperties.$isSessionUser = isSessionUser

if (import.meta.env.DEV) {
  useCall<Record<string, unknown>>({
    url: '/api/v2/method/gameplan.www.g.get_context_for_dev',
    method: 'POST',
    onSuccess(values) {
      Object.assign(window, values)
      setupApp()
    },
  })
} else {
  setupApp()
}

// Runs once boot values are on `window` (inline script in prod, the dev
// context call above in dev) so frappe-ui gets its full config in one place.
function setupApp() {
  setConfig('resourceFetcher', frappeRequest)
  setConfig('defaultListUrl', 'gameplan.extends.client.get_list')
  setConfig('systemTimezone', window.system_timezone || null)
  // frappe-ui reads the browser timezone through Intl on every dayjsLocal() call when
  // this is unset. A long list formats several timestamps per row, so resolve it once.
  setConfig('localTimezone', Intl.DateTimeFormat().resolvedOptions().timeZone)
  setConfig('maxFileSize', window.max_file_size ? Number(window.max_file_size) : null)
  // A proxy in front of the site can refuse a large request before Frappe sees it, so a
  // long video never uploads. Send files over 10 MB in 10 MB pieces, one request each.
  setConfig('uploadChunkSize', 10 * 1024 * 1024)
  // A switched user's data goes before the first component can read it. If it could not be
  // cleared, this browser still holds the previous account's content, so nothing is shown.
  // A logout that began offline finishes before anything of the account shows.
  finishPendingLogout().then((pending) => {
    if (pending) return showPendingLogout()
    clearCachesOnUserSwitch().then((safe) => (safe ? mountApp() : showCleanupFailure()))
  })
}

/** Shown while a logout begun offline waits for the server. It reloads once it can reach it. */
function showPendingLogout() {
  if (!document.getElementById('app')) return
  createApp(PendingLogout).mount('#app')
}

// The account's data is gone from storage; unmounting drops what is still in memory.
window.addEventListener(LOGGED_OUT_OFFLINE, () => {
  app.unmount()
  showPendingLogout()
})

/**
 * Isolated recovery UI using Frappe UI, because the main app must not mount: another account's
 * discussions are still in this browser's storage, and every list would be free to read them.
 */
function showCleanupFailure() {
  if (!document.getElementById('app')) return
  createApp(CleanupFailure).mount('#app')
}

function mountApp() {
  app.mount('#app')
  setupOfflineSupport()
  if (session.isLoggedIn) setupOfflineDownloads()
  // The first page draws without the realtime connection, so its code downloads after.
  router.isReady().then(connectSocket)
}

// If socket.io's code fails to download (the signal drops right after the first page),
// try again on the next page change or when the browser is back online. Without this,
// live updates would stay off until a reload.
function connectSocket() {
  initSocket().catch((error) => {
    console.warn('Realtime connection failed to load, will retry', error)
    const retry = () => {
      stopOnNavigate()
      window.removeEventListener('online', retry)
      connectSocket()
    }
    const stopOnNavigate = router.afterEach(retry)
    window.addEventListener('online', retry)
  })
}

if (import.meta.env.DEV) {
  Object.assign(window, {
    $user: useUser,
    $users: users,
    $session: session,
    $frappeRequest: frappeRequest,
    $router: router,
  })
}
