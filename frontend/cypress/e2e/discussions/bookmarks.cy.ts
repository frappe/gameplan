// A bookmark is a private reading list: save a post or a comment from its menu, find it
// again under Bookmarks, and take it back off the list.
import { resetData } from '../../support/seed'

describe('Bookmarks', () => {
  let community: string
  let space: string
  let discussion: string
  let discussionSlug: string
  let comment: string

  beforeEach(() => {
    resetData('space_with_discussion', 'member').then((ids) => {
      community = String(ids.community)
      space = String(ids.space)
      discussion = String(ids.discussion)
      discussionSlug = String(ids.discussion_slug)
      // Before the first visit, so the POST needs no session CSRF token.
      cy.request('POST', '/api/v2/document/GP%20Comment', {
        reference_doctype: 'GP Discussion',
        reference_name: discussion,
        content: '<p>Ship it on Friday</p>',
      }).then(({ body }) => {
        comment = String(body.data.name)
      })
    })
  })

  const visitDiscussion = () =>
    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}/${discussionSlug}`)

  const openDiscussionOptions = () =>
    cy.get('button[aria-haspopup=menu][aria-label="Discussion options"]').click()

  it('bookmarks a discussion and a comment, finds both under Bookmarks, and removes them', () => {
    cy.intercept('POST', `/api/v2/document/GP%20Discussion/${discussion}/method/add_bookmark`).as(
      'addBookmark',
    )
    cy.intercept(
      'POST',
      `/api/v2/document/GP%20Discussion/${discussion}/method/remove_bookmark`,
    ).as('removeBookmark')
    cy.intercept('POST', `/api/v2/document/GP%20Comment/${comment}/method/add_bookmark`).as(
      'addCommentBookmark',
    )
    cy.intercept('POST', `/api/v2/document/GP%20Comment/${comment}/method/remove_bookmark`).as(
      'removeCommentBookmark',
    )

    visitDiscussion()
    cy.contains('h1', 'Welcome thread').should('be.visible')

    cy.selectDropdownOption('Discussion options', 'Bookmark')
    cy.wait('@addBookmark')
    // The same menu now offers to take the bookmark back — without a reload.
    openDiscussionOptions()
    cy.get('[role="menuitem"]:contains("Remove bookmark"):visible').should('exist')
    cy.contains('[role="menuitem"]:visible', /^\s*Bookmark\s*$/).should('not.exist')
    cy.get('body').type('{esc}')

    cy.visit('/g/bookmarks')
    cy.contains('a', 'Welcome thread').should('be.visible').and('contain', 'Seed content').click()
    cy.url().should('include', `/discussion/${discussion}`)
    cy.selectDropdownOption('Discussion options', 'Remove bookmark')
    cy.wait('@removeBookmark')

    // A comment's bookmark is its own: the post's menu does not pick it up.
    cy.get(`div[data-id="${comment}"]`).should('contain', 'Ship it on Friday')
    cy.selectDropdownOption('Comment options', 'Bookmark')
    cy.wait('@addCommentBookmark')
    openDiscussionOptions()
    cy.get('[role="menuitem"]:contains("Remove bookmark"):visible').should('not.exist')
    cy.get('body').type('{esc}')

    cy.visit('/g/bookmarks')
    cy.contains('a', 'Welcome thread')
      .should('be.visible')
      .and('contain', 'Ship it on Friday')
      .click()
    cy.url().should('include', `/discussion/${discussion}`).and('include', `comment=${comment}`)
    cy.get(`div[data-id="${comment}"]`).should('be.visible')
    cy.selectDropdownOption('Comment options', 'Remove bookmark')
    cy.wait('@removeCommentBookmark')

    cy.visit('/g/bookmarks')
    cy.contains('div', 'No bookmarks').should('be.visible')
  })
})
