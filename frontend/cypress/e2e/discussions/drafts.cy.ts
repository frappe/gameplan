import { personas } from '../../support/personas'
import { resetData } from '../../support/seed'

// Drafts as a member meets them: a new discussion and a reply each save while being written,
// show on the Drafts page, reopen where they were left, and go once posted. A shared draft
// link opens read-only for anyone but its owner.
//
// The races behind this — other tabs, other devices, lost connections, saves in flight,
// deleted drafts, emptied bodies and stalled lookups — run as unit tests against the real
// draft code in tests/draft-store.test.mjs. GP Draft permissions live in the backend suite.

// Autosave writes the GP Draft row: POST to create it, PUT for every later push. Matched by
// regex, because the doctype segment is percent-encoded ("GP%20Draft").
const DRAFT_WRITE = /\/api\/v2\/document\/GP%20Draft/
const MY_DRAFTS = /get_my_drafts/

describe('Drafts', () => {
  let community: string
  let space: string
  let discussion: string

  beforeEach(() => {
    resetData('space_with_discussion').then((ids) => {
      community = String(ids.community)
      space = String(ids.space)
      discussion = String(ids.discussion)
    })
  })

  const composer = () => cy.get('.ProseMirror').last()
  const title = () => cy.get('textarea[placeholder="Title"]')

  it('saves a new discussion while it is written, reopens it from Drafts, and publishes it', () => {
    cy.loginAs('member')
    const firstDraft = 'A first pass at the plan.'
    const editedDraft = 'The plan, ready to publish.'
    const saved = new Set<string>()
    cy.intercept(DRAFT_WRITE, (req) => {
      const body = JSON.stringify(req.body ?? {})
      for (const text of [firstDraft, editedDraft]) if (body.includes(text)) saved.add(text)
    })

    // The community's discussion list is the entry point to its composer.
    cy.then(() => cy.visit(`/g/community/${community}/discussions`))
    cy.button('New discussion').click()
    cy.url().should('include', `/community/${community}/new-discussion`)
    title().type('Quarterly plan')
    composer().click().type(firstDraft)
    // A draft is saved once it has a space to go to.
    cy.contains('button', 'Select space').click({ force: true })
    cy.get('[role="option"]').contains('Engineering').click()
    cy.location('search').should('match', /draft=[a-z0-9]{20}/)
    cy.wrap(saved).should((texts) => expect(Array.from(texts)).to.include(firstDraft))

    cy.intercept(MY_DRAFTS).as('myDrafts')
    cy.visit('/g/drafts')
    cy.wait('@myDrafts')
    cy.contains(firstDraft).should('be.visible')
    cy.contains('a', 'Quarterly plan').click()
    title().should('have.value', 'Quarterly plan')
    composer().should('contain.text', firstDraft).click().clear().type(editedDraft)
    // Publish builds the post from the saved row, so the edit has to be saved first.
    cy.wrap(saved).should((texts) => expect(Array.from(texts)).to.include(editedDraft))

    cy.button('Publish').click()
    cy.url().should('include', `/community/${community}/space/${space}/discussion/`)
    cy.contains('h1', 'Quarterly plan').should('be.visible')
    cy.contains(editedDraft).should('be.visible')

    cy.visit('/g/drafts')
    cy.wait('@myDrafts')
    cy.contains('Quarterly plan').should('not.exist')
  })

  it('keeps a draft whose publish fails, then publishes what is typed during the last save', () => {
    const PUBLISH = '**/gameplan.gameplan.doctype.gp_draft.gp_draft.publish_draft'
    cy.loginAs('member')
    cy.then(() =>
      cy.request('POST', '/api/v2/document/GP%20Draft', {
        type: 'Discussion',
        mode: 'New',
        title: 'Release notes',
        content: '<p>Saved body.</p>',
        project: space,
      }),
    ).then(({ body }) =>
      cy.visit(`/g/community/${community}/new-discussion?draft=${body.data.name}`),
    )
    composer().should('contain.text', 'Saved body.')

    cy.intercept({ method: 'POST', url: PUBLISH, times: 1 }, { statusCode: 500, body: {} }).as(
      'failedPublish',
    )
    cy.button('Publish').click()
    cy.wait('@failedPublish')
    cy.location('pathname').should('include', 'new-discussion')
    composer().should('contain.text', 'Saved body.')
    cy.button('Publish').should('be.enabled')

    // The post is built from the saved row. Hold a save open, so that the last words are
    // typed while Publish waits for it: that save does not carry them, so a second one must.
    const saves: string[] = []
    cy.intercept('PUT', DRAFT_WRITE, (req) => {
      saves.push(JSON.stringify(req.body))
      req.continue((res) => {
        res.setDelay(2000)
      })
    }).as('draftSave')
    composer().click().type('{moveToEnd} First edit.')
    cy.button('Publish').click()
    composer().type(' Late edit.')

    cy.location('pathname', { timeout: 20000 }).should('include', `/space/${space}/discussion/`)
    cy.contains('First edit. Late edit.').should('be.visible')
    cy.then(() => {
      expect(saves.length, 'draft saves').to.be.greaterThan(1)
      expect(saves[0], 'the save Publish waited for').not.to.include('Late edit.')
    })
  })

  it('keeps a reply as a draft, restores it from Drafts, and clears it once posted or discarded', () => {
    cy.loginAs('member')
    const reply = 'A half-written reply, saved as a draft.'
    cy.intercept('POST', '/api/v2/document/GP%20Draft').as('draftInsert')
    cy.intercept('POST', '/api/v2/document/GP%20Comment').as('comment')
    cy.intercept(MY_DRAFTS).as('myDrafts')

    cy.then(() => cy.visit(`/g/community/${community}/space/${space}/discussion/${discussion}`))
    cy.button('Add a comment').click()
    composer().click().type(reply)
    cy.wait('@draftInsert')

    // Listed as a reply, under the discussion it belongs to.
    cy.visit('/g/drafts')
    cy.wait('@myDrafts')
    cy.contains('Welcome thread').should('be.visible')
    cy.get('.lucide-reply').should('exist')
    cy.contains(reply).click()
    cy.url().should('include', `/space/${space}/discussion/${discussion}`)
    composer().should('contain.text', reply)

    // Posting the reply deletes its draft in the same request.
    cy.button('Submit').click()
    cy.wait('@comment').its('response.statusCode').should('eq', 200)
    cy.contains(reply).should('be.visible')
    cy.button('Add a comment').should('be.visible')

    // A reply emptied and discarded: the first discard fails, and the composer stays open
    // with what it holds until a retry goes through.
    cy.button('Add a comment').click()
    composer().click().type('Reply to discard')
    cy.wait('@draftInsert')
    composer().type('{selectall}{backspace}')
    cy.intercept(
      { method: 'DELETE', url: '**/api/v2/document/GP%20Draft/*', times: 1 },
      {
        statusCode: 503,
        body: { errors: [{ type: 'ValidationError', message: 'Discard temporarily unavailable' }] },
      },
    ).as('failedDiscard')
    cy.button('Discard').click()
    cy.wait('@failedDiscard')
    cy.contains('Discard temporarily unavailable').should('be.visible')
    composer().should('be.visible')
    cy.intercept('DELETE', '**/api/v2/document/GP%20Draft/*').as('discard')
    cy.button('Discard').click()
    cy.wait('@discard').its('response.statusCode').should('eq', 202)
    cy.button('Add a comment').should('be.visible')

    cy.visit('/g/drafts')
    cy.wait('@myDrafts')
    cy.contains(reply).should('not.exist')
    cy.contains('Reply to discard').should('not.exist')
  })

  it("opens another member's shared draft read-only and saves nothing for the reader", () => {
    const sharedTitle = 'Member draft shared by link'
    const sharedCode = 'const shared = true'
    const writes: string[] = []

    cy.loginAs('member')
    cy.then(() =>
      cy.request('POST', '/api/v2/document/GP%20Draft', {
        type: 'Discussion',
        mode: 'New',
        title: sharedTitle,
        // The editor rewrites code blocks on first render: a change the reader never made.
        content: `<p>Shared draft body.</p><pre><code>${sharedCode}</code></pre>`,
        project: space,
      }),
    )
      .its('body.data.name')
      .then((draftName) => {
        cy.clearCookies()
        cy.loginAs('secondMember')
        cy.intercept(DRAFT_WRITE, (req) => {
          if (req.method !== 'GET') writes.push(`${req.method} ${req.url}`)
        })
        cy.visit(`/g/community/${community}/new-discussion?draft=${draftName}`)
      })

    title().should('have.value', sharedTitle)
    cy.get('.ProseMirror').should('contain.text', sharedCode)
    cy.contains(`${personas.member.displayName}'s draft`).should('be.visible')
    title().should('be.disabled')
    cy.get('.ProseMirror').should('have.attr', 'contenteditable', 'false')
    cy.get('button[aria-haspopup="listbox"]:visible').should('be.disabled')
    cy.get('button:contains("Publish")').should('not.exist')
    cy.get('button[aria-label="Delete draft"]').should('not.exist')

    // Leaving pushes whatever a composer still holds, so this is where a stray save would go.
    cy.intercept(MY_DRAFTS).as('myDrafts')
    cy.visit('/g/drafts')
    cy.wait('@myDrafts')
    cy.contains(sharedTitle).should('not.exist')
    cy.wrap(writes).should('deep.equal', [])
    cy.request('/api/v2/document/GP%20Draft?fields=["name"]').its('body.data').should('be.empty')
  })
})
