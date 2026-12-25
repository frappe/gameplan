import { userId } from '../../support/personas'
import { resetData } from '../../support/seed'

// One happy path: member2 mentions member in a reply, member's bell badge picks it up,
// and "Mark all as read" clears both the list and the badge. Who gets notified (and
// who must not) is the backend suite's job — gameplan/tests/features/test_notifications.py.
describe('Notifications', () => {
  let community: string
  let space: string
  let discussion: string

  beforeEach(() => {
    // member2 replies to member's discussion, mentioning member.
    resetData('space_with_discussion', 'secondMember').then((ids) => {
      community = String(ids.community)
      space = String(ids.space)
      discussion = String(ids.discussion)
    })
  })

  it('badges a mention, lists it, and clears it with mark all as read', () => {
    cy.intercept('GET', `/api/v2/document/GP%20Discussion/${discussion}`).as('getDiscussion')
    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}`)
    cy.wait('@getDiscussion')

    cy.intercept({ method: 'POST', url: '/api/v2/document/GP%20Comment', times: 1 }).as('comment')
    cy.button('Add a comment').click()
    // Click the editor to settle focus before typing — the auto-focus races the
    // just-mounted ProseMirror view and drops the first keystroke. The mention
    // suggestion list filters on label prefix, so "@Member" offers only Member
    // (not "Second Member"), and {enter} accepts the highlighted entry.
    cy.get('[contenteditable=true]').should('be.visible').click().type('Please take a look ')
    cy.get('[contenteditable=true]').type('@Member{enter}', { delay: 100 })
    cy.then(() => {
      cy.get(`[contenteditable=true] [data-type="mention"][data-id="${userId('member')}"]`).should(
        'exist',
      )
    })
    cy.button('Submit').click()
    cy.wait('@comment').then(({ response }) => {
      expect(response?.body.data.content).to.contain(`data-id="${userId('member')}"`)
    })

    // member lands on an unread badge in the rail. `switchUser` (not `loginAs`) because
    // member2's page is still loaded: its in-flight requests would otherwise re-set the
    // `sid` cookie back to member2 and boot the next visit as the wrong user.
    cy.switchUser('member')
    // The count is a `useCall` GET, so its URL carries a (here empty) query string —
    // hence the trailing glob.
    cy.intercept('GET', '**/gameplan.api.unread_notifications*').as('unreadCount')
    cy.visit('/g/')
    cy.wait('@unreadCount').its('response.statusCode').should('eq', 200)
    cy.get('button[aria-label="Notifications, 1 unread"]').should('exist').click()

    // ... which opens onto the mention itself
    cy.contains('Second Member mentioned you in a post')
      .should('be.visible')
      .closest('a')
      .within(() => cy.contains('Welcome thread').should('be.visible'))

    // marking everything read empties the list and drops the badge
    cy.intercept('POST', '**/gameplan.api.mark_all_notifications_as_read*').as('markAllAsRead')
    cy.button('Mark all as read').click()
    cy.dialog('button:contains("Mark all as read")').click()
    cy.wait('@markAllAsRead')

    cy.contains("You're caught up").should('be.visible')
    cy.contains('Second Member mentioned you in a post').should('not.exist')
    cy.get('button[aria-label="Notifications, 1 unread"]').should('not.exist')
    cy.get('button[aria-label="Notifications"]').should('exist')
  })
})
