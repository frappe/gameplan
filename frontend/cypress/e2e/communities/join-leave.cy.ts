// Joining a community is what puts it and its public spaces in the sidebar. The
// Communities settings tab is where a member browses for one, so it is open to
// everyone and shows only the actions that user can take.
import { resetData } from '../../support/seed'

describe('Joining and leaving a community', () => {
  beforeEach(() => {
    // The outsider persona belongs to no community, so every row starts on "Join".
    resetData('two_communities', 'outsider')
  })

  const openCommunitiesSettings = () => {
    cy.visit('/g/settings/communities')
    cy.contains('h2:visible', 'Communities').should('be.visible')
  }

  // At this width the settings header shows its actions as icons.
  const headerAction = (label: string) => cy.iconButton(label)

  const railItem = (title: string) => cy.get(`button[aria-label="${title}"]:visible`)

  it('lets a member join and leave a community, with no management controls', () => {
    openCommunitiesSettings()
    railItem('Alpha').should('not.exist')
    headerAction('New community').should('not.exist')
    cy.get('button[aria-label="Alpha Community Options"]').should('not.exist')
    // The image on a row is a plain avatar, not the admin's upload button.
    cy.get('button[aria-label="Upload image for Alpha"]').should('not.exist')

    cy.get('button[aria-label="Join Alpha"]:visible').click()
    cy.get('button[aria-label="Leave Alpha"]:visible').should('be.visible')
    railItem('Alpha').should('be.visible')
    // Joining one community leaves the others alone.
    cy.get('button[aria-label="Join Beta"]:visible').should('be.visible')

    cy.get('button[aria-label="Leave Alpha"]:visible').click()
    cy.contains('[role="dialog"]', 'Leave "Alpha"?')
      .should('be.visible')
      .within(() => {
        cy.contains('button', 'Leave').click()
      })
    cy.get('button[aria-label="Join Alpha"]:visible').should('be.visible')
    railItem('Alpha').should('not.exist')

    headerAction('Customize sidebar').click()
    cy.contains('[role="dialog"]', 'Shown in sidebar').should('be.visible')

    // The spaces list is read-only for someone who manages none of them. Renaming a
    // space is a write on GP Project, which the backend refuses here.
    cy.visit('/g/settings/communities/alpha/spaces')
    cy.contains('button:visible', 'Spaces').should('be.visible')
    headerAction('New space').should('not.exist')
    cy.get('button[aria-label="Alpha Space Space Options"]').should('not.exist')
    cy.get('input[aria-label="Space title"]:visible').first().should('be.disabled')
  })

  it('keeps the community and space management actions for an admin', () => {
    cy.loginAs('admin')
    openCommunitiesSettings()
    headerAction('New community').should('be.visible')
    cy.get('button[aria-label="Alpha Community Options"]:visible').should('be.visible')
    cy.get('button[aria-label="Leave Alpha"]:visible').should('be.visible')
    headerAction('Customize sidebar').should('be.visible')

    cy.visit('/g/settings/communities/alpha/spaces')
    headerAction('New space').should('be.visible')
    cy.get('button[aria-label="Alpha Space Space Options"]:visible').should('be.visible')
    cy.get('input[aria-label="Space title"]:visible').first().should('be.enabled')
  })
})
