import { resetData, type SeedIds } from '../../support/seed'

function openReports(ids: SeedIds) {
  cy.switchUser('admin')
  cy.visit(`/g/moderation?community=${ids.community}&tab=review&queue=reports`)
}

describe('Selecting reports', () => {
  it('steps through the selected reports with a separate decision for each', () => {
    resetData('space_with_discussion').then((ids) => {
      cy.request('POST', '/api/v2/document/GP Comment', {
        reference_doctype: 'GP Discussion',
        reference_name: ids.discussion,
        content: '<p>Second reported post</p>',
      }).then(({ body }) => {
        cy.switchUser('secondMember')
        const targets = [
          ['GP Discussion', ids.discussion],
          ['GP Comment', body.data.name],
        ]
        for (const [doctype, name] of targets) {
          cy.request('POST', '/api/method/gameplan.reporting.submit', {
            doctype,
            name: String(name),
            reason: 'Spam',
          })
        }
      })
      openReports(ids)
      cy.get('[aria-label="Select this page"]').click()
      cy.contains('button', 'Review selected').click()
      cy.get('[role="dialog"]').contains('1 of 2').should('be.visible')
      cy.get('[role="dialog"]').contains('button', 'Confirm').click()
      cy.get('[role="dialog"]').contains('2 of 2').should('be.visible')
      cy.get('[role="dialog"] button[aria-label="Previous selected review"]').click()
      cy.get('[role="dialog"]').contains('Dismiss by').should('be.visible')
      cy.get('[role="dialog"] button[aria-label="Next selected review"]').click()
      cy.get('[role="dialog"] [role="combobox"]').click()
      cy.contains('[role="option"]', 'Hide').click()
      cy.get('[role="dialog"]').contains('button', 'Confirm').click()
      cy.get('[role="dialog"]').should('not.exist')
      cy.contains('No pending reports').should('be.visible')
    })
  })

  it('keeps selections across pages and caps them at 50', () => {
    resetData('space_with_discussion').then((ids) => {
      cy.intercept('POST', '**/gameplan.reporting.queue', (req) => {
        const start = Number(req.body.start || 0)
        req.reply({
          message: {
            items: Array.from({ length: 40 }, (_, i) => ({
              name: `review-${start + i}`,
              reference_doctype: 'GP Discussion',
              reference_name: String(start + i),
              report_count: 1,
              report_reasons: [{ reason: 'Spam', count: 1 }],
              last_reported_at: '2026-10-23 10:00:00',
            })),
            has_more: start === 0,
          },
        })
      }).as('queuePage')
      openReports(ids)
      cy.wait('@queuePage')
      cy.get('[aria-label="Select this page"]').scrollIntoView().click()
      cy.contains('40 of 50 selected').should('be.visible')
      cy.contains('button', /^Next$/)
        .scrollIntoView()
        .click()
      cy.wait('@queuePage')
      cy.get('[aria-label="Select this page"]').should('be.disabled')
      for (let i = 0; i < 10; i++) cy.get('input[aria-label^="Select discussion"]').eq(i).check()
      cy.contains('50 of 50 selected').scrollIntoView().should('be.visible')
      cy.get('input[aria-label^="Select discussion"]').eq(10).should('be.disabled')
      cy.contains('button', /^Previous$/)
        .scrollIntoView()
        .click()
      cy.wait('@queuePage')
      cy.get('input[aria-label^="Select discussion"]:checked').should('have.length', 40)
      cy.get('[aria-label="Select this page"]').scrollIntoView().click()
      cy.contains('10 of 50 selected').should('be.visible')
      cy.contains('button', 'Clear selection').click()
      cy.contains('Select reports to review them together').should('be.visible')
    })
  })
})
