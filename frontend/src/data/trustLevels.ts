// Site-wide trust levels that mirror Discourse (decisions D103 to D132). The server owns every
// rule; this file names the shapes it returns and turns requirements into short sentences.

export const LEVEL_NAMES = ['Level 0', 'Level 1', 'Level 2', 'Level 3', 'Level 4'] as const

export type LevelNumber = 0 | 1 | 2 | 3 | 4

export const levelDescriptions: Record<LevelNumber, string> = {
  0: 'Posts may need approval before others see them, and there are limits on posting at first.',
  1: 'Most Level 0 limits are lifted, with more posts allowed on the first day.',
  2: 'Can post twice as often, and gets more reactions, edits and reports each day.',
  3: 'No limits on links, images, files or mentions in a post. Can rename and move discussions where a Community allows it. Lost after a period without enough activity.',
  4: 'Only a global admin can give this level, from Manage users. Can also edit, close and pin posts where a Community allows it.',
}

export type Requirement = { key: string; required: number; actual: number; met: boolean }

export type LevelProgress = {
  level: LevelNumber
  locked: number
  grace_until?: string | null
  target: LevelNumber | null
  window: number
  restriction_days: number
  requirements: Requirement[]
}

export type MemberLevel = {
  user: string
  full_name?: string
  level: LevelNumber
  locked: number
  grace_until?: string | null
  pending: number
}

export type SettingSection = { title: string; description?: string; fields: [string, string][] }

/** Settings that pick a level rather than a number. Levels 3 and 4 are never a start. */
export const STARTING_LEVEL_FIELDS = ['signup_start_level', 'invited_start_level']
export const STARTING_LEVEL_OPTIONS = LEVEL_NAMES.slice(0, 3).map((label, value) => ({
  label,
  value: String(value),
}))

function dailyMultiplier(field: string): SettingSection {
  return {
    title: 'Daily limits',
    description:
      'How many times the normal daily limit on reactions, edits and reports this level gets. 2 means double. Set daily limits in Posting rules.',
    fields: [[field, 'Times the daily limit']],
  }
}

