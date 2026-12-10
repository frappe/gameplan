import { LEVEL_NAMES, SETTING_GROUPS } from '@/data/trustLevels'

export type AdminSettingType =
  | 'switch'
  | 'number'
  | 'textarea'
  | 'list'
  | 'select'
  | 'multiselect'
  | 'communities'
  | 'password'
  | 'image'
  | 'emojis'
  | 'guidelines'

export interface AdminSetting {
  key: string
  label: string
  type: AdminSettingType
  default: string | number | boolean | string[]
  description?: string
  options?: string[]
  placeholder?: string
  parent?: string
  max?: string
  inline?: boolean
}

export interface AdminSettingGroup {
  heading?: string
  title?: string
  settings: AdminSetting[]
}

export interface AdminSection {
  id: string
  label: string
  icon: string
  keywords?: string
  groups: AdminSettingGroup[]
}

const roles = ['Admins only', 'Community admins and up', 'Community staff and up', 'All members']
const fileTypes = [
  'jpg',
  'jpeg',
  'png',
  'gif',
  'webp',
  'svg',
  'pdf',
  'mp4',
  'mov',
  'zip',
  'csv',
  'xlsx',
  'docx',
  'txt',
  'json',
]

export const postingLimitPrefix = 'posting_limits_'
export const trustPrefix = 'trust_'

function postingLimit(field: string, label: string, parent: string): AdminSetting {
  return {
    key: postingLimitPrefix + field,
    label,
    type: 'number',
    default: 0,
    placeholder: 'No limit',
    parent: postingLimitPrefix + parent,
  }
}

const systemManagerKeys = new Set([
  'logo',
  'favicon',
  'public_access',
  'allowed_file_types',
  'max_upload_mb',
])

