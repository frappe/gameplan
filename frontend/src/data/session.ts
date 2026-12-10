import { computed, MaybeRef, reactive, ref } from 'vue'
import { useCall } from 'frappe-ui'
import { users } from './users'
import router from '@/router'
import { clearOfflineCaches, guardAgainstUserSwitch } from '@/offline'
import { sessionUserFromCookie } from '@/utils/sessionCookie'
import { isOnline } from './online'

interface LoginResponse {
  user: string
  default_route?: string
}

interface LoginParams {
  usr: MaybeRef<string>
  pwd: MaybeRef<string>
}

type LogoutResponse = void

export let sessionUser = ref<string | null>(sessionUserFromCookie())

export let session = reactive({
  login: useCall<LoginResponse, LoginParams>({
    url: '/api/v2/method/login',
    immediate: false,
    async onSuccess(data) {
      users.reload()
      sessionUser.value = sessionUserFromCookie()
      session.login.reset()
      // User-scoped cache keys are fixed when the modules load, so a different user needs a
      // full reload. Awaited so the reload can't cut the previous user's cache clear short.
      if ((await guardAgainstUserSwitch(sessionUser.value)).switched) {
        window.location.href = data.default_route || '/'
      } else {
        router.replace(data.default_route || '/')
      }
    },
  }),
  logout: useCall<LogoutResponse>({
    url: '/api/v2/method/logout',
    method: 'POST',
    immediate: false,
    async onSuccess() {
      sessionUser.value = sessionUserFromCookie()
      // Leave nothing cached for whoever uses this browser next. Awaited so the redirect
      // can't cut the clear short.
      await clearOfflineCaches()
      pendingLogout.remove()
      window.location.href = '/login'
    },
  }),
  user: sessionUser,
  isLoggedIn: computed(() => sessionUser.value != null),
})

/** The account whose logout began offline and still has to reach the server. */
const PENDING_LOGOUT_KEY = 'gameplan:pending-logout'
const pendingLogout = {
  get: () => {
    try {
      return localStorage.getItem(PENDING_LOGOUT_KEY)
    } catch {
      return null
    }
  },
  set: (user: string) => {
    try {
      localStorage.setItem(PENDING_LOGOUT_KEY, user)
    } catch {
      // Storage blocked: the copy on this device still goes, the server session stays.
    }
  },
  remove: () => {
    try {
      localStorage.removeItem(PENDING_LOGOUT_KEY)
    } catch {
      // Nothing was stored.
    }
  },
}

/**
 * Logs out. Offline, the server cannot end the session yet, so this device's copy of the
 * account goes at once, and the next load with a connection finishes the logout
 * (`finishPendingLogout`). On a shared computer, the next person finds nothing to read.
 */
export async function logOut() {
  if (isOnline.value) return session.logout.submit()
  if (session.user) pendingLogout.set(session.user)
  await clearOfflineCaches()
  // Offline, the login page cannot load, so the app swaps itself for PendingLogout (main.ts).
  window.dispatchEvent(new Event(LOGGED_OUT_OFFLINE))
}

/** Sent when a logout begins offline, for main.ts to unmount the app. */
export const LOGGED_OUT_OFFLINE = 'gameplan:logged-out-offline'

/**
 * Finishes a logout that began offline. Resolves to whether one is pending: then the app must
 * not mount, since the person asked to be signed out.
 */
export async function finishPendingLogout(): Promise<boolean> {
  const user = pendingLogout.get()
  if (!user) return false
  // Signed out since, or someone else signed in: nothing left to finish.
  if (user !== sessionUserFromCookie()) {
    pendingLogout.remove()
    return false
  }
  // Redirects to the login page once the server agrees.
  session.logout.submit().catch(() => {})
  return true
}

export function isSessionUser(user: string) {
  return session.user === user
}
