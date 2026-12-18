import { resetData } from '../../support/seed'

describe('Space membership', () => {
  function spaceRow(title: string) {
    return cy.contains('[data-slot="sidebar-item"] a', title).closest('[data-slot="sidebar-item"]')
  }

  it('joins, marks read, leaves a space, and hides membership actions when archived', () => {
    resetData('unread_discussion').then((ids) => {
      const [community, space] = [String(ids.community), String(ids.space)]
      cy.loginAs('member')
      cy.intercept('POST', '**/join_spaces').as('joinSpace')
      cy.intercept('POST', '**/mark_all_as_read').as('markSpaceRead')
      cy.intercept('POST', '**/leave_spaces').as('leaveSpace')

      cy.visit(`/g/community/${community}/space/${space}`)
      spaceRow('General').find('[data-slot="sidebar-item-suffix"]').should('contain.text', '1')

      cy.selectDropdownOption('Space actions', 'Join space')
      cy.wait('@joinSpace').its('response.statusCode').should('eq', 200)
      cy.request('GET', '/api/v2/method/GP%20Project/get_joined_spaces')
        .its('body.data')
        .should('include', space)

      spaceRow('General').trigger('mouseover')
      spaceRow('General').find('button[aria-label="General options"]').click()
      cy.get('[role="menuitem"]:visible').contains('Mark all as read').click()
      cy.scope('dialog').button('Mark all as read').click()
      cy.wait('@markSpaceRead').then(({ request, response }) => {
        expect(request.body.spaces).to.deep.equal([space])
        expect(response?.statusCode).to.equal(200)
      })
      spaceRow('General').find('[data-slot="sidebar-item-suffix"]').should('not.contain.text', '1')

      cy.selectDropdownOption('Space actions', 'Leave space')
      cy.scope('dialog')
        .should('contain.text', 'Leave "General"?')
        .and('contain.text', 'You can rejoin at any time.')
      cy.scope('dialog').button('Leave').click()
      cy.wait('@leaveSpace').its('response.statusCode').should('eq', 200)
      cy.request('GET', '/api/v2/method/GP%20Project/get_joined_spaces')
        .its('body.data')
        .should('not.include', space)

      cy.loginAs('admin')
      cy.request('POST', `/api/v2/document/GP%20Project/${space}/method/archive`)
      cy.loginAs('member')
      cy.visit(`/g/community/${community}/space/${space}`)
      cy.iconButton('Space actions').first().click()
      cy.get('[role="menuitem"]:visible')
        .should('contain.text', 'Copy link')
        .and('not.contain.text', 'Join space')
        .and('not.contain.text', 'Leave space')
    })
  })

  it('warns on leaving a private space and hides membership and move actions from guests', () => {
    resetData('private_space_with_guest').then((ids) => {
      const [community, privateSpace] = [String(ids.community), String(ids.private_space)]
      cy.loginAs('member')
      cy.intercept('POST', '**/leave_spaces').as('leaveSpace')
      cy.visit(`/g/community/${community}/space/${privateSpace}`)
      cy.contains('a', 'Secret thread').should('be.visible')

      cy.selectDropdownOption('Space actions', 'Leave space')
      cy.scope('dialog')
        .should('contain.text', 'Leave "Secret Plans"?')
        .and(
          'contain.text',
          "Only its members can see this space. You won't be able to rejoin unless a member adds you back.",
        )
      cy.scope('dialog').button('Cancel').click()
      cy.request('GET', '/api/v2/method/GP%20Project/get_joined_spaces')
        .its('body.data')
        .should('include', privateSpace)

      cy.selectDropdownOption('Space actions', 'Leave space')
      cy.scope('dialog').button('Leave').click()
      cy.wait('@leaveSpace').its('response.statusCode').should('eq', 200)
      cy.request('GET', '/api/v2/method/GP%20Project/get_joined_spaces')
        .its('body.data')
        .should('not.include', privateSpace)

      cy.loginAs('guest')
      cy.visit(`/g/community/${community}/space/${privateSpace}`)
      cy.contains('a', 'Secret thread').should('be.visible')
      cy.iconButton('Space actions').first().click()
      cy.get('[role="menuitem"]:visible')
        .should('contain.text', 'Copy link')
        .and('not.contain.text', 'Leave space')
        .and('not.contain.text', 'Join space')
        .and('not.contain.text', 'Move discussions')
    })
  })
})
