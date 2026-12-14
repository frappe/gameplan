// Knowing you are offline: the rail marks it when the connection drops and clears it when
// it returns, and a write refused because of it says so.
//
// The mark is matched by its exact label rather than anything containing "offline" — the
// seeded personas and spaces can carry that word themselves.
import { resetData } from '../../support/seed'

describe('Offline indicator', () => {
  let spacePath: string

  beforeEach(() => {
    resetData('space_with_discussion').then(({ community, space, discussion, discussion_slug }) => {
      spacePath = `/g/community/${community}/space/${space}/discussions`
      cy.loginAs('member')
      cy.visit(
        `/g/community/${community}/space/${space}/discussion/${discussion}/${discussion_slug}`,
      )
    })
    cy.contains('h1', 'Welcome thread').should('be.visible')
  })

  const railMark = () => cy.get('[data-slot="sidebar-rail-item"][aria-label="You\'re offline"]')

  it('appears when the connection drops and clears when it returns', () => {
    railMark().should('not.exist')

    cy.goOffline()
    railMark().should('be.visible')

    cy.goOnline()
    railMark().should('not.exist')
  })

  it('says so when a write is refused', () => {
    cy.goOffline()
    railMark().should('be.visible')
    cy.selectDropdownOption('Discussion options', 'Bookmark')
    cy.contains("You're offline. Reconnect to do this.").should('be.visible')
  })

  it('stays quiet when a saved page is opened', () => {
    // Opening a discussion reads over POST (find_my_draft) and writes a visit on its own;
    // neither is something the person asked for.
    cy.then(() => cy.visit(spacePath))
    cy.contains('a', 'Welcome thread').should('be.visible')
    cy.goOffline()
    cy.contains('a', 'Welcome thread').click()
    cy.contains('h1', 'Welcome thread').should('be.visible')
    // Long enough for a wrongly shown toast to appear.
    cy.wait(2000)
    cy.contains("You're offline. Reconnect to do this.").should('not.exist')
  })
})
