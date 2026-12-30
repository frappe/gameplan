/**
 * frappe-ui, with `useList`, `useDoc` and `useCall` given the offline defaults and `dialog`
 * refused offline. The app imports this as `frappe-ui` (see `offlineResources` in
 * vite.config.ts), so no caller names it.
 */
import { getCurrentScope, onScopeDispose, watch } from 'vue'
import { get } from 'idb-keyval'
import {
  dialog as frappeDialog,
  useCall as frappeUseCall,
  useDoc as frappeUseDoc,
  useList as frappeUseList,
} from 'frappe-ui'
import { isOnline, onReconnect } from '../online'
import { isNetworkError, refuseOffline } from './requests'
import { cacheFor } from './cache'

export * from 'frappe-ui'

type Offline<T> = T & { worksOffline?: boolean }
function guarded<T extends { onCancel?: () => void }>(open: (args: T) => unknown) {
  return ({ worksOffline, ...args }: Offline<T>) => {
    if (!worksOffline && refuseOffline()) return args.onCancel?.()
    open(args as T)
  }
}

export const dialog = {
  confirm: guarded(frappeDialog.confirm),
  danger: guarded(frappeDialog.danger),
}

interface Revalidatable {
  reload: () => unknown
  loading: boolean
  isFinished: boolean
  error: unknown
}

/**
 * Keeps what a component shows current across a lost connection:
 * - reloads `resource` on reconnect while the component is mounted. A shared store, made
 *   outside a component, reloads only if its own request failed offline;
 * - reloads it at once if it is a shared document that still holds a network failure from an
 *   earlier visit, since reconnecting never fires while the browser reports a connection.
 */
export function revalidateOnReconnect<T extends Revalidatable>(resource: T): T {
  const mounted = Boolean(getCurrentScope())
  const unregister = onReconnect(() => {
    // Never loaded (e.g. waiting on a name), or already refreshing.
    if (!resource.isFinished || resource.loading) return
    if (mounted || isNetworkError(resource.error)) resource.reload()
  })
  if (mounted) {
    onScopeDispose(unregister)
    if (hasSettled(resource) && failedWhileOnline(resource)) resource.reload()
  }
  return resource
}

const hasSettled = (resource: Revalidatable) => resource.isFinished && !resource.loading

const failedWhileOnline = (resource: Revalidatable) =>
  isOnline.value && isNetworkError(resource.error)

/**
 * Retries a request that failed on a working connection, such as a cold VPN tunnel or a
 * dropped connection, once per failure. A failure while offline is left to reconnecting. A
 * request that replaces the retry aborts it, which ends the wait below before the new one
 * settles, so that one gets its own retry.
 *
 * The flush is `sync` so that nothing waiting for the request to finish, such as the router's
 * guard, acts on a failure that is already being retried.
 */
function retryOnceWhileOnline(resource: Revalidatable) {
  let retrying = false
  watch(
    () => hasSettled(resource),
    async (settled) => {
      if (!settled || retrying || !failedWhileOnline(resource)) return
      retrying = true
      await resource.reload()
      retrying = false
    },
    { flush: 'sync' },
  )
}

/**
 * `use` with the offline defaults:
 * - `staleOnError`, which frappe-ui applies to network failures only, never to an error the
 *   server answers with, so a lost permission still clears the cached copy;
 * - `cacheLoaded`, resolving to the cached copy (or null) once the cache has been read;
 * - one retry of a load that fails while online, and revalidation on reconnect, except for
 *   `immediate: false` resources: those are actions or on-demand calls, and replaying one
 *   could repeat a write. A list that starts past its first row is skipped too: useList
 *   appends what a later page fetches, so a reload would show that page twice.
 */
function offlineAware<F extends (options: any) => any>(
  use: F,
  keyOf?: (cacheKey: unknown[]) => string,
): F {
  return ((options) => {
    const resource = use({ staleOnError: true, ...options })
    if (keyOf && options.cacheKey) {
      resource.cacheLoaded = get(keyOf([options.cacheKey].flat()))
        .then((stored) => (typeof stored === 'string' ? JSON.parse(stored) : null))
        .catch(() => null)
    }
    if (options.immediate === false || options.start) return resource
    retryOnceWhileOnline(resource)
    return revalidateOnReconnect(resource)
  }) as F
}

export const useList = offlineAware(frappeUseList, (key) => cacheFor().listKey(key))
export const useDoc = offlineAware(frappeUseDoc)
export const useCall = offlineAware(frappeUseCall, (key) => cacheFor().callKey(key))
