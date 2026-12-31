import { resetData } from '../../support/seed'

// Polls live in two places: in a discussion's opening post and inside a comment. Both are
// the same block and card. A single-answer poll is a radiogroup, where a second pick
// replaces the first; a multiple-answer poll is a row of independent checkboxes.
describe('Poll lifecycle', () => {
  let community: string
  let space: string
  let discussion: string
  let discussionSlug: string

  beforeEach(() => {
    resetData('space_with_discussion', 'member').then((ids) => {
      community = String(ids.community)
      space = String(ids.space)
      discussion = String(ids.discussion)
      discussionSlug = String(ids.discussion_slug)
    })
  })

  it('publishes a poll in an opening post, and another member votes, changes and retracts', () => {
    let pollSaved = false
    cy.intercept(/\/api\/v2\/document\/GP%20Draft/, (req) => {
      if (JSON.stringify(req.body ?? {}).includes('Pizza')) pollSaved = true
    })
    cy.visit(`/g/community/${community}/new-discussion`)

    cy.get('textarea[placeholder="Title"]').type('Team lunch')
    cy.get('[contenteditable=true]').click().type('Friday is on the company.')
    cy.contains('button', 'Select space').click()
    cy.get('[role="option"]').contains('General').click()

    cy.iconButton('Poll').click()
    // An unfinished poll blocks publishing, as it blocks submitting a comment.
    cy.button('Publish').should('be.disabled')
    labelledInput('Question').should('be.focused').type('Lunch?')
    cy.get('input[placeholder="Option 1"]').type('Pizza')
    cy.get('input[placeholder="Option 2"]').type('Salad')
    // A post holds one poll.
    cy.iconButton('Poll').should('be.disabled')
    cy.wrap(null).should(() => expect(pollSaved, 'poll autosaved').to.be.true)

    cy.intercept('GET', '/api/v2/document/GP%20Discussion/*').as('getDiscussion')
    cy.button('Publish').click()
    cy.url().should('match', /\/discussion\/\d+/)
    cy.wait('@getDiscussion')
      .its('response.body.data.content')
      .should('match', /Friday is on the company[\s\S]*data-poll="\d+"/)

    // The server keeps the poll out of the thread, so the card shows once, in the post.
    cy.contains('Lunch?').should('be.visible')
    cy.get('[data-poll-option="Pizza"]').should('have.length', 1)

    cy.intercept('POST', '/api/v2/document/GP%20Poll/*/method/submit_vote').as('submitVote')
    cy.intercept('POST', '/api/v2/document/GP%20Poll/*/method/retract_vote').as('retractVote')
    cy.url().then((url) => {
      cy.switchUser('secondMember')
      cy.visit(url)
    })
    cy.get('[role="radiogroup"]').should('have.length', 1)
    cy.get('[data-poll-option] input[type="checkbox"]').should('not.exist')
    pollChoice('Salad').click()
    cy.wait('@submitVote').its('request.body.option').should('equal', 'Salad')
    pollChoice('Salad').should('have.attr', 'aria-checked', 'true')
    cy.contains('1 vote').should('exist')
    assertShare('Salad', '100%')

    // Picking the other option replaces the answer: still one vote, nothing retracted.
    pollChoice('Pizza').click()
    cy.wait('@submitVote').its('request.body.option').should('equal', 'Pizza')
    cy.contains('1 vote').should('exist')
    pollChoice('Salad').should('have.attr', 'aria-checked', 'false')
    pollChoice('Pizza').should('have.attr', 'aria-checked', 'true')
    assertShare('Salad', '0%')
    assertShare('Pizza', '100%')

    // The vote is stored on the poll in the post.
    cy.reload()
    pollChoice('Pizza').should('have.attr', 'aria-checked', 'true')
    cy.contains('1 vote').should('exist')

    // A radio cannot clear itself, so leaving the poll unanswered goes through the
    // Retract vote button under the options.
    cy.contains('button', 'Retract vote').click()
    cy.dialog('button:contains("Retract vote")').click()
    cy.wait('@retractVote')
    pollChoice('Pizza').should('have.attr', 'aria-checked', 'false')
    cy.contains('0 votes').should('exist')
  })

  it('creates a multiple-answer poll in a comment, toggles answers, and an admin stops it', () => {
    let poll: string

    cy.intercept('GET', `/api/v2/document/GP%20Discussion/${discussion}`).as('getDiscussion')
    cy.intercept('POST', '/api/v2/document/GP%20Poll/*/method/submit_vote').as('submitVote')
    cy.intercept('POST', '/api/v2/document/GP%20Poll/*/method/retract_vote').as('retractVote')
    cy.intercept('POST', '/api/v2/document/GP%20Poll/*/method/stop_poll').as('stopPoll')
    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}`)
    cy.wait('@getDiscussion')

    cy.intercept({ method: 'POST', url: '/api/v2/document/GP%20Comment', times: 1 }).as(
      'createComment',
    )
    cy.button('Add a comment').click()
    cy.get('[contenteditable=true]').should('be.visible').click().type('Before the poll')
    cy.iconButton('Poll').click()

    labelledInput('Question').type('Ship on Friday?')
    cy.get('input[placeholder="Option 1"]').type('Yes')
    cy.get('input[placeholder="Option 2"]').type('No')
    labelledCheckbox('Multiple answers').check()
    labelledCheckbox('Anonymous').should('be.disabled')
    cy.iconButton('Poll').should('be.disabled')
    cy.get('[contenteditable=true] > p').last().click().type('After the poll')
    cy.button('Submit').click()
    cy.wait('@createComment').then(({ response }) => {
      expect(response?.body.data.content).to.match(
        /Before the poll[\s\S]*data-poll="\d+"[\s\S]*After the poll/,
      )
    })

    cy.contains('Ship on Friday?').should('be.visible')
    cy.contains('p', 'Before the poll').should('be.visible')
    cy.contains('p', 'After the poll').should('be.visible')
    cy.contains('0 answers from 0 people').should('exist')

    // Each answer is a real checkbox: it is independently keyboard reachable,
    // exposes its checked state, and posts the option through the v2 doc method.
    pollAnswer('Yes').focus().type(' ')
    cy.wait('@submitVote').then(({ request }) => {
      expect(request.body.option).to.equal('Yes')
      const match = request.url.match(/GP(?:%20| )Poll\/([^/]+)\/method/)
      expect(match, 'poll method URL').to.not.be.null
      poll = decodeURIComponent(match![1])
    })
    pollAnswer('No').check()
    cy.wait('@submitVote').its('request.body.option').should('equal', 'No')

    cy.contains('2 answers from 1 person').should('exist')
    // A percentage is a share of the people who voted, not of the answer rows, so the
    // one voter who picked both options puts both at 100%. On "select all that apply"
    // the shares are meant to add up to more than 100%.
    assertShare('Yes', '100%')
    assertShare('No', '100%')

    // Deselecting one checkbox retracts only that option.
    pollAnswer('Yes').uncheck()
    cy.wait('@retractVote').its('request.body.option').should('equal', 'Yes')
    cy.contains('1 answer from 1 person').should('exist')
    pollAnswer('Yes').should('not.be.checked')
    pollAnswer('No').should('be.checked')
    assertShare('Yes', '0%')
    assertShare('No', '100%')

    // A second member answers from a session of their own. Live delivery of the tally is
    // the realtime spec's job; a reload shows that the answer counts.
    cy.then(() => {
      cy.task('requestAsUser', {
        user: 'member2@example.com',
        path: `/api/v2/document/GP Poll/${poll}/method/submit_vote`,
        body: { option: 'Yes' },
      })
    })
    cy.reload()
    cy.contains('2 answers from 2 people').should('exist')

    // Moderators can stop polls they do not own.
    cy.switchUser('admin')
    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}`)
    cy.contains('Ship on Friday?').should('be.visible')
    pollAnswer('Yes').should('be.enabled')
    cy.get('button[aria-label="Poll options"]').should('not.exist')
    cy.selectDropdownOption('Comment options', 'End poll')
    cy.dialog('button:contains("End poll")').click()
    cy.wait('@stopPoll')

    cy.contains('Ended').should('exist')
    pollAnswer('Yes').should('be.disabled')
    cy.iconButton('Comment options').click()
    cy.get('[role="menuitem"]:visible').should('not.contain.text', 'End poll')
    cy.get('body').type('{esc}')
  })

  it('changes and retracts an anonymous vote, and keeps the choice across a reload', () => {
    cy.request({
      method: 'POST',
      url: '/api/v2/document/GP%20Poll',
      body: {
        title: 'Pick a launch day',
        discussion,
        anonymous: 1,
        options: [{ title: 'Monday' }, { title: 'Friday' }],
      },
    })

    cy.intercept('POST', '/api/v2/document/GP%20Poll/*/method/submit_vote').as('submitVote')
    cy.intercept('POST', '/api/v2/document/GP%20Poll/*/method/retract_vote').as('retractVote')
    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}`)
    cy.contains('Pick a launch day').should('be.visible')
    cy.contains('Anonymous').should('exist')

    pollChoice('Monday').click()
    cy.wait('@submitVote').its('request.body.option').should('equal', 'Monday')
    cy.get('[role="dialog"]').should('not.exist')
    pollChoice('Monday').should('have.attr', 'aria-checked', 'true')
    cy.contains('1 vote').should('exist')

    pollChoice('Friday').click()
    cy.wait('@submitVote').its('request.body.option').should('equal', 'Friday')
    pollChoice('Monday').should('have.attr', 'aria-checked', 'false')
    pollChoice('Friday').should('have.attr', 'aria-checked', 'true')
    cy.contains('1 vote').should('exist')

    cy.reload()
    cy.contains('Pick a launch day').should('be.visible')
    pollChoice('Friday').should('have.attr', 'aria-checked', 'true')
    pollChoice('Monday').should('have.attr', 'aria-checked', 'false')

    cy.contains('button', 'Retract vote').click()
    cy.dialog('button:contains("Retract vote")').click()
    cy.wait('@retractVote')
    pollChoice('Friday').should('have.attr', 'aria-checked', 'false')
    cy.contains('0 votes').should('exist')
  })

  // A poll is a post like any other, so it carries reactions too, and its author hears
  // about them.
  it('reacts to a poll, keeps the reaction across a reload, and notifies its author', () => {
    const EMOJI = '👍'
    let poll: string

    // The poll belongs to member2. Created before the first `cy.visit`, which is what
    // keeps `loginAs` safe and the request free of a session CSRF token.
    cy.loginAs('secondMember')
    cy.request({
      method: 'POST',
      url: '/api/v2/document/GP%20Poll',
      body: {
        title: 'Ship on Friday?',
        discussion,
        options: [{ title: 'Yes' }, { title: 'No' }],
      },
    }).then((response) => {
      poll = String(response.body.data.name)
    })
    cy.loginAs('member')

    cy.intercept('POST', '/api/v2/document/GP%20Poll/*/method/react').as('reactToPoll')
    cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}`)
    cy.contains('Ship on Friday?').should('be.visible')

    // Two reaction widgets are on the page, in document order: the discussion's own
    // above the timeline, the poll's inside it. Assert both are mounted before taking
    // `.last()`, or it can resolve to the discussion's while the poll's still renders.
    cy.get('button[aria-label="Add a reaction"]').should('have.length', 2)
    cy.get('button[aria-label="Add a reaction"]').last().click()
    cy.get(`button:contains("${EMOJI}"):visible`).click()
    cy.wait('@reactToPoll')
      .its('request.url')
      .should((url: string) => expect(url).to.contain(poll))

    // The pill separates emoji and count with a non-breaking space, so match on a
    // regex (\s covers U+00A0) rather than a literal space.
    const pill = new RegExp(`${EMOJI}\\s*1`)
    // Only the poll was reacted to, so exactly one pill exists on the page.
    const assertPollReactionShown = () =>
      cy
        .get('button')
        .filter((_, el) => pill.test(el.textContent ?? ''))
        .should('have.length', 1)

    assertPollReactionShown()
    cy.reload()
    cy.contains('Ship on Friday?').should('be.visible')
    assertPollReactionShown()

    // The poll author's bell entry names the poll and routes back to the discussion with
    // the poll query that scrolls the timeline to it.
    cy.switchUser('secondMember')
    cy.intercept('GET', '**/gameplan.api.unread_notifications*').as('unreadCount')
    cy.visit('/g/')
    cy.wait('@unreadCount')
    cy.get('button[aria-label="Notifications, 1 unread"]').click()
    cy.contains('Ship on Friday?').should('be.visible')
    cy.contains('Member reacted to your poll').should('be.visible').click()
    cy.location('pathname').should(
      'eq',
      `/g/community/${community}/space/${space}/discussion/${discussion}/${discussionSlug}`,
    )
    cy.location('search').should((search) => {
      expect(search).to.equal(`?poll=${poll}`)
    })
    cy.contains('Ship on Friday?').should('be.visible')
  })
})

