// How the shell routes a member around communities:
// - `/` and `/home` resolve to a canonical `/community/:communityId/discussions`, or to
//   All Discussions when that preference is on.
// - The rail switches communities, and a deliberate switch is remembered across visits;
//   following a deep link into another community is not a switch.
// - Links from the sidebar, the breadcrumbs and Bookmarks open canonical scoped routes,
//   while `/bookmarks` itself stays a global page without the community sidebar.
//
// The remembered community lives in localStorage, so this spec never calls
// `cy.clearLocalStorage()` mid-test: surviving a `cy.visit` is the thing under test.
import { resetData } from '../../support/seed'

describe('Shell navigation across communities', () => {
  let alpha: string
  let beta: string

  beforeEach(() => {
    resetData('two_communities', 'member').then(({ communities = [] }) => {
      ;[alpha, beta] = communities
    })
  })

  // The rail lists each community as a direct button; its aria-label is the community
  // title, suffixed with an unread count when unread posts exist. `two_communities` seeds
  // no discussions, so the plain title always matches.
  function switchCommunity(title: string) {
    cy.get(`button[aria-label="${title}"]:visible`).first().click()
  }

  it('routes home to a community, switches from the rail, and remembers the choice', () => {
    cy.visit('/g')
    cy.url().should('match', /\/community\/[^/]+\/discussions/)
    cy.contains('button:visible', 'All discussions').should('be.visible')
    cy.contains('button:visible', 'Unread').should('be.visible')
    cy.contains('button:visible', 'Participating').should('be.visible')

    cy.visit(`/g/community/${alpha}/discussions`)
    cy.contains('a', 'Alpha Space').should('be.visible')
    switchCommunity('Beta')
    cy.url().should('include', `/community/${beta}/discussions`)
    cy.contains('a', 'Beta Space').should('be.visible')

    // A deliberate switch persists, so a fresh `/g` or `/home` reopens the chosen community.
    cy.visit('/g')
    cy.url().should('include', `/community/${beta}/discussions`)
    cy.visit('/g/home')
    cy.url().should('include', `/community/${beta}/discussions`)

    // A deep link into the other community (a shared or notification link) does not.
    cy.visit(`/g/community/${alpha}/discussions`)
    cy.url().should('include', `/community/${alpha}/discussions`)
    cy.visit('/g')
    cy.url().should('include', `/community/${beta}/discussions`)

    // Bookmarks is global: no community in its URL, and no community sidebar beside it.
    cy.visit('/g/bookmarks')
    cy.url().should('include', '/bookmarks').and('not.include', '/community/')
    cy.contains('a', 'Beta Space').should('not.exist')

    // With All Discussions turned on, home is the cross-community feed instead.
    const turnOnAllDiscussions = {
      onBeforeLoad(win: Window) {
        win.localStorage.setItem('gameplan:showAllDiscussions', 'true')
      },
    }
    cy.visit('/g', turnOnAllDiscussions)
    cy.location('pathname').should('eq', '/g/discussions')
    cy.visit('/g/home', turnOnAllDiscussions)
    cy.location('pathname').should('eq', '/g/discussions')
  })
})

describe('Shell links to scoped routes', () => {
  let community: string
  let space: string
  let discussion: string

  beforeEach(() => {
    resetData('space_with_discussion', 'member').then((ids) => {
      community = String(ids.community)
      space = String(ids.space)
      discussion = String(ids.discussion)
      // A bookmark is per-user: create it as the persona who will read it.
      cy.request('POST', `/api/v2/document/GP Discussion/${discussion}/method/add_bookmark`)
    })
  })

  it('opens spaces, breadcrumbs and bookmarks on canonical scoped routes', () => {
    // The community sidebar links each space to its scoped route.
    cy.visit(`/g/community/${community}/discussions`)
    cy.contains('a', 'Engineering').click()
    cy.url().should('include', `/community/${community}/space/${space}`)

    // The breadcrumb root is the space itself, never the old global /spaces page.
    cy.get('.space-breadcrumbs')
      .contains('a', 'Engineering')
      .should('have.attr', 'href')
      .and('include', `/community/${community}/space/${space}`)
      .and('not.include', '/spaces')

    cy.visit('/g/bookmarks')
    cy.contains('Welcome thread').click()
    cy.url()
      .should('include', `/community/${community}/`)
      .and('include', `/discussion/${discussion}`)
  })
})
