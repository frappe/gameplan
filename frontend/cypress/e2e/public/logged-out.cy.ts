// A logged-out visitor reads a public forum: the community, its public space, a thread
// and search, on a desktop and on a phone. What the server serves to crawlers, the sitemap
// and the 404s for private content are covered by the backend `test_public_*.py` suites.
//
// Requires gameplan_public_access_enabled: 1 on the disposable test site.
import { resetData, type SeedIds } from '../../support/seed'

const PERSONA_EMAILS = /[\w.+-]+@example\.com/

describe('Public spaces, logged out', () => {
  let ids: SeedIds

  beforeEach(() => {
    resetData('public_space').then((seeded) => {
      ids = seeded
    })
    // Search reads the index, which the seed does not build.
    cy.request('POST', '/api/method/gameplan.ui_test_helpers.rebuild_search_index')
    // resetData signs in as Administrator; a logged-out visitor has no session at all.
    cy.clearCookies()
  })

  function threadPath() {
    return `/g/community/${ids.community}/space/${ids.space}/discussion/${ids.discussion}/${ids.discussion_slug}`
  }

  it('browses the forum, reads a thread and searches it on a desktop', () => {
    let directoryRequests = 0
    cy.intercept('**/gameplan.api.get_user_info*', () => {
      directoryRequests++
    })

    // The forum opens on All discussions, and only public content is in it.
    cy.visit('/g')
    cy.location('pathname').should('eq', '/g/discussions')
    cy.contains('Welcome to Open Source').should('be.visible')
    cy.contains('Members-only thread').should('not.exist')

    // A visitor has no account to open; the shell offers Log in and hides member tools.
    cy.get('button[aria-label="Account menu"]').should('not.exist')
    cy.button('Log in').first().should('be.visible')
    cy.get('button[aria-label="Open Source"]').should('be.visible')
    cy.get('button[aria-label="Search"]').should('be.visible')
    cy.contains('Notifications').should('not.exist')
    cy.contains('Drafts').should('not.exist')
    cy.get('button[aria-label="Gameplan menu"]').click()
    cy.get('[role="menuitem"]:visible').should('have.length', 1).and('contain.text', 'About')
    cy.get('body').type('{esc}')
    cy.get('[role="menu"]').should('not.exist')

    // The community sidebar lists the public space and nothing a visitor cannot open.
    cy.visit(`/g/community/${ids.community}/discussions`)
    cy.get('.gameplan-desktop-shell').within(() => {
      cy.contains('Open Source').should('be.visible')
      cy.contains('Announcements').should('be.visible')
      cy.contains('General').should('not.exist')
      cy.contains('Core Team').should('not.exist')
      cy.get('button[aria-label="New space"]').should('not.exist')
      cy.get('button[aria-label="Sort spaces"]').should('not.exist')
    })
    cy.scope('sidebar').contains('a', 'Announcements').click()
    cy.location('pathname').should('include', `/space/${ids.space}`)
    cy.contains('a', 'Welcome to Open Source').click()
    cy.location('pathname').should('include', `/discussion/${ids.discussion}`)
    cy.contains('Glad to be here.').should('be.visible')
    cy.then(() => expect(directoryRequests, 'member-directory requests').to.eq(0))

    // A fresh load of the thread: authors by name, and no email reaches the browser.
    cy.intercept('GET', '**/gameplan.public_lists.comments*').as('comments')
    cy.intercept('GET', '**/gameplan.public_lists.polls*').as('polls')
    cy.intercept('GET', '**/method/thread_reactions*').as('reactions')
    cy.intercept('GET', '**/api/v2/document/GP%20Discussion/*').as('discussion')
    cy.visit(threadPath())
    cy.window().its('public_access_enabled').should('eq', true)
    cy.contains('h1', 'Welcome to Open Source').should('be.visible')
    cy.contains('Ask @Second Member anything.').should('be.visible')
    cy.contains('Glad to be here.').should('be.visible')
    cy.contains('Second Member').should('be.visible')
    cy.contains('Second Member').closest('a').should('not.exist')
    cy.contains('button', '🎉').should('contain.text', '1')
    cy.contains('Ship it this week?').should('be.visible')
    cy.contains('100%').should('be.visible')
    cy.button('Log in to vote').should('be.visible')
    cy.contains('Log in to participate').scrollIntoView().should('be.visible')
    cy.get('[contenteditable="true"]').should('not.exist')
    for (const alias of ['@discussion', '@comments', '@polls', '@reactions']) {
      cy.wait(alias).then(({ response }) => {
        expect(response?.statusCode).to.eq(200)
        expect(JSON.stringify(response?.body)).not.to.match(PERSONA_EMAILS)
      })
    }
    cy.document().its('documentElement.outerHTML').should('not.match', PERSONA_EMAILS)

    // Logging in comes back to the thread.
    cy.button('Log in').first().click()
    cy.location('pathname').should('eq', '/login')
    cy.location('search').should('include', encodeURIComponent(threadPath()))

    // Search reuses the member page, with only public types and no author filter.
    cy.intercept('GET', '**/gameplan.api.search_sqlite*').as('search')
    cy.visit('/g/search?q=Welcome')
    cy.wait('@search').then(({ response }) => {
      expect(response?.statusCode).to.eq(200)
      expect(response?.body.data.results).to.have.length(1)
      expect(JSON.stringify(response?.body)).not.to.match(PERSONA_EMAILS)
    })
    cy.contains('button', 'Author').should('not.exist')
    cy.contains('button', 'Tags').should('not.exist')
    cy.contains('button', 'Type').click()
    cy.contains('[role="option"]', 'Discussion').should('be.visible')
    cy.contains('[role="option"]', 'Task').should('not.exist')
    cy.contains('[role="option"]', 'Page').should('not.exist')
    cy.get('body').type('{esc}')
    cy.contains('a', 'Welcome to Open Source').click()
    cy.location('pathname').should('include', `/discussion/${ids.discussion}`)

    // Member pages still ask for a login.
    cy.visit('/g/people')
    cy.location('pathname').should('eq', '/login')
    cy.location('search').should('include', encodeURIComponent('/g/people'))
  })

  it('browses public spaces and finds a reply on a phone', () => {
    cy.viewport(390, 844)
    cy.visit(`/g/community/${ids.community}/discussions`)
    cy.get('header:visible').contains('a', 'Log in').should('have.attr', 'target', '_self')
    // The header's Log in is the only one: the tab bar does not repeat it.
    cy.get('a:visible').filter(':contains("Log in")').should('have.length', 1)

    cy.get('header:visible button').contains('Discussions').click()
    cy.get('[role="dialog"]').within(() => {
      cy.contains('Announcements').should('be.visible')
      cy.contains('Unread').should('not.exist')
      cy.contains('Participating').should('not.exist')
      cy.contains('Core Team').should('not.exist')
      cy.contains('Announcements').click()
    })
    cy.location('pathname').should('include', `/space/${ids.space}`)
    cy.get('header:visible button').contains('Announcements').click()
    cy.get('[role="dialog"]').contains('All discussions').should('be.visible')
    cy.get('body').type('{esc}')
    cy.get('[role="dialog"]').should('not.exist')

    cy.get('header:visible [aria-label="Search"]').click()
    cy.location('pathname').should('eq', '/g/search')
    cy.get('header:visible').button('Log in').should('be.visible')
    cy.get('input[aria-label="Search"]').type('Glad{enter}')
    cy.contains('a', 'Glad to be here.').should('be.visible').click()
    cy.location('pathname').should('include', `/discussion/${ids.discussion}`)
    cy.location('search').should('include', 'comment=')
    cy.contains('Log in to participate').scrollIntoView().should('be.visible')
  })
})
