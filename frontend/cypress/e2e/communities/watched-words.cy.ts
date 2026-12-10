import { resetData, type SeedIds } from '../../support/seed'

function settings(ids: SeedIds) {
  cy.visit(`/g/community/${ids.community}/moderation`)
  cy.contains('button', /^Watched words$/).click()
}
function rule(ids: SeedIds, action: string, word: string) {
  cy.request('POST', '/api/method/gameplan.watched_words.add', {
    community: ids.community,
    action,
    word,
  })
}
function thread(ids: SeedIds) {
  cy.visit(`/g/community/${ids.community}/space/${ids.space}/discussion/${ids.discussion}`)
  cy.contains('h1', 'Welcome thread').should('be.visible')
}
function editPost(text: string) {
  cy.selectDropdownOption('Discussion options', 'Edit')
  cy.get('[contenteditable=true]').should('have.length', 1).click().type(`{selectall}${text}`)
  cy.contains('button', /^\s*Save\s*$/).click()
}

describe('Watched words', () => {
  it('previews and imports CSV, adds a manual rule, tests matching, and exports CSV', () => {
    resetData('space_with_discussion').then((ids) => {
      settings(ids)
      cy.get('button[aria-label="Import and export"]').click()
      cy.contains('[role="menuitem"]', 'Download sample CSV').should('be.visible')
      cy.get('body').type('{esc}')
      cy.request(
        '/api/method/gameplan.watched_words.download?community=' + ids.community + '&sample=1',
      )
        .its('headers.content-type')
        .should('include', 'text/csv')
      cy.get('input[type=file]').selectFile(
        {
          contents: Cypress.Buffer.from(
            'word,rule,case_sensitive\nspamword,Block,no\n"buy, now",Block,yes\nSPAMWORD,Block,no\n',
          ),
          fileName: 'words.csv',
          mimeType: 'text/csv',
        },
        { force: true },
      )
      cy.get('[role=dialog]')
        .should('contain.text', '2 new rules')
        .and('contain.text', '1 duplicates skipped')
      cy.request(
        '/api/method/gameplan.watched_words.rules?community=' + ids.community + '&action=Block',
      )
        .its('body.message.items')
        .should('have.length', 0)
      cy.get('[role=dialog]').contains('button', 'Import 2 rules').click()
      cy.contains('Watched words imported').should('be.visible')
      cy.get('input[aria-label="Word or phrase"]').type('forbiddenphrase')
      cy.contains('button', /^Add$/).click()
      // The rule picker changes a word's rule in place, in the one list.
      cy.get('[aria-label="Rule for forbiddenphrase"]').should('contain.text', 'Block')
      cy.contains('span', 'forbiddenphrase').should('be.visible')
      cy.contains('button', /^Test rules$/).click()
      cy.get('[role=dialog] textarea').type('SPAMWORD')
      cy.get('[role=dialog]')
        .contains('button', /^Test$/)
        .click()
      cy.get('[role=dialog]').contains('div', 'Block').should('contain.text', 'spamword')
      cy.get('body').type('{esc}')
      cy.request('/api/method/gameplan.watched_words.download?community=' + ids.community).then(
        ({ body }) => {
          expect(body)
            // The export quotes every field, so "buy, now" survives a round trip.
            .to.include('"word","rule","case_sensitive"')
            .and.include('"spamword","Block","no"')
            .and.include('forbiddenphrase')
        },
      )
    })
  })

  it('blocks a member submission and keeps its editable draft', () => {
    resetData('space_with_discussion').then((ids) => {
      rule(ids, 'Block', 'forbiddenphrase')
      cy.switchUser('secondMember')
      cy.visit(`/g/community/${ids.community}/new-discussion?spaceId=${ids.space}`)
      cy.get('textarea[placeholder="Title"]').type('Blocked content')
      cy.get('[contenteditable=true]').click().type('forbiddenphrase')
      cy.contains('button:visible', /^\s*Publish\s*$/).click()
      cy.contains('Remove the blocked words or phrases: forbiddenphrase').should('be.visible')
      cy.get('[contenteditable=true]').should('contain.text', 'forbiddenphrase')
      cy.location('pathname').should('include', 'new-discussion')
    })
  })

  it('keeps the reply buttons still for a blocked reply, and clears the error on Discard', () => {
    resetData('space_with_discussion').then((ids) => {
      rule(ids, 'Block', 'forbiddenphrase')
      cy.switchUser('secondMember')
      thread(ids)
      cy.button('Add a comment').click()
      cy.get('[contenteditable=true]').click().type('forbiddenphrase')
      cy.button('Discard').then(($discard) => {
        const top = $discard[0].getBoundingClientRect().top
        cy.button('Submit').click()
        cy.contains('Remove the blocked words or phrases: forbiddenphrase').should('be.visible')
        cy.button('Discard').should(($after) => {
          expect($after[0].getBoundingClientRect().top).to.equal(top)
        })
      })
      cy.button('Discard').click()
      cy.button('Discard comment').click()
      cy.button('Add a comment').click()
      cy.contains('Remove the blocked words or phrases').should('not.exist')
    })
  })

  it('censors ordinary API/page reads while the author edits the original', () => {
    resetData('space_with_discussion').then((ids) => {
      cy.request('PUT', `/api/v2/document/GP Discussion/${ids.discussion}`, {
        content: '<p>secretword</p>',
      })
      rule(ids, 'Censor', 'secretword')
      cy.switchUser('member')
      thread(ids)
      cy.contains('p', '■■■■■■■■■■').should('be.visible')
      cy.request(
        `/api/v2/document/GP Discussion?fields=["content"]&filters={"name":"${ids.discussion}"}`,
      ).then(({ body }) => {
        expect(body.data[0].content).to.include('■■■■■■■■■■').and.not.include('secretword')
        expect(body.data[0]).not.to.have.property('_watched_project')
      })
      cy.request(
        `/api/v2/document/GP Discussion?fields=["content as body"]&filters={"name":"${ids.discussion}"}`,
      )
        .its('body.data.0.body')
        .should('include', '■■■■■■■■■■')
      editPost('secretword refined')
      cy.contains('p', '■■■■■■■■■■ refined').should('be.visible')
      cy.request(
        `/api/method/gameplan.watched_word_edits.original?doctype=GP Discussion&name=${ids.discussion}`,
      )
        .its('body.message.content')
        .should('include', 'secretword refined')
    })
  })

  it('holds an edit privately and applies it to the same post after approval', () => {
    resetData('space_with_discussion').then((ids) => {
      rule(ids, 'Require approval', 'reviewme')
      cy.switchUser('member')
      thread(ids)
      editPost('reviewme proposed edit')
      cy.contains('Edit submitted for moderator approval').should('be.visible')
      cy.contains('p', 'Seed content').should('be.visible')
      cy.switchUser('admin')
      cy.visit(`/g/community/${ids.community}/moderation`)
      cy.contains('button', /^Approvals$/).click()
      cy.contains('[data-testid="moderation-row"]', 'Welcome thread').should('contain.text', 'Edit')
      cy.contains('button', /^Review$/).click()
      cy.get('[role=dialog]')
        .contains('button:not([role=combobox])', /^Approve$/)
        .click()
      cy.contains('No pending submissions').should('be.visible')
      thread(ids)
      cy.contains('p', 'reviewme proposed edit').should('be.visible')
    })
  })

  it('shows automatic flags in the existing report queue', () => {
    resetData('space_with_discussion').then((ids) => {
      rule(ids, 'Flag', 'checkthis')
      cy.switchUser('secondMember')
      cy.request('POST', '/api/method/gameplan.approvals.submit', {
        doctype: 'GP Comment',
        request_key: 'auto-flag-ui',
        discussion: String(ids.discussion),
        content: '<p>checkthis</p>',
      })
      cy.switchUser('admin')
      cy.visit(`/g/community/${ids.community}/moderation`)
      cy.contains('button', /^Reports$/).click()
      cy.contains('button', /^Review$/).click()
      cy.get('[role=dialog]').contains('Automatic watched-word rule').should('be.visible')
    })
  })
})

