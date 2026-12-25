// Managing spaces as an admin: create one in the current community, move one to another
// community, and archive one, which leaves its content readable but read-only.
//
// Space management lives in the Settings dialog (Communities tab). The community menu at
// the top of the sidebar opens that dialog straight onto the community's spaces list,
// where each space exposes its "<title> Space Options" menu.
import { resetData } from '../../support/seed'

function openCommunitySpaces(communityId: string, title: string) {
  cy.visit(`/g/community/${communityId}/discussions`)
  cy.communityMenu(title).click()
  cy.get('[role="menuitem"]:visible').contains('Manage spaces').first().click()
}

describe('Creating and moving a space', () => {
  let alpha: string
  let beta: string
  let space: string

  beforeEach(() => {
    resetData('two_communities').then(({ communities = [], spaces = [] }) => {
      ;[alpha, beta] = communities
      ;[space] = spaces
    })
  })

  it('creates a space in the current community and moves another to a second community', () => {
    // The sidebar "Spaces" header carries a "+". The dialog it opens is locked to the
    // current community, so it has no community picker.
    cy.visit(`/g/community/${alpha}/discussions`)
    cy.iconButton('New space').click()
    cy.scope('dialog').contains('New Space').should('be.visible')
    cy.get('input[placeholder="Community"]').should('not.exist')
    cy.scope('dialog').find('#new-space-name').type('Platform')
    cy.scope('dialog').button('Create Space').click()
    cy.scope('dialog').should('not.exist')
    cy.contains('a', 'Platform')
      .should('have.attr', 'href')
      .and('include', `/community/${alpha}/space/`)

    cy.intercept('POST', '**/method/move_to_team').as('moveSpace')
    openCommunitySpaces(alpha, 'Alpha')
    cy.selectDropdownOption('Alpha Space Space Options', 'Change Community')
    cy.selectCombobox('Select a community', 'Beta')
    cy.button('Move to Beta').click()
    cy.wait('@moveSpace')

    // The space now resolves under the new community. If the move had not landed,
    // the router would redirect this URL back to the old community.
    cy.visit(`/g/community/${beta}/space/${space}`)
    cy.url().should('include', `/g/community/${beta}/space/${space}`)
    cy.get('header').contains('Alpha Space').should('exist')
  })
})

describe('Archiving a space', () => {
  let community: string
  let space: string
  let discussion: string
  let page: string
  let task: string

  beforeEach(() => {
    resetData('space_with_discussion').then((ids) => {
      community = String(ids.community)
      // "Engineering", which holds the seeded "Welcome thread".
      space = String(ids.space)
      discussion = String(ids.discussion)

      cy.request('POST', '/api/v2/document/GP%20Page', {
        title: 'Archived handbook',
        content: '<p>Existing guidance stays available.</p>',
        project: space,
      }).then(({ body }) => {
        page = String(body.data.name)
      })
      cy.request('POST', '/api/v2/document/GP%20Task', {
        title: 'Archived follow-up',
        description: '<p>Existing work stays available.</p>',
        project: space,
      }).then(({ body }) => {
        task = String(body.data.name)
      })
      // Archiving must run the backend cleanup that removes the current user's pin.
      cy.request('POST', '/api/method/frappe.client.insert', {
        doc: { doctype: 'GP Pinned Project', project: space },
      })
    })
  })

  it('archives a space, drops its pin, and leaves its content read-only for members', () => {
    cy.intercept('POST', '**/method/archive').as('archiveSpace')
    openCommunitySpaces(community, 'Acme')
    cy.selectDropdownOption('Engineering Space Options', 'Archive')
    // The confirmation stacks on top of the still-open Settings dialog, so scope to it
    // by title instead of asserting "no dialog".
    cy.contains('[role=dialog]', 'Archive Engineering?').contains('button', 'Archive').click()
    cy.wait('@archiveSpace')
    cy.contains('[role=dialog]', 'Archive Engineering?').should('not.exist')

    // A GET, because the SPA has booted: a POST cy.request() would lack its CSRF token.
    cy.request({
      method: 'GET',
      url: '/api/method/frappe.client.get_list',
      qs: {
        doctype: 'GP Pinned Project',
        filters: JSON.stringify({ project: space }),
        fields: JSON.stringify(['name']),
      },
    })
      .its('body.message')
      .should('have.length', 0)

    // Archived spaces hide behind the "Archived" filter, with a read-only title.
    openCommunitySpaces(community, 'Acme')
    cy.get('input[aria-label="Space title"]:disabled').should('not.exist')
    cy.contains('[role="combobox"]', 'All').click()
    cy.get('[role="option"]:visible').contains('Archived').click()
    cy.get('input[aria-label="Space title"]:disabled').should('have.value', 'Engineering')

    // A member can still read everything in it, but change nothing.
    cy.switchUser('member')
    cy.visit(`/g/community/${community}/space/${space}`)
    cy.iconButton('Space actions').first().click()
    cy.get('[role="menuitem"]:visible').contains('Copy link').should('be.visible')
    cy.get('[role="menuitem"]:visible').contains('Mark all as read').should('be.visible')
    cy.get('[role="menuitem"]:visible').should('not.contain.text', 'Join space')
    cy.get('[role="menuitem"]:visible').should('not.contain.text', 'Leave space')
    cy.get('body').type('{esc}')

    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}`)
    cy.contains('h1', 'Welcome thread').should('be.visible')
    cy.contains('Add a comment').should('not.exist')

    // A space has no Pages or Tasks list any more, so each is opened at its own URL.
    cy.visit(`/g/community/${community}/space/${space}/pages/${page}`)
    cy.get('input[placeholder="Title"]')
      .should('have.value', 'Archived handbook')
      .and('have.attr', 'readonly')
    cy.get('[contenteditable=false]').should('contain.text', 'Existing guidance stays available.')
    cy.iconButton('Page Options').should('not.exist')

    cy.visit(`/g/community/${community}/space/${space}/tasks/${task}`)
    cy.get('input[placeholder="Title"]')
      .should('have.value', 'Archived follow-up')
      .and('have.attr', 'readonly')
    cy.get('[contenteditable=false]').should('contain.text', 'Existing work stays available.')
    cy.contains('div', /^Status$/)
      .next('div')
      .find('[role="combobox"]')
      .should('be.disabled')
    cy.contains('Add a comment').should('not.exist')

    // The old global /spaces page sends a member back to their community, and the
    // rail's community management shortcut is admin-only.
    cy.visit('/g/spaces')
    cy.url().should('not.include', '/spaces')
    cy.url().should('include', `/community/${community}/discussions`)
    cy.get('button[aria-label="Configure communities"]').should('not.exist')
  })
})
