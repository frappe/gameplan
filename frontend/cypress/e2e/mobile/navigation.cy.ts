// Getting around on a phone: the mobile home lists communities, the header title opens a
// sheet of the community's feeds and spaces, and the bottom nav holds the global tabs.
// On a Space or a discussion, the header's Back button goes up one level, and going up
// must not leave a way back to the page left.
import { resetData } from '../../support/seed'

const pathIs = (path: string) => cy.location('pathname').should('equal', path)
const tapBack = () => cy.iconButton('Back').click()

describe('Mobile navigation', () => {
  beforeEach(() => {
    cy.viewport('iphone-6')
  })

  describe('across communities', () => {
    let alpha: string
    let alphaSpace: string

    beforeEach(() => {
      resetData('two_communities', 'member').then(({ communities = [], spaces = [] }) => {
        ;[alpha] = communities
        ;[alphaSpace] = spaces
      })
    })

    it('opens a community, switches feeds and spaces, and reaches the More pages', () => {
      cy.visit('/g')
      cy.url().should('include', '/home')
      cy.contains('button', 'Beta').should('be.visible')
      // Tapping a community lands directly on its All Discussions feed.
      cy.contains('button', 'Alpha').click()
      cy.url().should('include', `/community/${alpha}/discussions`)

      // The header title opens the community switcher sheet, which lists this
      // community's feeds and spaces only.
      cy.contains('button', 'All discussions').click()
      cy.scope('dialog').button('Participating').should('be.visible')
      cy.scope('dialog').button('Alpha Space').should('be.visible')
      cy.scope('dialog').contains('button', 'Beta Space').should('not.exist')
      // Picking a feed stays within the discussions page.
      cy.scope('dialog').button('Unread').click()
      cy.url().should('include', `/community/${alpha}/discussions/unread`)
      // Picking a space from the same switcher navigates into it.
      cy.scope('header').button('Unread').click()
      cy.scope('dialog').button('Alpha Space').click()
      cy.url().should('include', `/community/${alpha}/space/${alphaSpace}`)

      // Search drops the community scope: no feed or space rows in its header.
      cy.contains('[data-slot="mobile-nav-item"]', 'Search').click()
      cy.url().should('include', '/search')
      cy.contains('button', 'All discussions').should('not.exist')
      cy.contains('button', 'Alpha Space').should('not.exist')

      cy.contains('[data-slot="mobile-nav-item"]', 'You').click()
      cy.url().should('include', '/more')
      cy.contains('View profile').should('be.visible')
      // Pages and Tasks are deprecated and stay hidden until GP Settings switches them on.
      cy.contains('button', 'Pages').should('not.exist')
      cy.contains('button', 'Tasks').should('not.exist')
      // Community management is desktop-only; the mobile More menu has no "Manage".
      cy.contains('button', 'Manage').should('not.exist')

      // Each More page has a mobile header, the only *visible* <h1> on the page, whose
      // Back button returns to More.
      for (const { label, path } of [
        { label: 'Bookmarks', path: '/bookmarks' },
        { label: 'People', path: '/people' },
        { label: 'Drafts', path: '/drafts' },
      ]) {
        cy.button(label).scrollIntoView().click()
        cy.url().should('include', path)
        cy.contains('h1:visible', label)
        tapBack()
        cy.url().should('include', '/more')
      }
    })
  })

  describe('with a discussion in a Space', () => {
    let communityPath: string
    let spacePath: string
    let discussionPath: string

    beforeEach(() => {
      resetData('space_with_discussion', 'member').then(
        ({ community, space, discussion, discussion_slug }) => {
          communityPath = `/g/community/${community}/discussions`
          spacePath = `/g/community/${community}/space/${space}/discussions`
          discussionPath = `/g/community/${community}/space/${space}/discussion/${discussion}/${discussion_slug}`
        },
      )
    })

    it('goes up the way the user came without a loop, and up from a direct link', () => {
      cy.visit('/g/home')
      cy.contains('button', 'Acme').click()
      pathIs(communityPath)
      cy.contains('button', 'All discussions').click()
      cy.scope('dialog').button('Engineering').click()
      pathIs(spacePath)
      cy.contains('a:visible', 'Welcome thread').click()
      pathIs(discussionPath)

      tapBack()
      pathIs(spacePath)
      tapBack()
      pathIs(communityPath)
      // Neither the Space nor the discussion is left behind this entry.
      cy.go('back')
      pathIs('/g/home')

      // A link opened directly still goes up through its Space.
      cy.visit(discussionPath)
      cy.contains('Seed content').should('be.visible')
      tapBack()
      pathIs(spacePath)
      tapBack()
      pathIs(communityPath)
    })
  })
})
