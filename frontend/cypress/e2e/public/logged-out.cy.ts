// A logged-out visitor reads a public forum: the community, its public space, a thread
// and search, on a desktop and on a phone. What the server serves to crawlers, the sitemap
// and the 404s for private content are covered by the backend `test_public_*.py` suites.
//
// Requires gameplan_public_access_enabled: 1 on the disposable test site.
import { appSocket } from '../../support/realtime'
import { resetData, type SeedIds } from '../../support/seed'

const PERSONA_EMAILS = /[\w.+-]+@example\.com/

describe('Public spaces, logged out', () => {
  let ids: SeedIds

  beforeEach(() => {
    resetData('public_space').then((seeded) => {
      ids = seeded
    })
    // Search reads the index, which the seed does not build.
    cy.request('POST', '/api/method/gameplan.ui_test_helpers.rebuild_search_index')
    // resetData signs in as Administrator; a logged-out visitor has no session at all.
    cy.clearCookies()
  })

  function threadPath() {
    return `/g/community/${ids.community}/space/${ids.space}/discussion/${ids.discussion}/${ids.discussion_slug}`
  }

  it('browses the forum, reads a thread and searches it on a desktop', () => {
    let directoryRequests = 0
    cy.intercept('**/gameplan.api.get_user_info*', () => {
      directoryRequests++
    })

    // The forum opens on All discussions, and only public content is in it.
    cy.visit('/g')
    cy.location('pathname').should('eq', '/g/discussions')
    cy.contains('Welcome to Open Source').should('be.visible')
    cy.contains('Members-only thread').should('not.exist')

    // A visitor has no account to open; the shell offers Log in and hides member tools.
    cy.get('button[aria-label="Account menu"]').should('not.exist')
    cy.button('Log in').first().should('be.visible')
    cy.get('button[aria-label="Open Source"]').should('be.visible')
    cy.get('button[aria-label="Search"]').should('be.visible')
    cy.contains('Notifications').should('not.exist')
    cy.contains('Drafts').should('not.exist')
    cy.get('button[aria-label="Gameplan menu"]').click()
    cy.get('[role="menuitem"]:visible').should('have.length', 1).and('contain.text', 'About')
    cy.get('body').type('{esc}')
    cy.get('[role="menu"]').should('not.exist')

    // The community sidebar lists the public space and nothing a visitor cannot open.
    cy.visit(`/g/community/${ids.community}/discussions`)
    cy.get('.gameplan-desktop-shell').within(() => {
      cy.contains('Open Source').should('be.visible')
      cy.contains('Announcements').should('be.visible')
      cy.contains('General').should('not.exist')
      cy.contains('Core Team').should('not.exist')
      cy.get('button[aria-label="New space"]').should('not.exist')
      cy.get('button[aria-label="Sort spaces"]').should('not.exist')
    })
    // A profile change is announced to every open page. A visitor's must not answer it by
    // loading the member directory; the count below covers this too.
    appSocket().then((socket) => {
      const listeners = socket.listeners('gameplan:users_changed')
      expect(listeners, 'users_changed listeners').not.to.be.empty
      listeners.forEach((listener) => listener())
    })
    cy.scope('sidebar').contains('a', 'Announcements').click()
    cy.location('pathname').should('include', `/space/${ids.space}`)
    cy.contains('a', 'Welcome to Open Source').click()
    cy.location('pathname').should('include', `/discussion/${ids.discussion}`)
    cy.contains('Glad to be here.').should('be.visible')
    cy.then(() => expect(directoryRequests, 'member-directory requests').to.eq(0))

    // A fresh load of the thread: authors by name, and no email reaches the browser.
    cy.intercept('GET', '**/gameplan.public_lists.comments*').as('comments')
    cy.intercept('GET', '**/gameplan.public_lists.polls*').as('polls')
    cy.intercept('GET', '**/method/thread_reactions*').as('reactions')
    cy.intercept('GET', '**/api/v2/document/GP%20Discussion/*').as('discussion')
    cy.visit(threadPath())
    cy.window().its('public_access_enabled').should('eq', true)
    cy.contains('h1', 'Welcome to Open Source').should('be.visible')
    cy.contains('Ask @Second Member anything.').should('be.visible')
    cy.contains('Glad to be here.').should('be.visible')
    cy.contains('Second Member').should('be.visible')
    cy.contains('Second Member').closest('a').should('not.exist')
    cy.contains('button', '🎉').should('contain.text', '1')
    cy.contains('Ship it this week?').should('be.visible')
    cy.contains('100%').should('be.visible')
    cy.button('Log in to vote').should('be.visible')
    cy.contains('Log in to participate').scrollIntoView().should('be.visible')
    cy.get('[contenteditable="true"]').should('not.exist')
    for (const alias of ['@discussion', '@comments', '@polls', '@reactions']) {
      cy.wait(alias).then(({ response }) => {
        expect(response?.statusCode).to.eq(200)
        expect(JSON.stringify(response?.body)).not.to.match(PERSONA_EMAILS)
      })
    }
    cy.document().its('documentElement.outerHTML').should('not.match', PERSONA_EMAILS)

    // Logging in comes back to the thread.
    cy.button('Log in').first().click()
    cy.location('pathname').should('eq', '/login')
    cy.location('search').should('include', encodeURIComponent(threadPath()))

    // Search reuses the member page, without the author and tag filters.
    cy.intercept('GET', '**/gameplan.api.search_sqlite*').as('search')
    cy.visit('/g/search?q=Welcome')
    cy.wait('@search').then(({ response }) => {
      expect(response?.statusCode).to.eq(200)
      expect(response?.body.data.results).to.have.length(1)
      expect(JSON.stringify(response?.body)).not.to.match(PERSONA_EMAILS)
    })
    cy.contains('button', 'Author').should('not.exist')
    cy.contains('button', 'Tags').should('not.exist')
    cy.contains('a', 'Welcome to Open Source').click()
    cy.location('pathname').should('include', `/discussion/${ids.discussion}`)

    // Member pages still ask for a login.
    cy.visit('/g/people')
    cy.location('pathname').should('eq', '/login')
    cy.location('search').should('include', encodeURIComponent('/g/people'))
  })

  it('browses public spaces and finds a reply on a phone', () => {
    cy.viewport(390, 844)
    cy.visit(`/g/community/${ids.community}/discussions`)
    cy.get('header:visible').contains('a', 'Log in').should('have.attr', 'target', '_self')
    // The header's Log in is the only one: the tab bar does not repeat it.
    cy.get('a:visible').filter(':contains("Log in")').should('have.length', 1)

    cy.get('header:visible button').contains('All discussions').click()
    cy.get('[role="dialog"]').within(() => {
      cy.contains('Announcements').should('be.visible')
      cy.contains('Unread').should('not.exist')
      cy.contains('Participating').should('not.exist')
      cy.contains('Core Team').should('not.exist')
      cy.contains('Announcements').click()
    })
    cy.location('pathname').should('include', `/space/${ids.space}`)
    cy.get('header:visible button').contains('Announcements').click()
    cy.get('[role="dialog"]').contains('All discussions').should('be.visible')
    cy.get('body').type('{esc}')
    cy.get('[role="dialog"]').should('not.exist')

    cy.contains('[data-slot="mobile-nav-item"]', 'Search').click()
    cy.location('pathname').should('eq', '/g/search')
    cy.get('header:visible').button('Log in').should('be.visible')
    cy.get('input[aria-label="Search"]').type('Glad{enter}')
    cy.contains('a', 'Glad to be here.').should('be.visible').click()
    cy.location('pathname').should('include', `/discussion/${ids.discussion}`)
    cy.location('search').should('include', 'comment=')
    cy.contains('Log in to participate').scrollIntoView().should('be.visible')
  })

  it('opens later replies, with their polls, from the next page and from search', () => {
    const poll = JSON.stringify({
      title: 'Question in the later reply',
      options: [{ title: 'Yes' }, { title: 'No' }],
    }).replace(/"/g, '&quot;')
    cy.loginAs('admin')
    // A page holds 50 replies, so the last of these is on the second one.
    cy.then(() =>
      cy.request('POST', '/api/method/frappe.client.insert_many', {
        docs: Array.from({ length: 50 }, (_, i) => ({
          doctype: 'GP Comment',
          reference_doctype: 'GP Discussion',
          reference_name: ids.discussion,
          content:
            i === 49
              ? `<p>Borealreply</p><div data-type="poll" data-poll-draft="${poll}"></div>`
              : `<p>Earlier reply ${i + 1}</p>`,
        })),
      }),
    )
    cy.request('POST', '/api/method/gameplan.ui_test_helpers.rebuild_search_index')
    cy.clearCookies()

    const expectLaterReply = () => {
      cy.contains('Borealreply').should('be.visible')
      cy.contains('Question in the later reply').should('be.visible')
      cy.contains('Poll unavailable').should('not.exist')
      cy.contains('Glad to be here.').should('not.exist')
    }
    cy.then(() => cy.visit(threadPath()))
    cy.contains('Glad to be here.').should('be.visible')
    cy.contains('Borealreply').should('not.exist')
    cy.contains('a', 'Next page').click()
    cy.location('search').should('eq', '?page=2')
    expectLaterReply()

    cy.visit('/g/search?q=Borealreply')
    cy.contains('a', 'Borealreply').click()
    cy.location('search').should('include', 'page=2').and('include', 'comment=')
    expectLaterReply()
  })

  it('asks the server again instead of showing what an earlier visit loaded', () => {
    const title = 'Welcome to Open Source'
    cy.visit(`/g/community/${ids.community}/discussions`)
    cy.contains('a', title).should('be.visible')
    cy.visit('/g/search?q=Welcome')
    cy.contains('a', title).should('be.visible')

    cy.then(() =>
      cy.task('requestAsUser', {
        user: 'Administrator',
        path: `/api/v2/document/GP Project/${ids.space}/method/set_visibility`,
        body: { visibility: 'General' },
      }),
    )
    cy.reload()
    cy.contains('0 matches').should('be.visible')
    cy.contains(title).should('not.exist')

    // Hold the feed's answer back long enough for a stored copy to show, if there is one.
    cy.intercept('GET', '**/*gp_discussion.api.get_discussions*', (req) => {
      req.continue((response) => {
        response.setDelay(1000)
      })
    }).as('feed')
    let showedOldPost = false
    cy.visit('/g/discussions', {
      onBeforeLoad(win) {
        new win.MutationObserver(() => {
          showedOldPost ||= win.document.body?.textContent?.includes(title) ?? false
        }).observe(win.document, { childList: true, subtree: true })
      },
    })
    cy.wait('@feed')
    cy.contains(title).should('not.exist')
    cy.then(() => expect(showedOldPost, 'the stored post was shown').to.eq(false))
  })

  it('opens a public link whose Community and Space are missing from the first lists', () => {
    const path = `/g/community/${ids.community}/space/${ids.space}/discussions`
    const earlier = Array.from({ length: 999 }, (_, index) => ({
      name: `earlier-community-${index}`,
      title: `Earlier Community ${index}`,
      visibility: 'General',
      members: [],
    }))
    cy.intercept('GET', '**/gameplan.public_lists.communities*', (req) => {
      const start = new URL(req.url).searchParams.get('start')
      if (start === '999') req.alias = 'laterCommunities'
      req.reply(
        start === '999'
          ? {
              data: [{ ...earlier[0], name: ids.community, title: 'Open Source' }],
              has_next_page: false,
            }
          : { data: earlier, has_next_page: true },
      )
    })
    cy.intercept('GET', '**/gameplan.public_lists.spaces*', { data: [], has_next_page: false })
    cy.visit(path, {
      onBeforeLoad(win) {
        // Left by a member who used this browser: it must not hide spaces from a visitor.
        win.localStorage.setItem('gameplan:hideInactiveSpaces', 'true')
      },
    })
    cy.wait('@laterCommunities')
    cy.location('pathname').should('eq', path)
    cy.get('.gameplan-desktop-shell').contains('Open Source').should('be.visible')
    cy.get('.gameplan-desktop-shell').contains('Announcements').should('be.visible')
    cy.contains('a', 'Welcome to Open Source').should('be.visible')
  })

  it('names more than 100 authors, retrying a batch that fails', () => {
    const named = new Set<string>()
    let failed = false
    cy.intercept('GET', '**/gameplan.public_lists.comments*', (req) => {
      req.continue((res) => {
        const [comment] = res.body.data
        res.body.data = Array.from({ length: 101 }, (_, i) => ({
          ...comment,
          name: `profile-comment-${i}`,
          owner: `profile-author-${i}`,
        }))
        res.body.has_next_page = false
      })
    })
    cy.intercept('POST', '**/gameplan.api.get_public_user_info', (req) => {
      const handles: string[] = req.body.handles
      expect(handles.length).to.be.at.most(100)
      if (!failed) {
        failed = true
        return req.reply({ statusCode: 503, body: {} })
      }
      handles.forEach((handle) => named.add(handle))
      req.reply({
        body: { message: handles.map((handle) => ({ handle, full_name: `Name ${handle}` })) },
      })
    })
    cy.visit(threadPath())
    cy.contains('Name profile-author-100', { timeout: 15000 }).should('exist')
    cy.wrap(named).should((names) => {
      for (let i = 0; i < 101; i++) expect(names.has(`profile-author-${i}`)).to.eq(true)
    })
  })
})
