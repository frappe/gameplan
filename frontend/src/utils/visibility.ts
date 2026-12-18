/** Visibility tiers and UI labels/descriptions. Mirrors gameplan/visibility.py. */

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

export type CommunityContext =
  | { title?: string | null; visibility?: string | null }
  | null
  | undefined

export const VISIBILITY_TIERS: readonly Visibility[] = [
  VISIBILITY_PUBLIC,
  VISIBILITY_GENERAL,
  VISIBILITY_MEMBER_ACCESS,
]

export function tiersFor(doctype: VisibilityDoctype): readonly Visibility[] {
  return doctype === 'GP Team' ? [VISIBILITY_GENERAL, VISIBILITY_MEMBER_ACCESS] : VISIBILITY_TIERS
}

export function visibilityTier(value?: string | null): Visibility {
  return value && VISIBILITY_TIERS.includes(value as Visibility)
    ? (value as Visibility)
    : VISIBILITY_MEMBER_ACCESS
}

export function tierLabel(tier?: string | null): string {
  const resolved = visibilityTier(tier)
  return resolved === VISIBILITY_MEMBER_ACCESS ? 'Members only' : resolved
}

export function isMemberAccess(value?: string | null): boolean {
  return visibilityTier(value) === VISIBILITY_MEMBER_ACCESS
}

const VISIBILITY_ICONS: Record<Visibility, string> = {
  [VISIBILITY_PUBLIC]: 'lucide-earth',
  [VISIBILITY_GENERAL]: 'lucide-users',
  [VISIBILITY_MEMBER_ACCESS]: 'lucide-lock',
}

export function visibilityIcon(value?: string | null) {
  return VISIBILITY_ICONS[visibilityTier(value)]
}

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

export function groupSpacesByAudience<T extends { visibility?: string | null }>(
  spaces: readonly T[],
): { label: string; spaces: T[] }[] {
  const groups = ['', tierLabel(VISIBILITY_PUBLIC), tierLabel(VISIBILITY_MEMBER_ACCESS)].map(
    (label) => ({ label, spaces: [] as T[] }),
  )
  for (const space of spaces) {
    const audience = notableAudience(space.visibility)
    groups[
      audience === VISIBILITY_PUBLIC ? 1 : audience === VISIBILITY_MEMBER_ACCESS ? 2 : 0
    ].spaces.push(space)
  }
  return groups.filter((group) => group.spaces.length)
}

export function visibilityDescription(
  doctype: VisibilityDoctype,
  tier: Visibility,
  community?: CommunityContext,
): string {
  if (tier === VISIBILITY_PUBLIC) return 'Anyone on the internet, no account needed.'
  if (tier === VISIBILITY_MEMBER_ACCESS) return 'Only people you add.'
  if (doctype === 'GP Project' && community && isMemberAccess(community.visibility)) {
    return `Every member of ${community.title || 'this Community'}.`
  }
  const everyone = 'Everyone in Gameplan, except guests.'
  return doctype === 'GP Team' && publicAccessEnabled()
    ? `${everyone} Spaces in it can be made Public.`
    : everyone
}

export function publicBlockedReason(community?: CommunityContext): string {
  if (!community || !isMemberAccess(community.visibility)) return ''
  return `${community.title || 'This Community'} is Members only, so its Spaces cannot be Public.`
}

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
