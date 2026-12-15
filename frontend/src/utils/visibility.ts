/**
 * Visibility tiers of communities and spaces, and how the UI shows them. Mirrors
 * gameplan/visibility.py.
 *
 * - Public (spaces only): anyone with the link, no account needed, when the space's
 *   community is General.
 * - General: any signed-in Gameplan user. A General community can hold Public spaces.
 * - Member Access: only people on the member list.
 */

import { publicAccessEnabled } from '@/utils/publicAccess'

export const VISIBILITY_PUBLIC = 'Public'
export const VISIBILITY_GENERAL = 'General'
export const VISIBILITY_MEMBER_ACCESS = 'Member Access'

export type Visibility =
  | typeof VISIBILITY_PUBLIC
  | typeof VISIBILITY_GENERAL
  | typeof VISIBILITY_MEMBER_ACCESS

export type CommunityVisibility = typeof VISIBILITY_GENERAL | typeof VISIBILITY_MEMBER_ACCESS

export type VisibilityDoctype = 'GP Team' | 'GP Project'
export type VisibilityFilter = 'All' | Visibility | 'Archived'
type VisibleRecord = { visibility?: string | null; archived_at?: string | null }

export const VISIBILITY_TIERS: readonly Visibility[] = [
  VISIBILITY_PUBLIC,
  VISIBILITY_GENERAL,
  VISIBILITY_MEMBER_ACCESS,
]

/** The tiers a record of `doctype` can take. A community is never Public itself. */
export function tiersFor(doctype: VisibilityDoctype): readonly Visibility[] {
  return doctype === 'GP Team' ? [VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS] : VISIBILITY_TIERS
}

/** `value` as a tier. Anything empty or unknown reads as Member Access, the strictest. */
export function visibilityTier(value?: string | null): Visibility {
  return value && VISIBILITY_TIERS.includes(value as Visibility)
    ? (value as Visibility)
    : VISIBILITY_MEMBER_ACCESS
}

/** Whether only the people on the member list may read something with this tier. */
export function isMemberAccess(value?: string | null): boolean {
  return visibilityTier(value) === VISIBILITY_MEMBER_ACCESS
}

export function visibilityIcon(value?: string | null) {
  const tier = visibilityTier(value)
  if (tier === VISIBILITY_PUBLIC) return 'lucide-earth'
  if (tier === VISIBILITY_GENERAL) return 'lucide-users'
  return 'lucide-lock'
}

/** What each tier means, as the UI explains it. */
export const VISIBILITY_DESCRIPTIONS: Record<Visibility, string> = {
  [VISIBILITY_PUBLIC]: 'Anyone with the link, no account needed',
  [VISIBILITY_GENERAL]: 'Any signed-in Gameplan user',
  [VISIBILITY_MEMBER_ACCESS]: 'Only people on the explicit member list',
}

/**
 * What a tier means for this doctype. A General community is read by signed-in users,
 * but the Public spaces in it are open to anyone, so its description says so.
 */
export function visibilityDescription(doctype: VisibilityDoctype, tier: Visibility): string {
  if (doctype === 'GP Team' && tier === VISIBILITY_GENERAL && publicAccessEnabled()) {
    return 'Any signed-in Gameplan user. Spaces in it can be made Public, for anyone with the link'
  }
  return VISIBILITY_DESCRIPTIONS[tier]
}

/** Why a space cannot be Public in a community, or '' when it can. */
export function publicBlockedReason(communityVisibility?: string | null): string {
  return isMemberAccess(communityVisibility)
    ? 'Only Spaces in a Community that all members can read can be Public.'
    : ''
}

// Creation forms lead with the default and keep the widest audience last.
const FORM_ORDER: readonly Visibility[] = [
  VISIBILITY_GENERAL,
  VISIBILITY_MEMBER_ACCESS,
  VISIBILITY_PUBLIC,
]

/**
 * The tiers a creation form offers. Only a Gameplan Admin may create a Public space; the
 * server refuses it from anyone else, and inside a Member Access community.
 */
export function creatableVisibilityOptions(
  doctype: VisibilityDoctype,
  isAdmin: boolean,
  communityVisibility?: string | null,
) {
  const tiers = tiersFor(doctype).filter(
    (tier) => tier !== VISIBILITY_PUBLIC || (isAdmin && !publicBlockedReason(communityVisibility)),
  )
  return FORM_ORDER.filter((tier) => tiers.includes(tier)).map((tier) => ({
    label: `${tier} — ${visibilityDescription(doctype, tier)}`,
    value: tier,
  }))
}

export function matchesVisibility(record: VisibleRecord, filter: VisibilityFilter) {
  if (filter === 'Archived') return Boolean(record.archived_at)
  return !record.archived_at && (filter === 'All' || visibilityTier(record.visibility) === filter)
}

export function visibilityFilterOptions(doctype: VisibilityDoctype, records: VisibleRecord[]) {
  const active = records.filter((record) => !record.archived_at)
  const archived = records.length - active.length
  return [
    { label: `All (${active.length})`, value: 'All' },
    ...tiersFor(doctype).map((tier) => ({
      label: `${tier} (${active.filter((record) => visibilityTier(record.visibility) === tier).length})`,
      value: tier,
    })),
    ...(archived ? [{ label: `Archived (${archived})`, value: 'Archived' }] : []),
  ]
}
