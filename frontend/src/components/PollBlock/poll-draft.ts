import type { Editor } from '@tiptap/core'
import type { InjectionKey } from 'vue'
import type { useList } from 'frappe-ui'
import type { GPPoll } from '@/types/doctypes'
import type { Space } from '@/data/spaces'

export interface PollDraft {
  title: string
  options: Array<{ title: string }>
  anonymous: boolean
  multiple_answers: boolean
  /** When voting ends, in site time, or null for no end time. */
  stopped_at: string | null
}

export interface ThreadPolls {
  polls: Pick<ReturnType<typeof useList<GPPoll>>, 'data' | 'loading'> & { reload?: () => unknown }
  embeddedPolls?: Pick<ReturnType<typeof useList<GPPoll>>, 'data' | 'loading'> & {
    reload?: () => unknown
  }
  space: () => Space | null | undefined
  readOnlyMode: () => boolean
}

export const threadPollsKey: InjectionKey<ThreadPolls> = Symbol('threadPolls')

type Fields<T extends { name: string }> = NonNullable<Parameters<typeof useList<T>>[0]['fields']>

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

export function emptyPollDraft(): PollDraft {
  return {
    title: '',
    options: [{ title: '' }, { title: '' }],
    anonymous: false,
    multiple_answers: false,
    stopped_at: null,
  }
}

export function isPollDraftReady(draft?: PollDraft | null) {
  if (!draft) return false
  const filledOptions = draft.options.filter((option) => option.title.trim())
  return Boolean(draft.title.trim()) && filledOptions.length >= 2
}

export function hasPollBlock(editor: Editor) {
  let found = false
  editor.state.doc.descendants((node) => {
    if (node.type.name === 'pollBlock') found = true
    return !found
  })
  return found
}

export function contentHasPoll(html?: string | null) {
  return Boolean(html?.includes('data-type="poll"'))
}

export function pollDraftInContent(html?: string | null): PollDraft | null {
  if (!html?.includes('data-poll-draft')) return null
  const block = new DOMParser()
    .parseFromString(html, 'text/html')
    .querySelector('div[data-type="poll"][data-poll-draft]')
  return parseDraft(block?.getAttribute('data-poll-draft') ?? null)
}

export function postedPollInContent(html?: string | null): string | null {
  if (!html?.includes('data-poll=')) return null
  const block = new DOMParser()
    .parseFromString(html, 'text/html')
    .querySelector('div[data-type="poll"][data-poll]')
  return block?.getAttribute('data-poll') ?? null
}

export function parseDraft(value: string | null): PollDraft | null {
  if (!value) return null
  let draft
  try {
    draft = JSON.parse(value)
  } catch {
    return null
  }
  const valid =
    typeof draft?.title === 'string' &&
    Array.isArray(draft.options) &&
    draft.options.every((option: { title?: unknown } | null) => typeof option?.title === 'string')
  // Drafts saved before end times existed have no stopped_at.
  return valid ? ({ ...draft, stopped_at: draft.stopped_at ?? null } as PollDraft) : null
}