function labelledInput(label: string) {
  return cy.contains('label', label).then(($label) => cy.get(`[id="${$label.attr('for')}"]`))
}

function labelledCheckbox(label: string) {
  return cy
    .get('label')
    .filter((_, element) => element.textContent?.trim() === label)
    .should('have.length', 1)
    .then(($label) => cy.get(`input[type="checkbox"][id="${$label.attr('for')}"]`))
}

/** An answer on a multiple-answer poll, where each option is an independent checkbox. */
function pollAnswer(label: string) {
  return cy.get(`input[type="checkbox"][aria-label="${label}"]`)
}

/** An answer on a single-answer poll, where the options are one radiogroup. */
function pollChoice(label: string) {
  return cy.get(`[role="radio"][aria-label="${label}"]`)
}

/**
 * Assert an option's share exactly. A substring match would not do: `contains('0%')`
 * also matches "100%", so the assertion that a retracted option drops to 0% could not
 * fail for the bug it exists to catch.
 *
 * The check goes in `should` so it re-runs. A vote lands in the aria state before the
 * shares are redrawn, so a share read once, straight after the radio has flipped, is
 * still the share the option had under the previous answer.
 */
function assertShare(label: string, share: string) {
  cy.get(`[data-poll-option="${label}"]`)
    .contains('span', /^\s*\d+%\s*$/)
    .should(($share) => expect($share.text().trim()).to.equal(share))
}
