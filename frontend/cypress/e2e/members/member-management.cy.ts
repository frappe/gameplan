import { resetData } from '../../support/seed'

// Member-management coverage: the admin happy path for inviting a member
// (gameplan.api.invite_by_email), plus the authorization boundary in the UI.
//
// Boundary note: the global user-management surfaces are admin-only in the UI.
// Admin settings > Users (which holds the invite flow) opens only for global admins,
// and the People page hides its Invite buttons for non-admins. So the
// non-admin test below asserts those controls are ABSENT, not merely rejected.
// Server-side `require_admin()` is the real enforcement and is covered by the backend
// suite — hiding the UI just stops non-admins from reaching controls that would 403.
describe('Member management', () => {
  let community: string

  beforeEach(() => {
    resetData('onboarded').then(({ community: seededCommunity }) => {
      community = seededCommunity as string
    })
  })

  // Opens the global Settings dialog from the app menu on the logo, at the top of
  // the rail. For admins it opens on the first tab (Profile).
  function openSettings() {
    cy.visit(`/g/community/${community}/discussions`)
    cy.iconButton('Gameplan menu').click()
    cy.contains('[role="menuitem"]', 'Settings').click()
    // The dialog title is a visually-hidden (sr-only) accessible label, so assert
    // presence rather than visibility.
    cy.scope('dialog').contains('h1', 'Settings').should('exist')
  }

  it('invites a member by email', () => {
    cy.loginAs('admin')
    cy.intercept('POST', '**/gameplan.api.invite_by_email').as('invite')
    // Invites live on Admin settings > Users, behind an "Invite" button that opens the
    // InvitePeople dialog.
    cy.visit('/g/admin-settings?tab=users')
    cy.contains('button:visible', 'Invite').click()
    cy.scope('dialog').find('textarea:visible').type('newteammate@example.com')
    cy.scope('dialog').last().button('Invite').click()
    cy.wait('@invite').its('response.statusCode').should('eq', 200)

    // newteammate@example.com has no account on the site, so it takes the email path
    // rather than a direct grant.
    cy.scope('dialog').contains('1 invitation sent').should('be.visible')

    // On success the new invite shows in "Pending invites". The Member role is
    // labelled "User" in the UI.
    cy.scope('dialog').contains('newteammate@example.com').should('be.visible')
    cy.scope('dialog').contains('(User)').should('be.visible')
  })

  it('hides global member-management controls from non-admins', () => {
    cy.loginAs('member')

    // Settings opens, but the admin-only tabs (Users, Emojis) are not registered
    // for members — only universal surfaces like "Update Password" remain.
    openSettings()
    cy.scope('dialog').contains('button', 'Users').should('not.exist')
    cy.scope('dialog').contains('button', 'Emojis').should('not.exist')
    cy.scope('dialog').contains('Update Password').should('be.visible')

    // The People page also hides its Invite affordance for non-admins.
    cy.visit('/g/people')
    cy.contains('button', 'Invite').should('not.exist')
  })

  it('updates the sidebar when the current user becomes a guest', () => {
    cy.loginAs('admin')
    cy.intercept('POST', '**/method/gameplan.api.change_user_role').as('changeOwnRole')
    cy.visit('/g/admin-settings?tab=users')
    cy.get('[aria-label="Role of Administrator"]:visible').click()
    cy.get('[role="option"]:visible').contains('Guest').click()
    cy.dialog('button').contains('Change Role').click()
    cy.wait('@changeOwnRole').then(({ response }) => {
      expect(response?.statusCode).to.equal(200)
      expect(response?.body.data.role).to.equal('Gameplan Guest')
    })
    cy.get('[aria-label="Role of Administrator"]:visible').should('contain.text', 'Guest')

    // Navigate in the app, without a reload, so the sidebar has to update itself.
    cy.get('[aria-label="Acme"]:visible').first().click()
    cy.location('pathname').should('include', `/community/${community}`)
    cy.contains('a', 'General').should('be.visible')
    cy.get('button[aria-label="Sort spaces"]').should('not.exist')
    cy.get('button[aria-label="New space"]').should('not.exist')
  })
})
