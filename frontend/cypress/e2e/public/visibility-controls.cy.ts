// Who can make content public, and what they see before they do. Which tiers a change may
// pick and what each one exposes are enforced and covered by the backend suite; this spec
// walks the admin through the dialogs once.
//
// Requires gameplan_public_access_enabled: 1 on the disposable test site.
import { resetData, type SeedIds } from '../../support/seed'

describe('Visibility controls', () => {
  let ids: SeedIds

  beforeEach(() => {
    resetData('public_space').then((seeded) => {
      ids = seeded
    })
  })

  // The access dialog underneath has radios of its own.
  const tiers = () => cy.scope('dialog').find('[role="radiogroup"] [role="radio"]')

  it('lets a Gameplan Admin filter by tier and publish a space after previewing it', () => {
    cy.intercept('POST', '**/get_visibility_change_impact').as('impact')
    cy.intercept('POST', '**/set_visibility').as('setVisibility')

    // The settings lists count each tier, and a community offers no Public tier.
    cy.visit('/g/settings/communities')
    cy.contains('button[role="combobox"]', 'All (1)').click()
    cy.contains('[role="option"]', 'Public').should('not.exist')
    cy.contains('[role="option"]', 'General (1)').click()
    cy.iconButton('Open Source Community Options').click()
    cy.contains('[role="menuitem"]', 'Change visibility…').click()
    cy.contains('[role="dialog"]', 'Visibility of Open Source').should('be.visible')
    cy.get('[role="dialog"] [role="radio"]').should('have.length', 2)
    cy.contains('[role="dialog"] [role="radio"]', /^Public/).should('not.exist')
    // A community cannot close while one of its spaces is Public.
    cy.contains('[role="radio"]', 'Members only').click()
    cy.contains(
      '[role="dialog"]',
      'Make this Space General or Members only first: Announcements.',
    ).should('be.visible')
    cy.contains('[role="dialog"] button', 'Change visibility').should('be.disabled')

    cy.visit(`/g/settings/communities/${ids.community}/spaces`)
    cy.contains('button[role="combobox"]', 'All (3)').click()
    cy.contains('[role="option"]', 'General (1)').should('be.visible')
    cy.contains('[role="option"]', 'Members only (1)').should('be.visible')
    cy.contains('[role="option"]', 'Public (1)').click()
    cy.get('input[aria-label="Space title"]')
      .should('have.length', 1)
      .and('have.value', 'Announcements')

    // Publishing a General space says what it exposes before it changes anything.
    cy.visit(`/g/community/${ids.community}/space/${ids.general_space}/discussions`)
    cy.selectDropdownOption('Space actions', 'Manage access…')
    cy.scope('dialog').find('button[aria-label="Change visibility"]').click()
    cy.contains('[role="dialog"]', 'Visibility of General').should('be.visible')
    tiers().contains('Public').click()
    cy.wait('@impact').its('response.statusCode').should('eq', 200)
    cy.scope('dialog').should(
      'contain.text',
      'Anyone on the internet can read it without logging in, and search engines can list it.',
    )
    // The Gameplan Guest is the one person who could not read a General space before.
    cy.scope('dialog').should('contain.text', '1 discussion and its replies becomes Public.')
    cy.contains('[role="dialog"] button:visible', 'Change visibility').click()
    cy.wait('@setVisibility').its('response.statusCode').should('eq', 200)

    // A visitor can now read what was members-only.
    cy.clearCookies()
    cy.visit(`/g/community/${ids.community}/space/${ids.general_space}/discussions`)
    cy.contains('a', 'Members-only thread').should('be.visible')
  })

  it('changes nothing until the preview for the chosen tier has loaded', () => {
    const change = () => cy.contains('[role="dialog"] button:visible', 'Change visibility')
    cy.visit(`/g/community/${ids.community}/space/${ids.general_space}/discussions`)
    cy.selectDropdownOption('Space actions', 'Manage access…')
    cy.scope('dialog').find('button[aria-label="Change visibility"]').click()

    // An answer for the tier picked first must not stand in for the one picked last.
    cy.intercept('POST', '**/get_visibility_change_impact', (req) => {
      const toPublic = req.body.visibility === 'Public'
      req.alias = toPublic ? 'publicImpact' : 'earlierImpact'
      if (toPublic) req.reply({ delay: 1500, statusCode: 500, body: {} })
      else req.reply({ delay: 300, body: { data: { discussions_made_public: 0 } } })
    })
    tiers().contains('Members only').click()
    tiers().contains('Public').click()
    cy.wait('@earlierImpact')
    change().should('be.disabled')

    // The preview for Public then fails, and picking it again asks once more.
    cy.wait('@publicImpact')
    change().should('be.disabled')
    cy.intercept('POST', '**/get_visibility_change_impact', {
      body: { data: { discussions_made_public: 25 } },
    })
    tiers().contains('Public').click()
    cy.scope('dialog').should('contain.text', '25 discussions and their replies become Public.')
    change().should('be.enabled')
  })

  it('lets a community admin manage access but not change visibility', () => {
    // Member is an admin of the Open Source community, not a Gameplan Admin.
    cy.loginAs('member')
    cy.visit(`/g/community/${ids.community}/space/${ids.space}/discussions`)
    cy.selectDropdownOption('Space actions', 'Manage access…')
    cy.scope('dialog').should('contain.text', 'Space access')
    cy.scope('dialog').find('button[aria-label="Change visibility"]').should('not.exist')
  })
})
