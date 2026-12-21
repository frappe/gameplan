/**
 * frappe-ui, with `useList`, `useDoc` and `useCall` given the offline defaults and `dialog`
 * refused offline. The app imports this as `frappe-ui` (see `offlineResources` in
 * vite.config.ts), so no caller names it.
 */
import { getCurrentScope, onScopeDispose } from 'vue'
import { get } from 'idb-keyval'
import {
  dialog as frappeDialog,
  useCall as frappeUseCall,
  useDoc as frappeUseDoc,
  useList as frappeUseList,
} from 'frappe-ui'
import { onReconnect } from '../online'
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

/** Reloads `resource` on reconnect while the component using it is mounted. A shared store,
 *  made outside a component, reloads only if its own request failed offline. */
export function revalidateOnReconnect<T extends Revalidatable>(resource: T): T {
  const mounted = Boolean(getCurrentScope())
  const unregister = onReconnect(() => {
    // Never loaded (e.g. waiting on a name), or already refreshing.
    if (!resource.isFinished || resource.loading) return
    if (mounted || isNetworkError(resource.error)) resource.reload()
  })
  if (mounted) onScopeDispose(unregister)
  return resource
}

/**
 * `use` with the offline defaults:
 * - `staleOnError`, which frappe-ui applies to network failures only, never to an error the
 *   server answers with, so a lost permission still clears the cached copy;
 * - `cacheLoaded`, resolving to the cached copy (or null) once the cache has been read;
 * - revalidation on reconnect, except for `immediate: false` resources: those are actions or
 *   on-demand calls, and replaying one could repeat a write. A list that starts past its
 *   first row is skipped too: useList appends what a later page fetches, so a reload would
 *   show that page twice.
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
    return options.immediate === false || options.start ? resource : revalidateOnReconnect(resource)
  }) as F
}

export const useList = offlineAware(frappeUseList, (key) => cacheFor().listKey(key))
export const useDoc = offlineAware(frappeUseDoc)
export const useCall = offlineAware(frappeUseCall, (key) => cacheFor().callKey(key))
