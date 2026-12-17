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

/**
 * How the UI names a tier. The stored value stays "Member Access"; people read
 * "Members only".
 */
export function tierLabel(tier: Visibility): string {
  return tier === VISIBILITY_MEMBER_ACCESS ? 'Members only' : tier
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
 * The audience a space is called out with, as a sidebar group and in the reply box:
 * Member Access, or Public while the site allows public reading. General, the default,
 * is not called out, and a visitor who is not signed in is never told: everything they
 * can open is public.
 */
export function notableAudience(
  value?: string | null,
): typeof VISIBILITY_PUBLIC | typeof VISIBILITY_MEMBER_ACCESS | null {
  const tier = visibilityTier(value)
  if (tier === VISIBILITY_MEMBER_ACCESS) return VISIBILITY_MEMBER_ACCESS
  if (tier === VISIBILITY_PUBLIC && publicAccessEnabled() && !isAnonymousVisitor()) {
    return VISIBILITY_PUBLIC
  }
  return null
}

/**
 * Spaces as the sidebar and the phone Spaces sheet group them: General ones first, under no
 * heading of their own, then "Public", then "Members only", so the list says who can read
 * them without marking each row. Empty groups are dropped, and a visitor who is not signed in gets one
 * list with no headings (see `notableAudience`). Order within a group is kept.
 */
export function groupSpacesByAudience<T extends { visibility?: string | null }>(
  spaces: readonly T[],
): { label: string; spaces: T[] }[] {
  const groups = [
    { label: '', spaces: [] as T[] },
    { label: tierLabel(VISIBILITY_PUBLIC), spaces: [] as T[] },
    { label: tierLabel(VISIBILITY_MEMBER_ACCESS), spaces: [] as T[] },
  ]
  for (const space of spaces) {
    const audience = notableAudience(space.visibility)
    groups[
      audience === VISIBILITY_PUBLIC ? 1 : audience === VISIBILITY_MEMBER_ACCESS ? 2 : 0
    ].spaces.push(space)
  }
  return groups.filter((group) => group.spaces.length)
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
    return 'Anyone on the internet, no account needed.'
  }
  if (tier === VISIBILITY_MEMBER_ACCESS) {
    return 'Only people you add.'
  }
  if (doctype === 'GP Project' && community && isMemberAccess(community.visibility)) {
    return `Every member of ${community.title || 'this Community'}.`
  }
  const everyone = 'Everyone in Gameplan, except guests.'
  return doctype === 'GP Team' && publicAccessEnabled()
    ? `${everyone} Spaces in it can be made Public.`
    : everyone
}

/** Why a space cannot be Public in a community, or '' when it can. */
export function publicBlockedReason(community?: CommunityContext): string {
  if (!community || !isMemberAccess(community.visibility)) return ''
  const name = community.title || 'This Community'
  return `${name} is Members only, so its Spaces cannot be Public.`
}

/**
 * The tiers a creation form offers, in the same order as the visibility dialog. Only a
 * Gameplan Admin may create a Public space, so it is left out for anyone else, and shown
 * disabled inside a Member Access community, where the server refuses it. A disabled option
 * keeps its usual description and carries the reason in `disabledReason`, for the form to
 * show below the options: text inside a disabled option is dimmed too far to read.
 */
export function creatableVisibilityOptions(
  doctype: VisibilityDoctype,
  isAdmin: boolean,
  community?: CommunityContext,
) {
  return tiersFor(doctype)
    .filter((tier) => tier !== VISIBILITY_PUBLIC || isAdmin)
    .map((tier) => {
      const blocked = tier === VISIBILITY_PUBLIC ? publicBlockedReason(community) : ''
      return {
        value: tier,
        label: tierLabel(tier),
        disabled: Boolean(blocked),
        disabledReason: blocked,
        description: visibilityDescription(doctype, tier, community),
      }
    })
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
      label: `${tierLabel(tier)} (${active.filter((record) => visibilityTier(record.visibility) === tier).length})`,
      value: tier,
    })),
    ...(archived ? [{ label: `Archived (${archived})`, value: 'Archived' }] : []),
  ]
}
