import { userId, type PersonaName } from '../../support/personas'
import { resetData } from '../../support/seed'

// The profile page and its customize editor, as a member walks them. The checklist ticks a
// field exactly when its card is in the layout, edits stay local until the one Save, and the
// profile page renders what the editor showed.
//
// Packing, drag geometry, the customize draft and staged profile edits run as unit tests in
// tests/profile-bento.test.mjs. Permissions and the save path live in test_profiles.py, and
// the Unsplash proxy's error and topic cases in test_unsplash.py.

const coverImage = '/assets/frappe/images/background.png'
const avatarImage = '/assets/frappe/images/default-avatar.png'
const defaultCardOrder = ['cover', 'avatar', 'full-name', 'bio', 'about']

const unsplashPhoto = {
  id: 'abc123',
  width: 4000,
  height: 3000,
  thumb_url: coverImage,
  url: 'https://images.unsplash.com/photo-abc123?w=1080',
  alt: 'a desk by a window',
  photographer_name: 'A Photographer',
  photographer_url: 'https://unsplash.com/@aphotographer?utm_source=gameplan&utm_medium=referral',
  photo_url: 'https://unsplash.com/photos/abc123?utm_source=gameplan&utm_medium=referral',
  download_location: 'https://api.unsplash.com/photos/abc123/download?ixid=xyz',
}

describe('Profile customize', () => {
  let memberProfile: string
  let outsiderProfile: string

  beforeEach(() => {
    // The editor aside, which holds the checklist and the value controls, only exists from `md` up.
    cy.viewport(1280, 1000)
    resetData('space_with_discussion')
    // Still Administrator here, who may write every profile.
    profileNameFor('outsider').then((name) => (outsiderProfile = name))
    profileNameFor('member').then((name) => {
      memberProfile = name
      setProfileFields(name, {
        bio: 'Async first, with written decisions.',
        readme: '<p>I look after the docs nobody else wants to write.</p>',
        image: avatarImage,
        cover_image: coverImage,
      })
    })
  })

  it('customizes the layout and a bound value, and the profile page matches', () => {
    cy.loginAs('member')
    visitCustomize()

    expectCardOrder(defaultCardOrder)
    for (const field of ['cover_image', 'image', 'full_name', 'bio', 'readme']) {
      checklistRow(field).should('be.checked')
    }
    cy.get('[data-profile-default-layout-notice]').should('be.visible')
    headerSaveButton().should('be.disabled')

    // Unticking removes the card; removing the card in the grid unticks the row.
    checklistRow('cover_image').uncheck()
    card('cover').should('not.exist')
    card('about').find('button[aria-label="Remove profile card"]').click({ force: true })
    checklistRow('readme').should('not.be.checked')
    checklistRow('readme').check()
    expectCardOrder(['avatar', 'full-name', 'bio', 'about'])

    // Up is the row above, not the top of the layout; right is one place later in the list.
    moveCard('about', 'ArrowUp')
    expectCardOrder(['about', 'avatar', 'full-name', 'bio'])
    moveCard('avatar', 'ArrowRight')
    expectCardOrder(['about', 'full-name', 'avatar', 'bio'])
    announcement().should('contain.text', 'Avatar moved to position 3 of 4')

    // A bound value is edited in the panel and held until Save, like the layout.
    cy.intercept('PUT', '**/api/v2/document/GP%20User%20Profile/*').as('saveProfile')
    cy.intercept('POST', '**/method/*save_my_bento_cards').as('saveLayout')
    card('bio').click()
    panelField('bio').clear().type('Now writing docs before code.')
    card('bio').should('contain.text', 'Now writing docs before code.')
    cy.get('@saveProfile.all').should('have.length', 0)

    headerSaveButton().click()
    cy.wait('@saveProfile').its('request.body.bio').should('equal', 'Now writing docs before code.')
    cy.wait('@saveLayout').its('response.statusCode').should('equal', 200)
    cy.contains('Profile saved').should('be.visible')
    headerSaveButton().should('be.disabled')
    cy.get('[data-profile-default-layout-notice]').should('not.exist')

    cy.then(() => cy.visit(`/g/people/${memberProfile}`))
    expectCardOrder(['about', 'full-name', 'avatar', 'bio'])
    card('bio').should('contain.text', 'Now writing docs before code.')

    // Restoring asks first, and puts the computed default back behind its notice.
    visitCustomize()
    cy.intercept('POST', '**/method/*reset_my_bento_cards').as('resetLayout')
    cy.get('button[data-profile-restore-default-layout]').click()
    cy.get('[role="dialog"]').contains('button', 'Restore default').click()
    cy.wait('@resetLayout').its('response.statusCode').should('equal', 200)
    expectCardOrder(defaultCardOrder)
    cy.get('[data-profile-default-layout-notice]').should('be.visible')
    cy.then(() => profileField(memberProfile, 'layout_customized')).should('equal', 0)
  })

  it('sets the cover from Unsplash and reports the download on the pick', () => {
    // Our proxy is stubbed: CI must never call api.unsplash.com.
    cy.intercept('GET', '**/api/v2/method/gameplan.unsplash.search_photos*', {
      body: { data: { configured: true, total: 1, photos: [unsplashPhoto] } },
    }).as('search')
    cy.intercept('POST', '**/api/v2/method/gameplan.unsplash.track_download', {
      body: { data: { configured: true, tracked: true } },
    }).as('track')
    cy.intercept('PUT', '**/api/v2/document/GP%20User%20Profile/*').as('saveProfile')

    cy.loginAs('member')
    visitCustomize()
    // Only the cover offers Unsplash.
    card('avatar').click()
    cy.get('button[data-profile-unsplash-open]').should('not.exist')
    card('cover').click()
    cy.get('button[data-profile-unsplash-open]').click()
    cy.wait('@search').its('request.query').should('deep.include', { query: '', topic: 'featured' })

    cy.get('[data-unsplash-search]').type('desk')
    cy.wait('@search').its('request.query').should('deep.include', { query: 'desk', topic: '' })
    // Attribution is on screen before anything is picked, as Unsplash requires.
    cy.contains('a', 'A Photographer')
      .should('have.attr', 'href')
      .and('include', 'utm_source=gameplan')
    cy.get('@track.all').should('have.length', 0)

    cy.get('button[data-unsplash-photo="abc123"]').click()
    cy.wait('@track')
      .its('request.body.download_location')
      .should('equal', unsplashPhoto.download_location)
    cy.get('[data-unsplash-picker]').should('not.exist')
    card('cover').find('img').should('have.attr', 'src', unsplashPhoto.url)
    cy.get('@saveProfile.all').should('have.length', 0)

    headerSaveButton().click()
    cy.wait('@saveProfile').its('request.body.cover_image').should('equal', unsplashPhoto.url)
    cy.then(() => profileField(memberProfile, 'cover_image')).should('equal', unsplashPhoto.url)
  })

  it('shows visitors no editing, and an empty profile its empty state', () => {
    cy.loginAs('secondMember')
    cy.then(() => cy.visit(`/g/people/${memberProfile}`))
    expectCardOrder(defaultCardOrder)
    card('bio').should('contain.text', 'Async first, with written decisions.')
    cy.get('[data-profile-card-edit]').should('not.exist')
    cy.get('header button[aria-label="Edit profile"]').should('not.exist')

    // The old About tab is a card now.
    cy.then(() => cy.visit(`/g/people/${memberProfile}/about`))
    cy.location('pathname').should('equal', `/g/people/${memberProfile}`)
    cy.contains('button', 'About').should('not.exist')

    // `outsider` has a name and nothing else, which is not worth a grid.
    cy.then(() => cy.visit(`/g/people/${outsiderProfile}`))
    cy.get('[data-profile-empty-state]')
      .should('contain.text', 'has not filled in their profile')
      .find('button')
      .should('not.exist')
    cy.get('article[data-profile-card-id]').should('not.exist')

    cy.switchUser('outsider')
    cy.then(() => cy.visit(`/g/people/${outsiderProfile}`))
    cy.get('[data-profile-empty-state]')
      .should('contain.text', 'Your profile is empty')
      .contains('button', 'Customize')
  })
})

