import { CACHE_PREFIX, secureOrigin } from '../../support/offline'
import { personas } from '../../support/personas'
import { resetData } from '../../support/seed'

// Offline, a member can read what they opened while online, is told plainly what they cannot
// open or do, and catches up on their own once the connection returns. With a service worker,
// a reload offline still opens the app, and a new build offers a refresh.
//
// What offline downloads store and remove is unit-tested in tests/offline-sync.test.mjs, the
// worker's caching in tests/offline-worker.test.mjs, and refused-offline drafts in
// tests/draft-store.test.mjs.

const OFFLINE_ACTION = "You're offline. Reconnect to do this."
const railMark = () => cy.get('[data-slot="sidebar-rail-item"][aria-label="You\'re offline"]')

/** A worker registers only on a secure origin: over http, localhost or a loopback address. */
function requireWorker() {
  if (!secureOrigin()) {
    throw new Error(
      `A service worker cannot register on ${Cypress.config('baseUrl')}. Serve the site on ` +
        `localhost and set GAMEPLAN_SITE=<site>, as .github/workflows/ui-test.yml does.`,
    )
  }
  return cy.window({ timeout: 40000 }).should((win) => {
    expect(win.navigator.serviceWorker.controller, 'a worker controls the page').to.exist
  })
}

describe('Browsing and writing offline', () => {
  let community: string
  let space: string
  let discussion: string

  beforeEach(() => {
    resetData('space_with_discussion').then((ids) => {
      community = String(ids.community)
      space = String(ids.space)
      discussion = String(ids.discussion)
    })
    cy.loginAs('member')
  })

  afterEach(() => cy.goOnline())

  it('reads what was opened, refuses writes, and catches up on reconnect', () => {
    cy.intercept('POST', '**/api/v2/document/GP%20Comment').as('postComment')

    // Opened online: a profile, a Space's feed and one of its discussions.
    cy.visit('/g/people')
    cy.contains(personas.secondMember.displayName, { timeout: 20000 }).click()
    cy.button('Profile').should('be.visible')
    cy.then(() => cy.visit(`/g/community/${community}/space/${space}/discussions`))
    cy.contains('a', 'Welcome thread').click()
    cy.contains('h1', 'Welcome thread').should('be.visible')

    cy.goOffline()
    railMark().should('be.visible')

    // A profile opened online reads again; one never opened says so, with a way to retry.
    cy.iconButton('People').click()
    cy.contains(personas.secondMember.displayName).click()
    cy.button('Profile').should('be.visible')
    cy.contains(/can't load .* while offline/i).should('not.exist')
    cy.go('back')
    cy.contains(personas.outsider.displayName).click()
    cy.contains(/can't load .* while offline/i).should('be.visible')
    cy.button('Retry').should('be.visible')

    // The discussion opened online reads again from its Space.
    cy.iconButton('Acme').click()
    cy.contains('a:visible', 'Engineering').first().click()
    cy.contains('a', 'Welcome thread').click()
    cy.contains('h1', 'Welcome thread').should('be.visible')

    // A reply is refused, and what was typed stays.
    cy.button('Add a comment').click()
    cy.get('.ProseMirror').last().click().type('written while the connection was gone')
    cy.button('Submit').click()
    cy.contains(OFFLINE_ACTION).should('be.visible')
    cy.get('@postComment.all').should('have.length', 0)
    cy.get('.ProseMirror').last().should('contain.text', 'written while the connection was gone')

    // The member replies from another device meantime. cy.request, because the browser is
    // offline for Cypress too, and cy.task needs a request from the browser.
    cy.window()
      .its('csrf_token')
      .then((token) =>
        cy.request({
          method: 'POST',
          url: '/api/v2/document/GP%20Comment',
          headers: { 'X-Frappe-CSRF-Token': token },
          body: {
            reference_doctype: 'GP Discussion',
            reference_name: discussion,
            content: '<p>posted while the reader was offline</p>',
          },
        }),
      )
    cy.contains('posted while the reader was offline').should('not.exist')

    // Back online: the mark clears and the timeline reloads itself, with no reload.
    cy.intercept('GET', '**/api/v2/document/GP%20Comment?*').as('comments')
    cy.goOnline()
    railMark().should('not.exist')
    cy.wait('@comments')
    cy.contains('posted while the reader was offline', { timeout: 30000 }).should('be.visible')
    cy.get('.ProseMirror').last().should('contain.text', 'written while the connection was gone')
    cy.button('Submit').click()
    cy.wait('@postComment').its('response.statusCode').should('eq', 200)
    cy.contains('written while the connection was gone').should('be.visible')
  })

  it('opens the app from the worker when reloaded offline, and says what it cannot show', () => {
    // The browser fetches the worker script in the background, across logins, so a response
    // carrying a session cookie could put the previous user back.
    cy.request('/gameplan-sw.js').its('headers').should('not.have.property', 'set-cookie')

    cy.then(() => cy.visit(`/g/community/${community}/space/${space}/discussions`))
    cy.contains('a', 'Welcome thread').should('be.visible')
    requireWorker()
    cy.cacheNames().should((names) => {
      expect(names.filter((name) => name.startsWith(CACHE_PREFIX))).to.not.be.empty
    })

    cy.goOffline()
    cy.reload()
    cy.get('#app', { timeout: 40000 }).should('exist')
    railMark().should('be.visible')
    cy.contains('a', 'Welcome thread').should('be.visible')

    // A page of this Space that was never opened has nothing to show, and says so.
    cy.then(() =>
      cy.visit(`/g/community/${community}/space/${space}/pages`, { failOnStatusCode: false }),
    )
    cy.contains(/can't load .* while offline/i).should('be.visible')
    cy.button('Retry').should('be.visible')
  })

  it('offers a refresh when a new build is waiting', () => {
    // A new deploy is a byte-different worker script at the same URL, which the browser
    // installs and parks in `waiting`: the state the page's update watcher looks for.
    cy.intercept('GET', '/gameplan-sw.js', (req) => {
      req.continue((res) => {
        res.body = `${res.body}\n// forced update ${Date.now()}\n`
      })
    })
    cy.visit('/g')
    requireWorker()
    cy.window()
      .then((win) => win.navigator.serviceWorker.getRegistration('/g'))
      .then((registration) => registration!.update())

    cy.contains('A new version of Gameplan is available', { timeout: 40000 }).should('be.visible')
    cy.button('Refresh').should('be.visible')
  })
})
