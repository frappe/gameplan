const OFFLINE = { offline: true, latency: 0, downloadThroughput: 0, uploadThroughput: 0 }
const ONLINE = { offline: false, latency: 0, downloadThroughput: -1, uploadThroughput: -1 }

declare global {
  namespace Cypress {
    interface Chainable {
      goOffline(): Chainable<void>
      goOnline(): Chainable<void>
    }
  }
}

function emulate(conditions: typeof OFFLINE) {
  return Cypress.automation('remote:debugger:protocol', {
    command: 'Network.emulateNetworkConditions',
    params: conditions,
  })
}

/**
 * `navigator.onLine` is what the app watches, and Chrome updates it from the emulation —
 * but not always before the next command runs, so the change is awaited rather than
 * assumed. The events are dispatched only if Chrome has not already fired them, which is
 * what `onLine` flipping tells us.
 */
function setOffline(offline: boolean) {
  cy.wrap(null, { log: false })
    .then(() => Cypress.automation('remote:debugger:protocol', { command: 'Network.enable' }))
    .then(() => emulate(offline ? OFFLINE : ONLINE))
  cy.window({ log: false }).its('navigator.onLine', { timeout: 10000 }).should('eq', !offline)
}

/**
 * Whether this spec has emulated offline since it last restored the network. Most specs
 * never go offline, so the hooks below skip the CDP round trips unless one did.
 */
let wentOffline = false

Cypress.Commands.add('goOffline', () => {
  wentOffline = true
  setOffline(true)
})
Cypress.Commands.add('goOnline', () => {
  setOffline(false)
  cy.then(() => {
    wentOffline = false
  })
})

// A test that ends or fails offline must not leave the next one, or the report, offline.
beforeEach(() => {
  if (wentOffline) cy.goOnline()
})
afterEach(() => {
  if (wentOffline) cy.goOnline()
})

export {}
