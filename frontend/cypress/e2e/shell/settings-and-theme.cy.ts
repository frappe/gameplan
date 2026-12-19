// The account and app menus, the theme switch, and the settings dialog's place in browser
// history.
//
// The settings dialog keeps its URLs, but it is a layer over a page, not a page of its
// own: browser history moves between pages and passes over it. Phones are the exception,
// because settings is an ordinary page there.
//
// index.html paints <html> before the app loads. Overscrolling shows that colour behind
// the app, so it has to follow every theme switch, not only the theme the page loaded with.
import { resetData } from '../../support/seed'

const pathIs = (path: string) => cy.location('pathname').should('equal', path)
const dialog = () => cy.get('[role="dialog"]:visible')
const dialogClosed = () => cy.get('[role="dialog"]:visible').should('not.exist')
const pageBackground = () => cy.document().its('documentElement.style.backgroundColor')

function chooseTheme(label: string) {
  cy.get('button[aria-haspopup=menu][aria-label^="Account menu"]').click()
  cy.contains('[role="menuitem"]', 'Toggle theme').click()
  cy.contains('[role="menuitem"]', label).click()
  cy.get('[role="menu"]').should('not.exist')
}

describe('Settings and theme', () => {
  beforeEach(() => {
    resetData('onboarded', 'member')
  })

  it('switches theme, opens settings from both menus, and keeps settings out of history', () => {
    cy.visit('/g', { onBeforeLoad: (win) => win.localStorage.setItem('theme', 'light') })
    cy.url().should('include', '/discussions')
    pageBackground().should('eq', 'rgb(255, 255, 255)')
    chooseTheme('Dark Mode')
    cy.document().its('documentElement').should('have.attr', 'data-theme', 'dark')
    pageBackground().should('eq', 'rgb(23, 23, 23)')
    chooseTheme('Light Mode')
    pageBackground().should('eq', 'rgb(255, 255, 255)')

    // The app switcher lists the installed apps.
    cy.iconButton('Gameplan menu').click()
    cy.contains('[role="menuitem"]', 'Apps').click()
    cy.contains('[role="menu"] a[href="/app"]', 'Desk').should('be.visible')
    cy.get('body').type('{esc}')
    cy.get('[role="menu"]').should('not.exist')

    cy.visit('/g/notifications')
    pathIs('/g/notifications')
    cy.visit('/g/people')
    pathIs('/g/people')

    // However many tabs were visited, one Back leaves the dialog, and Forward reopens it.
    cy.selectDropdownOption('Account menu', 'Settings')
    pathIs('/g/settings/profile')
    cy.contains('[role="dialog"]', 'User settings').should('be.visible')
    dialog().contains('[role="tab"]', 'Preferences').click()
    pathIs('/g/settings/preferences')
    dialog().contains('[role="tab"]', 'Notifications').click()
    pathIs('/g/settings/notifications')
    cy.go('back')
    pathIs('/g/people')
    dialogClosed()
    cy.go('forward')
    pathIs('/g/settings/notifications')
    dialog().should('be.visible')
    cy.go('back')
    pathIs('/g/people')
    dialogClosed()

    // Closed, the dialog does not come back on Back either.
    cy.selectDropdownOption('Gameplan menu', 'Settings')
    pathIs('/g/settings/profile')
    cy.contains('[role="dialog"]', 'User settings').should('be.visible')
    cy.get('body').type('{esc}')
    pathIs('/g/people')
    dialogClosed()
    cy.go('back')
    pathIs('/g/notifications')
    dialogClosed()

    // Opened cold, it closes to Home.
    cy.visit('/g/settings/preferences')
    dialog().should('be.visible')
    cy.get('body').type('{esc}')
    dialogClosed()
    cy.location('pathname').should('not.include', '/settings')
  })

  it('keeps ordinary page history on a phone', () => {
    cy.viewport('iphone-6')
    cy.visit('/g/more')
    cy.contains('Preferences').scrollIntoView().click()
    pathIs('/g/settings/preferences')
    cy.go('back')
    pathIs('/g/more')
  })
})
