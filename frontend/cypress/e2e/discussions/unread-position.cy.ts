// Opening a discussion puts the reader at the start of the first reply they have not read.
//
// The document, the comments and the URL change that names the unread reply arrive in any
// order, and a discussion opened before starts from a saved copy that still names the unread
// reply of the last visit. Neither may leave the reader at the end of the thread.
import { personas } from '../../support/personas'
import { resetData } from '../../support/seed'

const DISCUSSION = '/api/v2/document/GP%20Discussion/*'
const COMMENTS = '/api/v2/document/GP%20Comment*'

describe('Unread position', () => {
  let community: string
  let space: string
  let discussion: string

  beforeEach(() => {
    cy.viewport(1280, 800)
    resetData('unread_discussion', 'member').then((ids) => {
      community = String(ids.community)
      space = String(ids.space)
      discussion = String(ids.discussion)
      reply('Already read')
    })
    cy.then(() =>
      cy.request('POST', `/api/v2/document/GP%20Discussion/${discussion}/method/track_visit`),
    )
    cy.intercept('POST', `${DISCUSSION}/method/track_visit`).as('trackVisit')
  })

  it('opens at the first unread reply again after a new reply', () => {
    cy.visit(`/g/community/${community}/space/${space}/discussions`)
    cy.contains('Unread thread').click()
    cy.contains('p', 'Already read').should('exist')
    cy.wait('@trackVisit')

    // In the same session the discussion is still in memory.
    cy.go('back')
    cy.contains('h1', 'Unread thread').should('not.exist')
    cy.then(() => {
      reply('First new reply')
      reply('Second new reply')
    })
    cy.contains('Unread thread').click()
    expectAtTop('First new reply')
    cy.contains('[role="separator"]', 'New comments').next().should('contain', 'First new reply')
    cy.wait('@trackVisit')

    // After a page load it comes from the copy saved in the browser.
    cy.then(() => {
      reply('Third new reply')
      reply('Fourth new reply')
    })
    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}`)
    expectAtTop('Third new reply')
  })

  for (const [slow, url] of [
    ['discussion', DISCUSSION],
    ['comments', COMMENTS],
  ]) {
    it(`opens at the first unread reply when the ${slow} answer last`, () => {
      cy.visit(`/g/community/${community}/space/${space}/discussions`)
      cy.contains('Unread thread').should('be.visible')
      cy.then(() => {
        reply('First new reply')
        reply('Second new reply')
      })
      cy.intercept('GET', url, (request) => {
        request.on('response', (response) => {
          response.setDelay(1000)
        })
      })
      cy.contains('Unread thread').click()
      expectAtTop('First new reply')
    })
  }

  /** A reply taller than the screen, by the other member. */
  function reply(title: string) {
    cy.task('requestAsUser', {
      user: personas.secondMember.email,
      path: '/api/v2/document/GP Comment',
      body: {
        reference_doctype: 'GP Discussion',
        reference_name: discussion,
        content: `<p>${title}</p>${'<p>More text.</p>'.repeat(40)}`,
      },
    })
  }

  function expectAtTop(text: string) {
    cy.contains('p', text).should(($el) => {
      expect($el[0].getBoundingClientRect().top, `top of "${text}"`).to.be.within(0, 250)
    })
  }
})
