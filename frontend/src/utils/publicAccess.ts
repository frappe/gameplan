/**
 * People who are not signed in, reading a public space.
 *
 * The server decides what they may read and cleans what it sends them
 * (gameplan/public_payload.py): authors arrive as profile handles, never emails, and there
 * are no member lists, voters or reactors. This module only decides what the app shows them.
 */

import { computed, type ComputedRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'

/** Whether nobody is signed in. Read from the cookie so data modules can ask at import time. */
export function isAnonymousVisitor(): boolean {
  return !getSessionUserFromCookie()
}

export function getSessionUserFromCookie(): string | null {
  const cookies = new URLSearchParams(document.cookie.split('; ').join('&'))
  const user = cookies.get('user_id')
  return user === 'Guest' ? null : user
}

/** Whether this site lets people who are not signed in read Public spaces. */
export function publicAccessEnabled(): boolean {
  return Boolean(window.public_access_enabled)
}

/** Whether the current visitor is reading the public view of the app. */
export function isPublicVisitor(): boolean {
  return isAnonymousVisitor() && publicAccessEnabled()
}

function currentPath(path?: string) {
  if (path) return path
  const { pathname, search, hash } = window.location
  return pathname + search + hash
}

/** Frappe's login page, returning to `path` (or the current page) afterwards. */
export function loginUrl(path?: string): string {
  return '/login?redirect-to=' + encodeURIComponent(currentPath(path))
}

/**
 * `loginUrl()` for the page on screen, kept current as the visitor navigates. Use it in
 * templates: `loginUrl()` reads the address once, so a link rendered before an in-app
 * navigation would return the visitor to the page they left.
 */
export function useLoginUrl(): ComputedRef<string> {
  const route = useRoute()
  const router = useRouter()
  // `href` carries the router base (/g), the query and the hash.
  return computed(() => loginUrl(router.resolve(route.fullPath).href))
}

/**
 * The list endpoint the public view reads `doctype` from, or '' for frappe-ui's default.
 * frappe's own list route refuses anonymous visitors for Gameplan doctypes; these clean
 * every row (gameplan/public_lists.py).
 */
export function publicListUrl(
  doctype: 'GP Team' | 'GP Project' | 'GP Comment' | 'GP Poll',
): `/${string}` | undefined {
  // No URL keeps useList on its default document endpoint.
  if (!isAnonymousVisitor()) return undefined
  const endpoint = {
    'GP Team': 'communities',
    'GP Project': 'spaces',
    'GP Comment': 'comments',
    'GP Poll': 'polls',
  }[doctype]
  return `/api/v2/method/gameplan.public_lists.${endpoint}`
}

export const PUBLIC_PAGE_SIZE = 50

/**
 * The first row of the public page a visitor is on, from `?page=`. Pass the route's
 * `query.page` to follow in-app navigation; without it, the address bar is read once.
 */
export function publicPageStart(
  pageParam: unknown = new URLSearchParams(window.location.search).get('page'),
): number {
  if (!isAnonymousVisitor()) return 0
  const value = typeof pageParam === 'string' && pageParam ? pageParam : '1'
  const page = /^\d{1,6}$/.test(value) ? Number(value) : 1
  return Math.max(0, page - 1) * PUBLIC_PAGE_SIZE
}

export function publicPageLink(direction: -1 | 1): string {
  const page = publicPageStart() / PUBLIC_PAGE_SIZE + 1 + direction
  return window.location.pathname + (page > 1 ? `?page=${page}` : '')
}
