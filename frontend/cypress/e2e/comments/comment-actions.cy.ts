import { userId } from '../../support/personas'
import { resetData } from '../../support/seed'

// Every step here acts on the one comment the user just posted, so this stays a
// single flow: there is no seeded comment to react to, edit, or delete. The post itself
// is seeded with mentions, so the flow ends by following one to a profile.
const mentionOf = (user: string) => `[data-type="mention"][data-id="${user}"]`
const everyone = mentionOf('_everyone_')
const postContent = (user: string) =>
  `<p>Hello <span class="mention" data-type="mention" data-id="${user}" data-label="Second Member">@Second Member</span> and <span class="mention" data-type="mention" data-id="_everyone_" data-label="Everyone">@Everyone</span></p>`

describe('Comment actions', () => {
  let discussionUrl: string
  let discussion: string
  let profile: string
  let mention: string

  beforeEach(() => {
    resetData('space_with_discussion', 'member').then((ids) => {
      discussion = String(ids.discussion)
      discussionUrl = `/g/community/${ids.community}/space/${ids.space}/discussion/${discussion}`
      const mentioned = userId('secondMember')
      mention = mentionOf(mentioned)
      cy.request('GET', '/api/v2/method/gameplan.api.get_user_info').then(({ body }) => {
        profile = body.data.find((user: { name: string }) => user.name === mentioned).user_profile
      })
      // Before the first visit, so the PUT needs no session CSRF token.
      cy.request('PUT', `/api/v2/document/GP%20Discussion/${discussion}`, {
        content: postContent(mentioned),
      })
    })
  })

  it('posts a comment, reacts to it, edits it with a mention, deletes it, and follows a mention', () => {
    cy.viewport(1000, 660)
    cy.intercept('GET', `/api/v2/document/GP%20Discussion/${discussion}`).as('getDiscussion')
    cy.visit(discussionUrl)
    cy.wait('@getDiscussion')

    cy.intercept({
      method: 'POST',
      url: '/api/v2/document/GP%20Comment',
      times: 1,
    }).as('comment')
    cy.button('Add a comment').click()
    // The composer can shrink out of the way of the thread and come back.
    cy.iconButton('Minimize comment box').should('be.visible').click()
    cy.iconButton('Expand comment box').should('be.visible').click()
    // Click the editor to settle focus before typing — relying on the auto-focus
    // via cy.focused() races the just-mounted ProseMirror view and drops the
    // first keystroke. Submit via the button (not {enter}) to avoid a premature
    // submit of partial text.
    cy.get('[contenteditable=true]').should('be.visible').click().type('This is the first comment')
    cy.button('Submit').click()
    cy.wait('@comment')
      .its('response.body.data.content')
      .should('contain', 'This is the first comment')
    cy.button('Add a comment').should('be.visible')

    cy.get('@comment')
      .its('response.body.data')
      .then((comment: { name: string }) => {
        const commentSelector = `div[data-id="${comment.name}"]`

        cy.intercept({
          method: 'POST',
          url: `/api/v2/document/GP%20Comment/${comment.name}/method/react`,
        }).as('reactRequest')

        // add a reaction
        cy.get(`${commentSelector} button[aria-label="Add a reaction"]`).click()
        cy.get('button:contains("👍"):visible').click()
        cy.wait('@reactRequest')
        cy.dismissEmojiPicker()
        // The reaction pill separates emoji and count with a non-breaking space,
        // so match with a regex (\s covers U+00A0) instead of a literal space.
        cy.contains('button', /👍\s*1/).should('exist')
        cy.get(commentSelector).contains('Edited').should('not.exist')

        // remove a reaction
        cy.get(`${commentSelector} button[aria-label="Add a reaction"]`).click()
        cy.get('button:contains("💖"):visible').click()
        cy.wait('@reactRequest')
        cy.dismissEmojiPicker()
        cy.contains('button', /💖\s*1/)
          .should('exist')
          .click()
        cy.wait('@reactRequest')
        cy.contains('button', /💖\s*1/).should('not.exist')

        // edit the comment, mentioning the community's other member
        cy.intercept({
          method: 'POST',
          url: /api\/v2\/document\/GP%20Draft|api\/v2\/document\/GP Draft/,
        }).as('createDraft')
        cy.intercept({ method: 'PUT', url: /api\/v2\/document\/GP(%20| )Comment\// }).as(
          'saveComment',
        )
        cy.selectDropdownOption('Comment options', 'Edit')
        // The composer is closed, so the comment being edited is the only editable text.
        cy.get('[contenteditable=true]')
          .clear()
          .type('This is an edited comment')
          .type('{enter}@Second{enter}', { delay: 100 }) // mention Second Member

        // Saving deletes the edit's draft, so let the autosave create it first.
        cy.wait('@createDraft').then(({ response }) => {
          expect(response?.statusCode, JSON.stringify(response?.body).slice(0, 300)).to.equal(200)
        })

        cy.button('Submit').click()
        cy.wait('@saveComment')
        cy.get(commentSelector).contains('This is an edited comment').should('exist')
        cy.get(commentSelector).contains('Edited').should('exist')
        cy.get(`${commentSelector} ${mention}`).should('exist')

        // delete the comment
        cy.intercept({
          method: 'DELETE',
          url: `/api/v2/document/GP%20Comment/${comment.name}`,
        }).as('deleteComment')
        cy.selectDropdownOption('Comment options', 'Delete')
        cy.dialog('button:contains("Delete")').click()
        cy.wait('@deleteComment').then(({ response }) => {
          expect(response?.statusCode, JSON.stringify(response?.body)).to.equal(202)
        })
        cy.get(commentSelector).should('not.exist')
      })

    // A mention in the post: @Everyone stays put, a person's mention shows their card on
    // hover and opens their profile on click.
    const post = '.discussion-container > div:first-child'
    cy.get(`${post} ${mention}`).should('have.length', 1)
    cy.get(`${post} ${everyone}`).should('have.length', 1).click()
    cy.location('pathname').should('include', discussionUrl)
    cy.get(`${post} ${mention} button`).trigger('pointerenter', {
      eventConstructor: 'PointerEvent',
      pointerType: 'mouse',
    })
    cy.contains('in the last 3 months').should('be.visible')
    cy.contains('in the last 3 months').parent().should('contain.text', 'Second Member')
    cy.get(`${post} ${mention}`).contains('button', '@Second Member').click()
    cy.location('pathname').should('eq', `/g/people/${profile}`)
    cy.contains('Second Member').should('be.visible')
  })
})
