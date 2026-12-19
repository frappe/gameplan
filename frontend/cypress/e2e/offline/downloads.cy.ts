import { cacheNamespace, secureOrigin } from '../../support/offline'
import { personas } from '../../support/personas'
import { resetData } from '../../support/seed'

// Saving for offline keeps the past month of discussions on the device, including ones this
// browser never opened, and Stop and remove takes away only what it downloaded.
//
// The sync itself — what each run asks for and stores, resuming an interrupted download,
// answers for another account, revoked access, discussions leaving the window — is unit-tested
// against the real code in tests/offline-sync.test.mjs.

const INDEX = '**/api/**/gameplan.offline_downloads.get_offline_index'

describe('Saving for offline', () => {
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
    // Downloads also start by themselves shortly after load, so listen before any page opens.
    cy.intercept('POST', INDEX).as('index')
  })

  afterEach(() => cy.goOnline())

  /** A cy.visit offline needs the service worker, which registers only on a secure origin. */
  const requireWorker = () => {
    if (!secureOrigin()) {
      throw new Error(
        `A service worker cannot register on ${Cypress.config('baseUrl')}. Serve the site on localhost.`,
      )
    }
  }

  /** The Offline section of Settings › Preferences, below the fold of the dialog. */
  const openOfflineSettings = () => {
    cy.visit('/g/settings/preferences')
    cy.contains('Save for offline reading', { timeout: 20000 })
      .scrollIntoView()
      .should('be.visible')
  }
  const control = (label: string) => cy.contains('button', label).scrollIntoView()
  const saveSwitch = () =>
    cy
      .contains('Save for offline reading')
      .closest('div:has([role="switch"])')
      .find('[role="switch"]')
      .scrollIntoView()
  const feed = () => `/g/community/${community}/space/${space}/discussions`
  const docKey = (name: string) =>
    `${cacheNamespace(personas.member.email)}doc:v2:GP Discussion/${name}`

  it('reads an unvisited discussion offline, and removes only what it downloaded', () => {
    requireWorker()

    cy.request({
      method: 'POST',
      url: '/api/v2/document/GP%20Comment',
      body: {
        reference_doctype: 'GP Discussion',
        reference_name: discussion,
        content: '<p>Downloaded reply</p>',
      },
    })
    cy.request('POST', '/api/v2/document/GP%20Discussion', {
      title: 'Browsed thread',
      project: space,
      content: '<p>Opened while online</p>',
    })
      .its('body.data.name')
      .as('browsed')

    // Opened online, so it is the browser's own copy and stays when the downloads go.
    cy.visit(feed())
    cy.contains('a', 'Browsed thread').click()
    cy.contains('h1', 'Browsed thread').should('be.visible')

    openOfflineSettings()
    control('Sync now').click()
    cy.wait('@index')
    cy.contains('2 discussions saved', { timeout: 60000 }).should('be.visible')
    control('Sync now').should('be.enabled')

    // Welcome thread was never opened in this browser, and still reads offline with its replies.
    cy.visit(feed())
    cy.contains('a', 'Welcome thread').should('be.visible')
    cy.goOffline()
    cy.contains('a', 'Welcome thread').click()
    cy.contains('h1', 'Welcome thread').should('be.visible')
    cy.contains('Downloaded reply').should('be.visible')
    cy.go('back')
    cy.goOnline()

    openOfflineSettings()
    saveSwitch().click()
    cy.button('Stop and remove').click()
    cy.contains('Only discussions you open are kept').should('be.visible')
    cy.get<string>('@browsed').then((browsed) => {
      cy.idbKeys().should((keys) => {
        expect(keys, 'the downloaded discussion').to.not.include(docKey(discussion))
        expect(keys, 'the discussion opened while online').to.include(docKey(browsed))
        expect(keys, 'the record of what was downloaded').to.not.include(
          'gameplan:offline-downloads',
        )
      })
    })

    cy.goOffline()
    cy.visit(feed())
    cy.contains('a', 'Browsed thread').click()
    cy.contains('h1', 'Browsed thread').should('be.visible')
  })
})
