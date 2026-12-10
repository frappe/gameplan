/**
 * What a discussion's timeline lists fetch and where they cache it. Shared by CommentsArea,
 * which fetches them, and offline downloads, which fills the same cache entries so a
 * downloaded discussion opens offline exactly as if it had been visited.
 */
import type { useList } from 'frappe-ui'
import type { GPActivity, GPComment, GPPoll } from '@/types/doctypes'

// The field list useList accepts for doctype T. frappe-ui does not export the options type.
type Fields<T extends { name: string }> = NonNullable<Parameters<typeof useList<T>>[0]['fields']>

export const COMMENT_FIELDS: Fields<GPComment> = [
  'name',
  'content',
  'owner',
  'creation',
  'modified',
  'edited_at',
  'deleted_at',
]

export const ACTIVITY_FIELDS: Fields<GPActivity> = ['name', 'user', 'action', 'data', 'creation']

/** What a poll card needs. Shared by the thread's polls and the opening post's poll. */
export const POLL_FIELDS: Fields<GPPoll> = [
  'name',
  'title',
  'anonymous',
  'multiple_answers',
  'creation',
  'owner',
  'stopped_at',
  'comment',
  'opening_post',
  { options: ['name', 'title', 'idx', 'percentage'] },
  { votes: ['user', 'option'] },
]

export function commentsCacheKey(doctype: string, name: string) {
  return ['Comments', doctype, name]
}

export function activitiesCacheKey(doctype: string, name: string) {
  return ['Activities', doctype, name]
}

export function pollsCacheKey(discussion: string) {
  return ['Polls', discussion]
}

/** The poll written into the opening post, kept apart from the thread's polls. */
export function openingPollCacheKey(discussion: string) {
  return ['Opening Poll', discussion]
}