/** The `GP User Profile` name, which is also the `:personId` route param. */
function profileNameFor(persona: PersonaName) {
  return cy
    .then(() =>
      cy.request({
        url: '/api/v2/document/GP User Profile',
        qs: {
          filters: JSON.stringify([['user', '=', userId(persona)]]),
          fields: JSON.stringify(['name']),
        },
      }),
    )
    .then(({ body }) => body.data[0].name as string)
}

/** Write profile fields as Administrator, who may edit any profile. */
function setProfileFields(profile: string, values: Record<string, string>) {
  return cy.request({
    method: 'PUT',
    url: `/api/v2/document/GP User Profile/${encodeURIComponent(profile)}`,
    body: values,
  })
}

function profileField(profile: string, fieldname: string) {
  return cy
    .request({
      url: '/api/v2/document/GP User Profile',
      qs: {
        filters: JSON.stringify([['name', '=', profile]]),
        fields: JSON.stringify([fieldname]),
      },
    })
    .then(({ body }) => body.data[0][fieldname])
}

function visitCustomize() {
  cy.visit('/g/profile/customize')
  // The panel and the grid both mount once the bento call resolves.
  return cy.get('[data-profile-info-checklist]').should('be.visible')
}

function checklistRow(field: string) {
  return cy.get(`input[data-profile-bound-field="${field}"]`)
}

function card(cardId: string) {
  return cy.get(`article[data-profile-card-id="${cardId}"]`)
}

function panelField(field: string) {
  return cy.get(`[data-profile-panel-field="${field}"]`)
}

/** The one Save on this screen, which commits the layout and staged profile values together. */
function headerSaveButton() {
  return cy.get('button[data-profile-save]')
}

/** The live region the grid speaks a keyboard reorder through. */
function announcement() {
  return cy.get('[data-profile-reorder-announcement]')
}

/**
 * Wait until the page renders exactly this order. Inside `should`, so the query re-runs
 * until a reorder that lands a tick later is on screen.
 */
function expectCardOrder(expected: string[]) {
  return cy.get('article[data-profile-card-id]').should(($cards) => {
    expect($cards.toArray().map((element) => element.dataset.profileCardId)).to.deep.equal(expected)
  })
}

/**
 * Move a card with the keyboard, reaching it the way a person does: pressed, not focused by
 * hand. The grid cancels the default on pointerdown to own the drag, which also cancels the
 * focus, so it has to give the card focus itself. Events are built in the app's own realm.
 */
function moveCard(cardId: string, key: string) {
  const element = (win: Window) =>
    win.document.querySelector(`article[data-profile-card-id="${cardId}"]`) as HTMLElement
  cy.window().then((win) => {
    const rect = element(win).getBoundingClientRect()
    const point = { clientX: rect.left + rect.width / 2, clientY: rect.top + rect.height / 2 }
    const pointer = { ...point, bubbles: true, cancelable: true, pointerId: 1, isPrimary: true }
    element(win).dispatchEvent(new win.PointerEvent('pointerdown', { ...pointer, buttons: 1 }))
    element(win).dispatchEvent(new win.PointerEvent('pointerup', pointer))
    element(win).dispatchEvent(new win.MouseEvent('click', { ...point, bubbles: true }))
  })
  return cy.window().then((win) => {
    element(win).dispatchEvent(
      new win.KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }),
    )
  })
}
