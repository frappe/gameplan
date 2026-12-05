import { resetData } from '../../support/seed'

function levelFilter(label: string) {
  cy.get('[aria-label="Trust level"]:visible').click()
  cy.contains('[role="option"]', label).click()
}

function userAction(name: string, action: string) {
  cy.get(`button[aria-label="Actions for ${name}"]:visible`).click()
  cy.contains('[role="menuitem"]', action).click()
}

function confirm(reason: string, button: string) {
  cy.get('[role="dialog"] textarea').type(reason)
  cy.get('[role="dialog"]').contains('button', button).click()
}

describe('Trust levels', () => {
  it('lets a global admin turn levels on, change and lock a level, and shows the member their level', () => {
    resetData('space_with_discussion').then((ids) => {
      cy.visit('/g/moderation?scope=site&tab=trust-levels')
      cy.contains('Trust levels are off').should('be.visible')

      cy.visit('/g/admin-settings?tab=trust-levels')
      cy.get('[role="tab"]').should('not.exist')
      cy.get('[data-testid="trust-levels-switch"] [role="switch"]').click()
      cy.contains('[role="tab"]', 'Level 3').should('be.visible')
      // The mobile header has its own hidden Save, so click the visible one.
      cy.button('Save').click()
      cy.contains('Changes saved').should('be.visible')
      // Levels live on Admin settings > Users now.
      cy.visit('/g/admin-settings?tab=users')

      // No job worker runs here, so the first calculation has not reached anyone yet.
      levelFilter('Not worked out')
      cy.contains('.truncate:visible', 'Second Member').should('exist')
      levelFilter('All levels')

      userAction('Second Member', 'Show requirements')
      cy.get('[role="dialog"]').should('contain.text', 'For Level 1').and('contain.text', 'entered')
      cy.get('body').type('{esc}')
      cy.get('[role="dialog"]').should('not.exist')

      userAction('Second Member', 'Change trust level')
      cy.get('[role="dialog"]').contains('button', 'Level 0').click()
      cy.contains('[role="option"]', 'Level 3').click()
      confirm('Long-time contributor', 'Change level')
      cy.contains('Level changed to Level 3.').should('be.visible')

      userAction('Second Member', 'Lock trust level')
      confirm('Keep while we review', 'Lock')
      cy.contains('Level locked.').should('be.visible')

      levelFilter('Level 3')
      cy.get('button[aria-label^="Actions for"]:visible').should('have.length', 1)
      cy.get('button[aria-label="Actions for Second Member"]:visible').should('exist')
      cy.contains(':visible', /^\s*Locked\s*$/).should('exist')

      cy.visit(`/g/community/${ids.community}/moderation`)
      cy.contains('button', 'Approval settings').click()
      cy.get('[data-testid="approval-level"]').should('be.visible').click()
      cy.contains('[role="option"]', 'Level 0 members').click()
      cy.contains('button', 'Save approval policy').click()
      cy.contains('Approval policy saved.').should('be.visible')

      cy.switchUser('secondMember')
      cy.visit('/g/submissions')
      cy.get('[data-testid="my-trust-level"]')
        .should('contain.text', 'Level 3')
        .find('button')
        .click()
      cy.get('[role="dialog"]').should('contain.text', 'To stay at Level 3')
      cy.visit('/g/notifications')
      cy.contains('You are now at Level 3').should('be.visible')

      cy.switchUser('member')
      cy.request({
        method: 'POST',
        url: '/api/method/gameplan.trust_levels.member_levels',
        failOnStatusCode: false,
      })
        .its('status')
        .should('eq', 403)
    })
  })
})