it('queues a reply edit and preserves its published original', () => {
  resetData('space_with_discussion').then((ids) => {
    cy.switchUser('member')
    cy.request('POST', '/api/v2/document/GP Comment', {
      reference_doctype: 'GP Discussion',
      reference_name: ids.discussion,
      content: '<p>Original reply for editing</p>',
    }).then(({ body }) => {
      const comment = String(body.data.name)
      cy.switchUser('admin')
      cy.request('POST', '/api/method/gameplan.watched_words.add', {
        community: ids.community,
        action: 'Require approval',
        word: 'reviewreply',
      })
      cy.switchUser('member')
      cy.visit(`/g/community/${ids.community}/space/${ids.space}/discussion/${ids.discussion}`)
      cy.get(`[data-id="${comment}"] button[aria-label="Comment options"]`).click()
      cy.contains('[role="menuitem"]', /^Edit$/).click()
      cy.get('[contenteditable=true]').click().type('{selectall}reviewreply proposed edit')
      cy.contains('button', /^\s*Submit\s*$/).click()
      cy.contains('Edit submitted for moderator approval').should('be.visible')
      cy.contains('p', 'Original reply for editing').should('be.visible')
      cy.request(`/api/v2/document/GP Comment/${comment}`)
        .its('body.data.content')
        .should('include', 'Original reply for editing')
    })
  })
})
