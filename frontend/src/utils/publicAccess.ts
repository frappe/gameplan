import { computed, watch, type ComputedRef } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { call } from 'frappe-ui'
import { sessionUserFromCookie } from '@/utils/sessionCookie'

export const PUBLIC_PAGE_SIZE = 50

export function isAnonymousVisitor(): boolean {
  return !sessionUserFromCookie()
}

export function publicAccessEnabled(): boolean {
  return Boolean(window.public_access_enabled)
}

export function isPublicVisitor(): boolean {
  return isAnonymousVisitor() && publicAccessEnabled()
}

export function loginUrl(path?: string): string {
  const target = path || window.location.pathname + window.location.search + window.location.hash
  return '/login?redirect-to=' + encodeURIComponent(target)
}

export function useLoginUrl(): ComputedRef<string> {
  const route = useRoute()
  const router = useRouter()
  return computed(() => loginUrl(router.resolve(route.fullPath).href))
}

const PUBLIC_LIST_ENDPOINTS = {
  'GP Team': 'communities',
  'GP Project': 'spaces',
  'GP Comment': 'comments',
  'GP Poll': 'polls',
} as const

export function publicListUrl(
  doctype: keyof typeof PUBLIC_LIST_ENDPOINTS,
): `/${string}` | undefined {
  if (!isAnonymousVisitor()) return undefined
  return `/api/v2/method/gameplan.public_lists.${PUBLIC_LIST_ENDPOINTS[doctype]}`
}

export function publicPageStart(
  pageParam: unknown = new URLSearchParams(window.location.search).get('page'),
): number {
  if (!isAnonymousVisitor()) return 0
  const value = typeof pageParam === 'string' && pageParam ? pageParam : '1'
  const page = /^\d{1,6}$/.test(value) ? Number(value) : 1
  return Math.max(0, page - 1) * PUBLIC_PAGE_SIZE
}

export function loadAllPublicPages(list: {
  isFinished: boolean
  hasNextPage: boolean
  loading: boolean
  error: unknown
  next: () => unknown
}) {
  if (!isAnonymousVisitor()) return
  watch(
    () => [list.isFinished, list.hasNextPage] as const,
    ([isFinished, hasNextPage]) => {
      if (isFinished && hasNextPage && !list.loading && !list.error) list.next()
    },
  )
}

export async function fetchDoc<T>(doctype: string, name: string): Promise<T | null> {
  if (isAnonymousVisitor()) {
    const response = await fetch(
      `/api/v2/document/${encodeURIComponent(doctype)}/${encodeURIComponent(name)}`,
    )
    return response.ok ? ((await response.json()).data as T) : null
  }
  return await call<T>('frappe.client.get', { doctype, name })
}
