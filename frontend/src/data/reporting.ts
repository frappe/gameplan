import type { GPPoll } from '@/types/doctypes'
import { useSessionUser } from './users'
import { joinedSpaces, type Space } from './spaces'
import { isCommunityBanned, isGuest } from '@/utils/permissions'
import { isAnonymousVisitor } from '@/utils/publicAccess'

export function canReport(
  content:
    | {
        owner?: string | null
        hidden_at?: string | null
        spam_removed_at?: string | null
        deleted_at?: string | null
      }
    | null
    | undefined,
  space: Space | null | undefined,
) {
  const user = useSessionUser()
  return Boolean(
    content &&
      space &&
      !isAnonymousVisitor() &&
      user.name !== content.owner &&
      !content.hidden_at &&
      !content.spam_removed_at &&
      !content.deleted_at &&
      !isCommunityBanned(space.team, user) &&
      (!isGuest(user) || joinedSpaces.data?.includes(String(space.name))),
  )
}

export type Review = {
  name: string
  community?: string | null
  reference_doctype: string
  reference_name: string
  discussion_title?: string
  author?: string
  report_count: number
  last_reported_at: string
  report_reasons: { reason: string; count: number }[]
  report_weight?: number
  auto_hidden?: 0 | 1
  decision?: string
}
export type ReviewDetails = {
  review: {
    status: string
    decision?: string
    decision_note?: string
    decided_by?: string
    decided_at?: string
    report_weight?: number
    auto_hidden?: 0 | 1
    report_count: number
  }
  auto_hide: { active: boolean; threshold: number }
  current: {
    doctype: string
    discussion_title: string
    title?: string
    content: string
    version: string
    owner: string
    discussion: string
    project: string
    auto_hidden?: 0 | 1
  }
  reports: {
    name: string
    owner: string
    creation: string
    reason: string
    note: string
    automatic_rule?: number
    weight?: number
  }[]
  evidence: { name: string; reported_title?: string; reported_content: string } | null
  polls: GPPoll[]
  has_more: boolean
}
