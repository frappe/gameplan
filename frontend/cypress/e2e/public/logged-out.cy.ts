import { resetData, type SeedIds } from '../../support/seed'

// Requires gameplan_public_access_enabled: 1 on the disposable test site.

const PERSONA_EMAILS = /[\w.+-]+@example\.com/
const CRAWLER = 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'

describe('Public spaces and visibility', () => {
  let ids: SeedIds

  beforeEach(() => {
    resetData('public_space').then((seeded) => {
      ids = seeded
    })
    cy.clearCookies()
  })

  function threadPath() {
    return `/g/community/${ids.community}/space/${ids.space}/discussion/${ids.discussion}/${ids.discussion_slug}`
  }

  it('browses public forums and threads logged out without emails, on desktop and mobile', () => {
    cy.intercept('GET', '**/gameplan.public_lists.comments*').as('comments')
    cy.intercept('GET', '**/gameplan.public_lists.polls*').as('polls')
    cy.intercept('GET', '**/method/thread_reactions*').as('reactions')
    cy.intercept('GET', '**/api/v2/document/GP%20Discussion/*').as('discussion')

    cy.visit('/g')
    cy.location('pathname').should('eq', '/g/discussions')
    cy.contains('Welcome to Open Source').should('be.visible')
    cy.contains('Members-only thread').should('not.exist')

    cy.visit(threadPath())
    cy.window().its('public_access_enabled').should('eq', true)
    cy.contains('h1', 'Welcome to Open Source').should('be.visible')
    cy.contains('Ask @Second Member anything.').should('be.visible')
    cy.contains('Glad to be here.').should('be.visible')
    cy.contains('Member').should('be.visible')
    cy.contains('Second Member').should('be.visible')
    cy.contains('button', '🎉').should('contain.text', '1').trigger('mouseenter')
    cy.get('[role="tooltip"]').should('not.exist')
    cy.contains('Ship it this week?').should('be.visible')
    cy.contains('100%').should('be.visible')
    cy.button('Log in to vote').should('be.visible')
    cy.contains('Log in to participate').scrollIntoView().should('be.visible')
    cy.contains('@Second Member').trigger('mouseenter')
    cy.contains('in the last 3 months').should('not.exist')
    cy.contains('Second Member').closest('a').should('not.exist')
    cy.get('[contenteditable="true"]').should('not.exist')

    // Rail and sidebar expose only public spaces and hide member-only controls.
    cy.get('button[aria-label="Account menu"]').should('not.exist')
    cy.get('button[aria-label="Open Source"]').should('be.visible')
    cy.get('button[aria-label="Search"]').should('be.visible')
    cy.contains('Notifications').should('not.exist')
    cy.contains('Drafts').should('not.exist')
    cy.get('.gameplan-desktop-shell').within(() => {
      cy.contains('Announcements').should('be.visible')
      cy.contains('Core Team').should('not.exist')
      cy.get('button[aria-label="New space"]').should('not.exist')
      cy.get('button[aria-label="Sort spaces"]').should('not.exist')
    })
    cy.get('button[aria-label="Gameplan menu"]').click()
    cy.get('[role="menuitem"]:visible').should('have.length', 1).and('contain.text', 'About')

    for (const alias of ['@discussion', '@comments', '@polls', '@reactions']) {
      cy.wait(alias).then(({ response }) => {
        expect(response?.statusCode).to.eq(200)
        expect(JSON.stringify(response?.body)).not.to.match(PERSONA_EMAILS)
      })
    }
    cy.document().its('documentElement.outerHTML').should('not.match', PERSONA_EMAILS)

    // Mobile visitor sees a single Log in link and only public spaces.
    cy.viewport(390, 844)
    cy.visit(`/g/community/${ids.community}/discussions`)
    cy.get('a:visible').filter(':contains("Log in")').should('have.length', 1)
    cy.get('header:visible button').contains('Discussions').click()
    cy.get('[role="dialog"]').within(() => {
      cy.contains('Announcements').should('be.visible')
      cy.contains('Unread').should('not.exist')
      cy.contains('Core Team').should('not.exist')
    })

    // Member-only routes redirect to login with return path.
    cy.visit('/g/people')
    cy.location('pathname').should('eq', '/login')
    cy.location('search').should('include', encodeURIComponent('/g/people'))
  })

  it('serves crawlers pre-rendered HTML and metadata while browsers get metadata only', () => {
    cy.intercept('GET', '**/assets/**/*.js', {
      body: '',
      headers: { 'content-type': 'text/javascript' },
    })
    cy.visit(threadPath())
    cy.get('[data-public-content]').should('not.exist')
    cy.get('meta[property="og:title"]').should('have.attr', 'content').and('include', 'Welcome')

    cy.intercept({ method: 'GET', pathname: /^\/g(\/|$)/ }, (req) => {
      req.headers['user-agent'] = CRAWLER
    })
    cy.visit(threadPath())
    cy.get('[data-public-content]').within(() => {
      cy.contains('h1', 'Welcome to Open Source').should('be.visible')
      cy.contains('Glad to be here.').should('be.visible')
      cy.contains('Ship it this week?').should('be.visible')
      cy.contains('a', 'Announcements').click()
    })
    cy.get('[data-public-content]').contains('a', 'Welcome to Open Source').should('be.visible')
    cy.get('link[rel="canonical"]')
      .should('have.attr', 'href')
      .and('include', `/space/${ids.space}/discussions`)
    cy.get('[data-public-content]').contains('a', 'All discussions').click()
    cy.get('[data-public-content] h1').should('have.text', 'All discussions')
  })

  it('lets a Gameplan Admin preview and change visibility while blocking unsafe transitions and non-admins', () => {
    cy.loginAs('admin')
    cy.intercept('POST', '**/get_visibility_change_impact').as('impact')
    cy.intercept('POST', '**/set_visibility').as('setVisibility')

    // Settings tier filters show matching counts for communities and spaces.
    cy.visit('/g/settings/communities')
    cy.contains('button[role="combobox"]', 'All (1)').click()
    cy.contains('[role="option"]', 'Public').should('not.exist')
    cy.contains('[role="option"]', 'General (1)').click()
    cy.iconButton('Open Source Community Options').click()
    cy.contains('[role="menuitem"]', 'Change visibility…').click()
    cy.get('[role="dialog"] [role="radio"]').should('have.length', 2)
    cy.contains('[role="radio"]', 'Members only').click()
    cy.contains('[role="dialog"]', 'Make this Space General or Members only first: Announcements.')
    cy.get('body').type('{esc}')

    cy.visit(`/g/settings/communities/${ids.community}/spaces`)
    cy.contains('button[role="combobox"]', 'All (3)').click()
    cy.contains('[role="option"]', 'Public (1)').click()
    cy.get('input[aria-label="Space title"]')
      .should('have.length', 1)
      .and('have.value', 'Announcements')

    // Publishing a General space shows impact and makes it readable logged out.
    cy.visit(`/g/community/${ids.community}/space/${ids.general_space}/discussions`)
    cy.selectDropdownOption('Space actions', 'Manage access…')
    cy.scope('dialog').find('button[aria-label="Change visibility"]').click()
    cy.scope('dialog').find('[role="radiogroup"] [role="radio"]').contains('Public').click()
    cy.wait('@impact').its('response.statusCode').should('eq', 200)
    cy.scope('dialog').should(
      'contain.text',
      'Anyone on the internet can read it without logging in, and search engines can list it.',
    )
    cy.scope('dialog').should('contain.text', '1 discussion and its replies becomes Public.')
    cy.contains('[role="dialog"] button:visible', 'Change visibility').click()
    cy.wait('@setVisibility').its('response.statusCode').should('eq', 200)

    cy.clearCookies()
    cy.visit(`/g/community/${ids.community}/space/${ids.general_space}/discussions`)
    cy.contains('a', 'Members-only thread').should('be.visible')

    // Community admin can open Manage access but cannot change visibility.
    cy.loginAs('member')
    cy.visit(`/g/community/${ids.community}/space/${ids.space}/discussions`)
    cy.selectDropdownOption('Space actions', 'Manage access…')
    cy.scope('dialog').should('contain.text', 'Space access')
    cy.scope('dialog').find('button[aria-label="Change visibility"]').should('not.exist')
  })
})
