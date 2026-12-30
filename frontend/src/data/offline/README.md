# data/offline

These adapters isolate frappe-ui's cache contract. Components import `useList`, `useDoc`,
`useCall` and `dialog` through the `resources.ts` alias. Bulk downloads use `cacheFor(owner)`
to populate the same account-scoped entries, including thread-reaction call responses.

## Offline actions

No button is disabled for being offline. An action that needs the server says so with one
toast, "You're offline. Reconnect to do this.", at the first step: a button calls
`refuseOffline()`, and a confirm dialog is refused before it opens. What works on this device
goes ahead: discarding an edit, turning off offline saving, logging out. Typed text is kept as a draft. Fields that
save as you type (task, page, profile) are read-only instead, since typing there would be lost.

| File           | Job                                                                                                                                                   | Relies on                                                                                                   | Goes when frappe-ui has                                                         |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| `resources.ts` | Offline defaults: `staleOnError`, one retry of a load that fails while online, revalidation on reconnect, `cacheLoaded`, and `dialog` refused offline | `staleOnError` treats only non-`FrappeResponseError`s as network failures; `dialog` methods take `onCancel` | Retry and reconnect options, promise for cached copy, and offline dialog option |
| `requests.ts`  | Refuses `/api/` requests while offline, with one toast for a write the person asked for; `refuseOffline()` for actions to check first                 | frappe-ui fetches through `window.fetch`                                                                    | An offline check in its fetch layer                                             |
| `cache.ts`     | `cacheFor(user)`: the keys frappe-ui stores one user's lists, calls and documents under                                                               | The `useList:v2`, `useCall:v2` and `doc:v2:` key formats, under `ns:<user>:` (frappe-ui#1211)               | A public cache API                                                              |

## Two accounts never mix

The session cookie can change at any moment: a sign-in in another tab, `bench browse --sid`,
the dev user switcher. So code that writes to the cache in the background must not ask who is
signed in now.

- **Bind, don't look up.** A download builds every key through `cacheFor(owner)`, fixed when it
  starts. Nothing in it reads the cookie again.
- **Answers say whose they are.** Both download endpoints return `user`, and the client drops
  any answer for another account before storing it.
- **Clearing excludes writing.** A logout or user switch stops this tab's download, then clears
  under the lock downloads hold (`DOWNLOADS_LOCK` in `offline.ts`). The worker advances a
  persistent cache generation before clearing images and the shell. Its writes check that
  generation under the same lock as its clear, so a response from before the clear cannot land
  after it. Image batches carry the generation from before their download started.

Cleanup upgrades a worker that cannot acknowledge the clear before the app mounts.
The replacement must take control and acknowledge cleanup before an account switch succeeds.
If the upgrade or cleanup fails, the previous-user marker stays and the app remains blocked.
Media buckets have a separate guarded namespace, so late legacy writes are never read.
Each sync retries images from the discussions already stored on the device, without refetching unchanged bundles.

## Saving for offline

Downloads need no setup. A little after the app loads, `offlineDownloads.ts` saves the newest
discussions of the past month from the person's Spaces, then keeps them current on reconnect
and when the tab comes back into view. "Save for offline reading" in Settings turns this off
for one device and removes what was downloaded. Turned off, a sync still runs with a window
of 0, so visited discussions the person can no longer read are still removed.

Drafts share the same storage. When less than 50 MB is free, downloads stop for a day and
only refresh discussions already saved. If a write still fails for lack of space, the
downloads are deleted to make room for drafts.

Offline, Load more pages through the saved feed rows (`offlineFeedRows`) instead of the server,
then says older discussions need a connection.

A logout while offline clears the device at once and shows `PendingLogout.vue`. A marker in
localStorage finishes the server logout when the connection returns, or on the next load.

Downloaded discussions are checked for lost access on every sync. The remaining visited
discussions rotate through the rest of the index's 2,000-ID budget. Leaving the download window
alone does not remove a discussion the user can still read.

`frontend/cypress/e2e/offline/downloads.cy.ts` writes through `cache.ts` and reads back
through the app's own resources, so a frappe-ui upgrade that changes the key format fails CI
rather than breaking downloads quietly.

Gameplan pins frappe-ui 1.0.2, which includes the account-scoped cache contract from
frappe-ui#1211.

Connectivity and draft save helpers live in `../online.ts`, introduced with draft synchronization.
