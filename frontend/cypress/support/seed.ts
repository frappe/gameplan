import { expectSignedInAs, rememberUserIds, unloadApp, type PersonaName } from './personas'

// Seed helper for the backend reset API (gameplan.ui_test_helpers.reset).
// Imported per-spec (not globally) so specs opt in to the new seeding flow.

export type Scenario =
  | 'onboarded'
  | 'space_with_discussion'
  | 'private_space_with_guest'
  | 'search_page'
  | 'two_communities'
  | 'unread_discussion'
  | 'public_space'

export interface SeedIds {
  /** Each persona's User ID by email; read one with `userId(persona)`. */
  users: Record<string, string>
  community?: string
  space?: string
  /** The empty auto-created General space, when the scenario's `space` is a named one. */
  general_space?: string
  second_space?: string
  private_space?: string
  discussion?: string
  discussion_slug?: string
  public_discussion?: string
  /** A discussion nobody signed out may read, in a space that is not public. */
  hidden_discussion?: string
  communities?: string[]
  spaces?: string[]
}

/**
 * Reset all Gameplan data, optionally seed a named scenario, and sign in as a persona.
 *
 * One call replaces the old login + clear_data + insert_many seeding dance: it wipes ALL
 * Gameplan data as Administrator, resets the persona users, seeds the requested scenario,
 * and leaves the browser signed in as `asPersona` (Administrator unless told otherwise).
 * The returned ids let a spec target the seeded records.
 *
 * @example
 * resetData('space_with_discussion', 'member').then(({ space, discussion }) => {
 *   // ... use space and discussion ids
 * })
 *
 * @param scenario - Optional scenario name to seed after the reset
 * @param asPersona - The persona the browser is signed in as afterwards
 */
export function resetData(
  scenario?: Scenario,
  asPersona: PersonaName = 'admin',
): Cypress.Chainable<SeedIds> {
  // Fail closed before the wipe. `reset` deletes every Gameplan row and every framework
  // `User` bar the personas on whichever site answers `baseUrl` — and host aliasing, a
  // `--site`-pinned server or a stale `default_site` can point that at a site with real
  // data. The task asks the responding site for its own name instead of trusting the URL.
  //
  // This lives here rather than in `support/e2e.ts` because it must run immediately
  // before the destructive call, not merely once per spec file. It is memoized per origin
  // in the Node task, so it costs one request per Cypress run, not one per test.
  cy.task('assertConfiguredSite')
  // Unloading aborts the previous page's requests, so none of them can land after the
  // login below and hand the old session's cookie back (see `switchUser`).
  unloadApp()
  // Seed outside the browser so late responses cannot replace the request's session.
  return cy
    .task<{ message: SeedIds }>('requestAsUser', {
      user: 'Administrator',
      path: '/api/method/gameplan.ui_test_helpers.reset',
      body: { scenario },
    })
    .then(({ message }) => {
      // The page is already unloaded, so this is `switchUser` without a second unload.
      rememberUserIds(message.users)
      cy.clearCookies()
      cy.loginAs(asPersona)
      return expectSignedInAs(asPersona).then(() => message)
    })
}

export interface Invitation {
  name: string
  email: string
  key: string
}

/**
 * The roles the seed endpoint will mint an invitation for.
 *
 * `Gameplan Admin` is deliberately absent: `gameplan.api.accept_invitation` is
 * `allow_guest` and GET-reachable, so an invitation for an admin role is a
 * self-service privilege escalation. The backend rejects it too.
 */
export type InvitableRole = 'Gameplan Member' | 'Gameplan Guest'

/**
 * Mint a pending invitation and return its key, so a spec can drive the
 * accept journey without going through the admin invite UI first.
 *
 * Signs the browser in as Administrator first, so switch personas afterwards (with
 * `cy.loginAs` before the first visit, `cy.switchUser` after it).
 */
export function createInvitation(
  email: string,
  role: InvitableRole = 'Gameplan Member',
): Cypress.Chainable<Invitation> {
  cy.login()
  return cy
    .request({
      method: 'POST',
      url: '/api/method/gameplan.ui_test_helpers.create_invitation',
      body: { email, role },
    })
    .then((response) => response.body.message as Invitation)
}
