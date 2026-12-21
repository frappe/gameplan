// The community discussions page: its three feeds, the community actions menu, and
// marking a whole community as read.
import { userId } from '../../support/personas'
import { resetData } from '../../support/seed'

describe('Community discussion feeds', () => {
  let community: string
  // "General": holds the seeded discussion, written by member2 so it is unread for member.
  let space: string
  let discussion: string

  beforeEach(() => {
    resetData('unread_discussion', 'member').then((ids) => {
      community = ids.community as string
      space = ids.space as string
      discussion = ids.discussion as string
    })
  })

  it('switches feeds, marks the community read, and opens community management', () => {
    cy.visit(`/g/community/${community}/discussions`)
    cy.contains('button:visible', 'All discussions').should('be.visible')
    cy.contains('Unread thread').should('be.visible')
    cy.contains('button:visible', 'Participating').first().click()
    cy.url().should('include', `/community/${community}/discussions/participating`)
    cy.contains('button:visible', 'Unread').first().click()
    cy.url().should('include', `/community/${community}/discussions/unread`)
    cy.contains('Unread thread').should('be.visible')

    cy.communityMenu('Acme').click()
    cy.get('[role="menuitem"]:visible').contains('Mark all as read').first().click()
    cy.scope('dialog').button('Mark all as read').first().click()
    cy.contains('Unread thread').should('not.exist')
    cy.contains("You're caught up").should('be.visible')

    // Only System Manager can read GP Unread Record, so verify the row as admin.
    cy.switchUser('admin')
    cy.then(() =>
      cy.request('POST', '/api/method/frappe.client.get_value', {
        doctype: 'GP Unread Record',
        filters: { user: userId('member'), discussion, project: space },
        fieldname: 'is_unread',
      }),
    )
      .its('body.message.is_unread')
      .should('eq', 0)

    // "Manage spaces" and "Manage users" only render for a community or global admin.
    // Both open the Communities tab of the Settings dialog; the target community and
    // view are held in memory, not the URL.
    cy.visit(`/g/community/${community}/discussions`)
    cy.communityMenu('Acme').click()
    cy.get('[role="menuitem"]:visible').contains('Manage spaces').first().click()
    cy.url().should('include', '/g/settings/communities')
    cy.visit(`/g/community/${community}/discussions`)
    cy.communityMenu('Acme').click()
    cy.get('[role="menuitem"]:visible').contains('Manage users').first().click()
    cy.url().should('include', '/g/settings/communities')
  })
})
