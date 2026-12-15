/**
 * Visibility tiers of communities and spaces, and how the UI shows them. Mirrors
 * gameplan/visibility.py.
 *
 * - Public (spaces only): anyone on the internet, no account needed, when the space's
 *   community is General.
 * - General: everyone signed in except guests; for a space in a Member Access community,
 *   that community's members. A General community can hold Public spaces.
 * - Member Access: only people on the member list.
 */

import { isAnonymousVisitor, publicAccessEnabled } from '@/utils/publicAccess'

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

/**
 * The mark a space carries in lists and headers: a lock for Member Access, an earth for
 * Public while the site allows public reading. General, the default, carries none, and a
 * visitor who is not signed in sees no earth: everything they can open is public.
 */
export function audienceIcon(value?: string | null): 'lucide-lock' | 'lucide-earth' | null {
  const tier = visibilityTier(value)
  if (tier === VISIBILITY_MEMBER_ACCESS) return 'lucide-lock'
  if (tier === VISIBILITY_PUBLIC && publicAccessEnabled() && !isAnonymousVisitor()) {
    return 'lucide-earth'
  }
  return null
}

/** The tooltip for an `audienceIcon`. */
export function audienceLabel(value?: string | null): string {
  return audienceIcon(value) === 'lucide-earth' ? 'Public' : 'Member Access'
}

/** The community a space sits in, as far as describing the space's audience needs. */
export type CommunityContext =
  | { title?: string | null; visibility?: string | null }
  | null
  | undefined

/**
 * Who can read a record at `tier`, as every dialog and picker words it. A General space
 * is read by everyone its community lets in, so its description depends on the community.
 */
export function visibilityDescription(
  doctype: VisibilityDoctype,
  tier: Visibility,
  community?: CommunityContext,
): string {
  if (tier === VISIBILITY_PUBLIC) {
    return 'Anyone on the internet, no account needed. Search engines can list it.'
  }
  if (tier === VISIBILITY_MEMBER_ACCESS) {
    return doctype === 'GP Team'
      ? 'Only people added to this Community.'
      : 'Only people added to this Space.'
  }
  if (doctype === 'GP Project' && community && isMemberAccess(community.visibility)) {
    return `Every member of ${community.title || 'this Community'}.`
  }
  const everyone = 'Everyone signed in to Gameplan, except guests.'
  return doctype === 'GP Team' && publicAccessEnabled()
    ? `${everyone} Spaces in it can be made Public.`
    : everyone
}

/** Why a space cannot be Public in a community, or '' when it can. */
export function publicBlockedReason(community?: CommunityContext): string {
  if (!community || !isMemberAccess(community.visibility)) return ''
  const name = community.title || 'This Community'
  return `${name} is a Member Access Community. Only Spaces in a General Community can be Public.`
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
  community?: CommunityContext,
) {
  const tiers = tiersFor(doctype).filter(
    (tier) => tier !== VISIBILITY_PUBLIC || (isAdmin && !publicBlockedReason(community)),
  )
  return FORM_ORDER.filter((tier) => tiers.includes(tier)).map((tier) => ({
    label: tier,
    value: tier,
    description: visibilityDescription(doctype, tier, community),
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
    { label: `All active (${active.length})`, value: 'All' },
    ...tiersFor(doctype).map((tier) => ({
      label: `${tier} (${active.filter((record) => visibilityTier(record.visibility) === tier).length})`,
      value: tier,
    })),
    ...(archived ? [{ label: `Archived (${archived})`, value: 'Archived' }] : []),
  ]
}