const allSections: AdminSection[] = [
  {
    id: 'site',
    label: 'Site',
    icon: 'lucide-globe',
    groups: [
      {
        heading: 'General',
        settings: [
          {
            key: 'logo',
            label: 'Logo',
            type: 'image',
            default: '',
            description: 'Shown in the sidebar and on the login page',
          },
          {
            key: 'logo_dark',
            label: 'Dark mode logo',
            type: 'image',
            default: '',
            description: 'Used on dark backgrounds. Falls back to the main logo',
            parent: 'logo',
          },
          {
            key: 'favicon',
            label: 'Favicon',
            type: 'image',
            default: '',
            description: 'The browser tab icon. Square, at least 192 px',
          },
        ],
      },
      {
        heading: 'Access & signup',
        settings: [
          {
            key: 'public_access',
            label: 'Public access',
            type: 'switch',
            default: false,
            description: 'Anyone can read public discussions without signing in',
          },
          {
            key: 'blocked_email_domains',
            label: 'Blocked email domains',
            type: 'list',
            default: '',
            placeholder: 'One domain per line',
            description: 'Sign-ups from these domains are refused',
          },
        ],
      },
      {
        heading: 'Guidelines',
        settings: [
          {
            key: 'community_guidelines',
            label: 'Community guidelines',
            type: 'guidelines',
            default: '',
            description: 'Linked from the sign-up form',
          },
        ],
      },
    ],
  },
  {
    id: 'communities',
    label: 'Communities',
    icon: 'lucide-building-2',
    keywords: 'spaces members create new community',
    groups: [],
  },
  {
    id: 'people',
    label: 'Member settings',
    icon: 'lucide-user-cog',
    keywords: 'people users',
    groups: [
      {
        heading: 'New members',
        settings: [
          {
            key: 'default_communities',
            label: 'Default Communities',
            type: 'communities',
            default: [],
            placeholder: 'Pick Communities',
            description:
              'New members join these automatically. Leave empty to join every public Community',
          },
          {
            key: 'default_quick_reactions',
            label: 'Quick reactions',
            type: 'emojis',
            default: [],
            description: 'The set new members start with. They can change their own',
          },
        ],
      },
      {
        heading: 'Accounts & privacy',
        settings: [
          {
            key: 'invite_role',
            label: 'Who can invite people',
            type: 'select',
            default: 'Site admins only',
            options: ['Site admins only', 'Community and site admins', 'All members'],
          },
        ],
      },
    ],
  },
  {
    id: 'posting',
    label: 'Posting rules',
    icon: 'lucide-pen-line',
    keywords: 'posting limits rate caps daily reactions edits reports',
    groups: [
      {
        settings: [
          {
            key: 'min_title_length',
            label: 'Title length',
            type: 'number',
            default: 0,
            description: 'Fewest and most characters a title can have',
            placeholder: 'Min',
            max: 'max_title_length',
          },
          {
            key: 'max_title_length',
            label: 'Longest title',
            type: 'number',
            default: 0,
            placeholder: 'Max',
            inline: true,
          },
          {
            key: 'min_post_length',
            label: 'Post length',
            type: 'number',
            default: 0,
            description: 'Fewest characters a post needs',
            placeholder: 'Min',
          },
          {
            key: 'posting_limits_enabled',
            label: 'Posting rate',
            type: 'switch',
            default: false,
            description:
              'How many new discussions and replies one account can post. Global admins are exempt',
          },
          postingLimit('discussions_hour', 'Discussions per hour', 'enabled'),
          postingLimit('discussions_day', 'Discussions per 24 hours', 'enabled'),
          postingLimit('replies_hour', 'Replies per hour', 'enabled'),
          postingLimit('replies_day', 'Replies per 24 hours', 'enabled'),
          {
            key: 'posting_limits_caps_enabled',
            label: 'Per-post limits',
            type: 'switch',
            default: false,
            description:
              'Stop one post from carrying too many links, images, files or mentions, a common spam pattern. Community staff are exempt in their own Communities',
          },
          postingLimit('max_links', 'Links per post', 'caps_enabled'),
          postingLimit('max_images', 'Images per post', 'caps_enabled'),
          postingLimit('max_attachments', 'Files and videos per post', 'caps_enabled'),
          postingLimit('max_mentions', 'Mentions per post', 'caps_enabled'),
          {
            key: 'posting_limits_daily_enabled',
            label: 'Daily limits',
            type: 'switch',
            default: false,
            description:
              'How many reactions, edits and reports one account can make in 24 hours. Higher trust levels get more. Community staff are exempt in their own Communities',
          },
          postingLimit('reactions_day', 'Reactions per 24 hours', 'daily_enabled'),
          postingLimit('edits_day', 'Edits per 24 hours', 'daily_enabled'),
          postingLimit('reports_day', 'Reports per 24 hours', 'daily_enabled'),
          {
            key: 'restrict_content_management',
            label: "Only trusted members manage other people's posts",
            type: 'switch',
            default: false,
            description:
              'For forums. Authors edit and close their own posts, Level 3 members can retitle and move, and Level 4 members and Community staff can edit, close and pin any post. Off, every member can do all of this',
          },
        ],
      },
      {
        title: 'Files',
        settings: [
          {
            key: 'allowed_file_types',
            label: 'Allowed file types',
            type: 'multiselect',
            default: [],
            placeholder: 'Any file type',
            description: 'Applies to every upload on the site, including the desk',
            options: fileTypes,
          },
          {
            key: 'max_upload_mb',
            label: 'Largest upload (MB)',
            type: 'number',
            default: 25,
          },
        ],
      },
    ],
  },
  {
    id: 'features',
    label: 'Features',
    icon: 'lucide-toggle-right',
    groups: [
      {
        settings: [
          {
            key: 'tags_enabled',
            label: 'Tags',
            type: 'switch',
            default: true,
            description: 'Label discussions and filter by tag',
          },
          {
            key: 'tag_create_role',
            label: 'Who can create new tags',
            type: 'select',
            default: 'All members',
            options: roles,
            description: 'Everyone else picks from existing tags',
            parent: 'tags_enabled',
          },
          {
            key: 'polls_enabled',
            label: 'Polls',
            type: 'switch',
            default: true,
            description: 'Add polls to discussions',
          },
          {
            key: 'direct_messages_enabled',
            label: 'Direct messages',
            type: 'switch',
            default: true,
            description: 'Members still choose whether they receive them',
          },
          {
            key: 'direct_message_role',
            label: 'Who can start a conversation',
            type: 'select',
            default: 'All members',
            options: [
              'All members',
              'Trust level 1 and up',
              'Trust level 2 and up',
              'Community staff and up',
            ],
            parent: 'direct_messages_enabled',
          },
          {
            key: 'everyone_mention_role',
            label: 'Mention everyone',
            type: 'select',
            default: 'All members',
            options: roles,
            description: 'Who can use @everyone to notify every member. Level 0 accounts never can',
          },
          {
            key: 'search_enabled',
            label: 'Search',
            type: 'switch',
            default: true,
            description: 'Full-text search across discussions',
          },
        ],
      },
      {
        title: 'Integrations',
        settings: [
          {
            key: 'unsplash_access_key',
            label: 'Unsplash access key',
            type: 'password',
            default: '',
            description: 'Lets people pick cover images from Unsplash',
          },
        ],
      },
    ],
  },
  {
    id: 'trust-levels',
    label: 'Trust levels',
    icon: 'lucide-signal',
    keywords:
      'trust levels level 0 1 2 3 4 new basic contributor regular leader limits first day links images mentions starting invited daily multiplier',
    groups: [
      {
        settings: [
          {
            key: `${trustPrefix}enabled`,
            label: 'Trust levels',
            type: 'switch',
            default: false,
            description:
              "Members move up a level as they visit and take part, and each level can do more. Turning this on sets everyone's level in the background.",
          },
          ...SETTING_GROUPS.flatMap((group) =>
            group.sections
              .flatMap((section) => section.fields)
              .map(
                ([field, label]): AdminSetting => ({
                  key: trustPrefix + field,
                  label,
                  type: 'number',
                  default: 0,
                  // The Level 0 limits still apply to Guests in public Spaces while levels are off.
                  parent: group.title === LEVEL_NAMES[0] ? undefined : `${trustPrefix}enabled`,
                  inline: true,
                }),
              ),
          ),
        ],
      },
    ],
  },
  {
    id: 'badges',
    label: 'Badges',
    icon: 'lucide-medal',
    keywords: 'badges grant revoke award',
    // One value for the whole page: { enabled, disabled }. The page replaces it as a whole
    // when anything changes, so a saved copy and the draft never share an object that changes.
    groups: [
      {
        settings: [
          {
            key: 'badges',
            label: 'Badges',
            type: 'list',
            default: { enabled: false, disabled: [] } as unknown as string[],
          },
        ],
      },
    ],
  },
  {
    id: 'users',
    label: 'Manage users',
    icon: 'lucide-users',
    keywords: 'users people members invite roles disable trust levels',
    groups: [],
  },
  {
    id: 'account-restrictions',
    label: 'Restricted accounts',
    icon: 'lucide-shield-ban',
    keywords: 'suspend silence block account',
    groups: [],
  },
]

export const adminSections: AdminSection[] = allSections.map((section) => ({
  ...section,
  groups: section.groups
    .map((group) => ({
      ...group,
      settings: group.settings.filter(
        (setting) => window.is_system_manager || !systemManagerKeys.has(setting.key),
      ),
    }))
    .filter((group) => group.settings.length),
}))