export const SETTING_GROUPS: { title: string; sections: SettingSection[] }[] = [
  {
    title: LEVEL_NAMES[0],
    sections: [
      {
        title: 'Starting level',
        description:
          'The level people start at when they sign up, or when they join through an invitation.',
        fields: [
          ['signup_start_level', 'People who sign up'],
          ['invited_start_level', 'Invited accounts'],
        ],
      },
      {
        title: 'First day limits',
        description:
          'The most a Level 0 member can post in their first 24 hours. Polls count as replies.',
        fields: [
          ['level0_first_day_discussions', 'Discussions'],
          ['level0_first_day_replies', 'Replies'],
        ],
      },
      {
        title: 'Consecutive replies',
        description:
          'How many replies a Level 0 member can post in a row before someone else replies. Their own discussions do not count.',
        fields: [['level0_replies_per_discussion', 'Maximum replies']],
      },
      {
        title: 'Each post',
        description:
          'The most of each a Level 0 member can add to one post. 0 means none. If the limit in Posting rules is lower, that one is used.',
        fields: [
          ['level0_max_links', 'Links'],
          ['level0_max_media', 'Images and videos'],
          ['level0_max_attachments', 'Files'],
          ['level0_max_mentions', 'Mentions'],
        ],
      },
    ],
  },
  {
    title: LEVEL_NAMES[1],
    sections: [
      {
        title: 'Visits',
        description: 'How often they must visit, counted since they joined.',
        fields: [
          ['level1_days', 'Days visited'],
          ['level1_entered', 'Discussions opened'],
        ],
      },
      {
        title: 'Posting',
        description: 'How many of their discussions and replies must be published and not removed.',
        fields: [['level1_accepted', 'Posts published']],
      },
      {
        title: 'First day limits',
        description:
          'The most a Level 1 member can post in their first 24 hours. Must be at least the Level 0 limits.',
        fields: [
          ['level1_first_day_discussions', 'Discussions'],
          ['level1_first_day_replies', 'Replies'],
        ],
      },
    ],
  },
  {
    title: LEVEL_NAMES[2],
    sections: [
      {
        title: 'Visits',
        description: 'How often they must visit, counted since they joined.',
        fields: [
          ['level2_days', 'Days visited'],
          ['level2_entered', 'Discussions opened'],
        ],
      },
      {
        title: 'Taking part',
        description:
          'How active they must be, counted since they joined. Several replies in one discussion count as one.',
        fields: [
          ['level2_replied', 'Discussions replied to'],
          ['level2_given', 'Reactions given'],
          ['level2_received', 'Reactions received'],
        ],
      },
      dailyMultiplier('level2_daily_multiplier'),
    ],
  },
  {
    title: LEVEL_NAMES[3],
    sections: [
      {
        title: 'Time frame',
        description:
          'Level 3 looks only at recent activity. Members who fall short lose it after the grace period.',
        fields: [
          ['level3_window', 'Days to look back'],
          ['level3_grace_days', 'Grace period, days'],
        ],
      },
      {
        title: 'Visits',
        description:
          'Days they must visit, and the share of new discussions they must open. The cap keeps this reachable on busy sites.',
        fields: [
          ['level3_days', 'Days visited'],
          ['level3_entered_percent', 'Discussions opened, %'],
          ['level3_entered_max', 'Discussions to open, at most'],
        ],
      },
      {
        title: 'Taking part',
        description:
          'How active they must be in that time. Several replies in one discussion count as one.',
        fields: [
          ['level3_replied', 'Discussions replied to'],
          ['level3_given', 'Reactions given'],
          ['level3_received', 'Reactions received'],
          ['level3_received_users', 'From different people'],
        ],
      },
      {
        title: 'Good standing',
        description:
          'The most posts moderators can remove, and how long they must go without a ban, suspension or silence.',
        fields: [
          ['level3_max_removed', 'Posts removed, at most'],
          ['level3_restriction_days', 'Days with no restriction'],
        ],
      },
      dailyMultiplier('level3_daily_multiplier'),
    ],
  },
  { title: LEVEL_NAMES[4], sections: [dailyMultiplier('level4_daily_multiplier')] },
]

export type TrustSettings = { enabled: number; ranges: Record<string, [number, number]> } & Record<
  string,
  number
>

function plural(count: number, word: string) {
  return `${count} ${word}${count === 1 ? '' : 's'}`
}

/** One sentence per requirement, for staff and for the member. */
export function requirementLabel(step: Requirement, progress: LevelProgress) {
  const { actual, required } = step
  switch (step.key) {
    case 'entered':
      return `${actual} of ${plural(required, 'discussion')} entered`
    case 'days':
      return `Visited on ${actual} of ${plural(required, 'day')}`
    case 'accepted':
      return `${actual} of ${plural(required, 'accepted post')}`
    case 'given':
      return `${actual} of ${plural(required, 'reaction')} given`
    case 'received':
      return `${actual} of ${plural(required, 'reaction')} received`
    case 'received_users':
      return `Reactions from ${actual} of ${required} ${required === 1 ? 'person' : 'people'}`
    case 'replied':
      return `Replied in ${actual} of ${plural(required, 'discussion')}`
    case 'removed':
      return `${plural(actual, 'post')} removed by moderators, at most ${required}`
    case 'restrictions':
      return step.met
        ? `No ban, suspension or silence in the last ${plural(progress.restriction_days, 'day')}`
        : `A ban, suspension or silence in the last ${plural(progress.restriction_days, 'day')}`
    default:
      return step.key
  }
}

/** The heading over the requirement list. */
export function progressHeading(progress: LevelProgress) {
  if (progress.target === null) return 'This is the highest level.'
  const name = LEVEL_NAMES[progress.target]
  if (progress.level === 3) return `To stay at Level 3, over the last ${progress.window} days`
  if (progress.target === 3) return `For ${name}, over the last ${progress.window} days`
  return `For ${name}`
}
