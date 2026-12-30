import { computed, toValue, type MaybeRefOrGetter } from 'vue'
import { isNetworkError } from '@/data/offline/requests'
import { isOnline } from './online'

interface LoadableResource {
  loading: boolean
  error: unknown
  isFinished?: boolean
  data?: unknown
  doc?: unknown
}

/** A failure caused by being offline rather than by the server. */
export function isOfflineError(error: unknown) {
  return !isOnline.value || isNetworkError(error)
}

/**
 * The copy every "can't load" state uses, so pages word it the same way. A request can fail
 * before it reaches the server while the browser still reports a connection (a VPN, a proxy, a
 * dropped connection), so "offline" is said only when the browser says so.
 */
export function loadFailureCopy(what: string) {
  if (isOnline.value) {
    return {
      title: `Couldn't load ${what}`,
      message: "The server couldn't be reached. Check your connection and try again.",
    }
  }
  return {
    title: `Can't load ${what} while offline`,
    message: "It isn't saved on this device yet. Reconnect to load it.",
  }
}

/**
 * A fetch that failed offline with nothing cached to show in its place. Without this the
 * page renders as empty, which reads as "there's nothing here". A server error keeps the
 * page's own handling.
 */
export function useLoadFailure(
  resource: MaybeRefOrGetter<LoadableResource | null | undefined>,
  what: string,
) {
  return computed(() => {
    const r = toValue(resource)
    if (!r || r.loading || !r.error || r.isFinished === false) return null
    if (('doc' in r ? r.doc : r.data) != null || !isOfflineError(r.error)) return null
    return loadFailureCopy(what)
  })
}
