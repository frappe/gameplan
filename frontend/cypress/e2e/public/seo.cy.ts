import { resetData, type SeedIds } from '../../support/seed'

describe('Public search indexing', () => {
  let ids: SeedIds

  beforeEach(() => {
    resetData('public_space').then((seeded) => {
      ids = seeded
    })
    cy.clearCookies()
  })

  const CRAWLER = 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)'

  function threadPath() {
    return `/g/community/${ids.community}/space/${ids.space}/discussion/${ids.discussion}/${ids.discussion_slug}`
  }

  function blockScripts() {
    cy.intercept('GET', '**/assets/**/*.js', {
      body: '',
      headers: { 'content-type': 'text/javascript' },
    })
  }

  it('serves crawlers readable content, metadata and navigation before JavaScript runs', () => {
    blockScripts()
    // Every page the crawler opens, including the links it follows, carries its User-Agent.
    cy.intercept({ method: 'GET', pathname: /^\/g(\/|$)/ }, (req) => {
      req.headers['user-agent'] = CRAWLER
    })
    cy.visit(threadPath())
    cy.get('[data-public-content]').within(() => {
      cy.contains('h1', 'Welcome to Open Source').should('be.visible')
      cy.contains('Glad to be here.').should('be.visible')
      cy.contains('Ship it this week?').should('be.visible')
      cy.contains('a', 'Announcements').click()
    })
    cy.get('[data-public-content]').contains('a', 'Welcome to Open Source').should('be.visible')
    cy.get('link[rel="canonical"]')
      .should('have.attr', 'href')
      .and('include', `/space/${ids.space}/discussions`)
    cy.get('meta[property="og:title"]')
      .should('have.attr', 'content')
      .and('include', 'Announcements')
    cy.get('[data-public-content]').contains('a', 'All discussions').click()
    cy.get('[data-public-content] h1').should('have.text', 'All discussions')
    cy.get('[data-public-content]').contains('a', 'Welcome to Open Source').should('be.visible')
    cy.request(threadPath()).then(({ body, headers }) => {
      expect(headers['cache-control']).to.include('no-store')
      expect(body).to.include('name="description"')
      expect(body).not.to.match(/[\w.+-]+@example\.com/)
      expect(body).not.to.include('Members-only thread')
    })
  })

  it('gives a browser the metadata but not the unstyled page body', () => {
    blockScripts()
    cy.visit(threadPath())
    cy.get('[data-public-content]').should('not.exist')
    cy.get('meta[property="og:title"]').should('have.attr', 'content').and('include', 'Welcome')
  })

  it('opens All discussions once Vue starts', () => {
    cy.visit('/g')
    cy.location('pathname').should('eq', '/g/discussions')
    cy.contains('Welcome to Open Source').should('be.visible')
    cy.contains('Members-only thread').should('not.exist')
  })

  it('publishes only public URLs and redirects stale slugs', () => {
    cy.request('/gameplan_sitemap.xml').then(({ body, headers }) => {
      expect(headers['content-type']).to.include('xml')
      expect(body).to.include('<sitemapindex')
      expect(body).to.include('section=discussions')
    })
    cy.request('/gameplan_sitemap.xml?section=discussions&page=1').then(({ body }) => {
      expect(body).to.include(threadPath())
      expect(body).not.to.include(`/discussion/${ids.hidden_discussion}/`)
      expect(body).to.include('<lastmod>')
    })
    cy.request('/robots.txt').its('body').should('include', '/gameplan_sitemap.xml')
    cy.request({
      url: threadPath().replace(ids.discussion_slug!, 'old-title'),
      followRedirect: false,
    }).then(({ status, headers }) => {
      expect(status).to.eq(301)
      expect(headers.location).to.eq(threadPath())
    })
  })

  it('links to later replies with an indexable page URL', () => {
    let lastReply: string
    cy.login()
    cy.then(() =>
      cy.request({
        method: 'POST',
        url: '/api/method/frappe.client.insert_many',
        body: {
          docs: Array.from({ length: 50 }, (_, i) => ({
            doctype: 'GP Comment',
            reference_doctype: 'GP Discussion',
            reference_name: ids.discussion,
            content: `<p>SEO pagination reply ${i + 1}</p>`,
          })),
        },
      }),
    ).then(({ body }) => {
      lastReply = String(body.message[49])
    })
    cy.clearCookies()
    cy.visit(threadPath())
    cy.intercept('GET', '**/gameplan.public_lists.comments*start=50*').as('laterReplies')
    cy.contains('a', 'Next page').click()
    cy.location('search').should('eq', '?page=2')
    cy.get('.comments-timeline').should('be.visible')
    cy.wait('@laterReplies')
    cy.contains('SEO pagination reply 50').should('be.visible')
    cy.contains('Glad to be here.').should('not.exist')
    cy.get('link[rel="canonical"]').should('have.attr', 'href').and('include', '?page=2')
    cy.request({ url: threadPath() + '?page=2', headers: { 'user-agent': CRAWLER } })
      .its('body')
      .should('include', 'SEO pagination reply 50')
    cy.then(() =>
      cy.request({ url: threadPath() + `?comment=${lastReply}`, followRedirect: false }),
    ).then(({ status, headers }) => {
      expect(status).to.eq(301)
      expect(headers.location).to.eq(threadPath() + `?page=2&comment=${lastReply}`)
    })
  })
})
