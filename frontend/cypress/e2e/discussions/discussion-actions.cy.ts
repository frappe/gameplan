// Everything a member does to their own discussion: publish one into a space, rename
// and edit it, pin it, move it to another space, close and re-open it, and pick the
// reply that answers it.
import { resetData } from '../../support/seed'

describe('Discussion actions', () => {
  let community: string
  // "Engineering": holds the seeded discussion "Welcome thread".
  let space: string
  // The empty auto-created "General": where the new discussion is published.
  let generalSpace: string
  let discussion: string
  let discussionSlug: string

  beforeEach(() => {
    resetData('space_with_discussion', 'member').then((ids) => {
      community = ids.community as string
      space = ids.space as string
      generalSpace = ids.general_space as string
      discussion = ids.discussion as string
      discussionSlug = ids.discussion_slug as string
    })
  })

  it('publishes a discussion, then edits, pins, moves, closes and re-opens it', () => {
    // Publishing flushes the draft and calls the whitelisted `publish_draft` method,
    // which returns the new discussion name as the response `message`.
    cy.intercept({
      method: 'POST',
      url: '/api/method/gameplan.gameplan.doctype.gp_draft.gp_draft.publish_draft',
      times: 1,
    }).as('publishDraft')

    cy.visit(`/g/community/${community}/space/${generalSpace}/discussions`)
    cy.contains('div', 'No discussions')

    // "New discussion" from a space carries that space in the route, so the composer
    // needs no space picked.
    cy.button('New discussion').click()
    // Type into the editor first so TipTap finishes initializing; otherwise it
    // steals focus while the title is being typed and drops the title's first
    // keystroke, which corrupts the published slug.
    cy.get('div[contenteditable=true]')
      .should('be.visible')
      .click()
      .type('This is content for new discussion{enter}')
    cy.get('textarea')
      .should('be.visible')
      .click()
      .type('Starting a new discussion')
      .should('have.value', 'Starting a new discussion')
    cy.button('Publish').click()

    cy.wait('@publishDraft')
      .its('response.body.message')
      .then((discussionId: string) => {
        cy.url().should('include', `/discussion/${discussionId}/starting-a-new-discussion`)
      })
    cy.contains('h1', 'Starting a new discussion').should('be.visible')

    // Rename it and add to its content in one edit.
    cy.selectDropdownOption('Discussion options', 'Edit')
    cy.get('input[placeholder="Title"]')
      .should('be.visible')
      .type(' {selectall}', { delay: 200 })
      .type('Edited Discussion Title')
    cy.get('[contenteditable=true]').click().type('{moveToEnd} adding more content')
    cy.button('Save').click()
    cy.contains('h1', 'Edited Discussion Title').should('be.visible')
    cy.contains('p', 'adding more content').should('exist')
    cy.contains('changed the title from').should('exist')

    cy.selectDropdownOption('Discussion options', 'Pin discussion')
    cy.contains('[role="dialog"] button', 'Pin discussion').click()
    cy.get('[role="dialog"]').should('not.exist')
    cy.contains('pinned this discussion').should('exist')

    cy.selectDropdownOption('Discussion options', 'Move to…')
    cy.selectCombobox('Select a space', 'Engineering')
    cy.button('Move to Engineering').click()
    cy.url().should('include', `/g/community/${community}/space/${space}/discussion/`)

    // Closed, nobody can comment on it until it is re-opened.
    cy.selectDropdownOption('Discussion options', 'Close discussion')
    cy.dialog('button').contains('Close').click()
    cy.contains('closed this discussion').should('exist')
    cy.button('Add a comment').should('not.exist')
    cy.contains('This discussion is closed').should('be.visible')

    cy.selectDropdownOption('Discussion options', 'Re-open discussion')
    cy.dialog('button').contains('Re-open').click()
    cy.contains('reopened this discussion').should('exist')
    cy.button('Add a comment').should('be.visible')
  })

  it("keeps a post's formatting through an edit and accepts a reply as its answer", () => {
    // Written before cy.visit: a POST/PUT cy.request is only CSRF-free before the SPA boots.
    cy.request('PUT', `/api/v2/document/GP Discussion/${discussion}`, {
      content: '<h2 style="text-align: center">Centered heading</h2><p>Seed content</p>',
    })
    cy.request('POST', '/api/v2/document/GP%20Comment', {
      reference_doctype: 'GP Discussion',
      reference_name: discussion,
      content: '<p>The reply that answers it</p>',
    }).then(({ body }) => {
      cy.wrap(`div[data-id="${body.data.name}"]`).as('reply')
    })

    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}/${discussionSlug}`)
    cy.contains('h2', 'Centered heading').should('have.css', 'text-align', 'center')

    cy.selectDropdownOption('Discussion options', 'Edit')
    cy.get('[contenteditable=true]')
      .should('be.visible')
      .click()
      .type('{moveToEnd} adding more content')
    cy.button('Save').click()
    cy.contains('p', 'adding more content').should('exist')
    cy.contains('h2', 'Centered heading').should('have.css', 'text-align', 'center')
    cy.request('GET', `/api/v2/document/GP Discussion/${discussion}`)
      .its('body.data.content')
      .should('match', /<h2[^>]*text-align:\s*center/)

    cy.get<string>('@reply').then((reply) => {
      cy.get(reply).should('contain', 'The reply that answers it')
      // The reply is the only comment, so its options menu is the only one.
      cy.selectDropdownOption('Comment options', 'Accept as answer')
      cy.get(reply).contains('Accepted answer').should('be.visible')

      // The answer is stored on the discussion, not just painted in this tab.
      cy.reload()
      cy.get(reply).contains('Accepted answer').should('be.visible')
    })
  })
})
