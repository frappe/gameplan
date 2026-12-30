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

export const SERVER_UNREACHABLE_MESSAGE =
  "Couldn't reach the server. Check your connection and try again."

/** The copy every offline "can't load" state uses, so pages word it the same way. */
export function loadFailureCopy(what: string) {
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
