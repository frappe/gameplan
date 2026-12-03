interface DocType {
  name: string
  creation: string
  modified: string
  owner: string
  modified_by: string
}

interface ChildDocType extends DocType {
  parent?: string
  parentfield?: string
  parenttype?: string
  idx?: number
}

// Last updated: 2023-06-15 21:01:42.058336
export interface GPTask extends DocType {
  /** Title: Data */
  title: string
  /** Description: Text Editor */
  description?: string
  /** Start Date: Date */
  start_date?: string
  /** Due Date: Date */
  due_date?: string
  /** Status: Select */
  status: 'Backlog' | 'Todo' | 'In Progress' | 'Done' | 'Canceled'
  /** Priority: Select */
  priority?: '' | 'Urgent' | 'High' | 'Medium' | 'Low'
  /** Is Completed: Check */
  is_completed: 0 | 1
  /** Project: Link (GP Project) */
  project?: string
  /** Index: Int */
  idx?: number
  /** Team: Link (GP Team) */
  team?: string
  /** Assigned To: Link (User) */
  assigned_to?: string
  /** Completed At: Datetime */
  completed_at?: string
  /** Completed By: Data */
  completed_by?: string
  /** Comments Count: Int */
  comments_count?: number
}

// Last updated: 2026-11-13 12:00:00.000000
export interface GPUserProfile extends DocType {
  /** First Day Discussions: Int */
  first_day_discussions?: number
  /** First Day Replies: Int */
  first_day_replies?: number
  /** Posts: Int */
  discussions_count?: number
  /** Replies: Int */
  comments_count?: number
  /** Reactions Received: Int */
  reactions_received?: number
  /** Reactions Given: Int */
  reactions_given?: number
  /** User: Link (User) */
  user: string
  /** Readme: Text Editor */
  readme?: string
  /** Bento Cards: Table (GP Profile Bento Card) */
  bento_cards: GPProfileBentoCard[]
  /** Layout Customized: Check */
  layout_customized: 0 | 1
  /** Full Name: Data */
  full_name?: string
  /** Cover Image: Attach Image */
  cover_image?: string
  /** Cover Image Position: Float */
  cover_image_position?: number
  /** Bio: Data */
  bio?: string
  /** Image: Attach Image */
  image?: string
  /** Is Image Background Removed: Check */
  is_image_background_removed: 0 | 1
  /** Original Image: Attach Image */
  original_image?: string
  /** Image Background Color: Color */
  image_background_color?: string
  /** Enabled: Check */
  enabled: 0 | 1
  /** Community Order: JSON */
  community_order?: any
  /** Pinned Spaces: JSON */
  pinned_spaces?: any
  /** Quick Reaction Emojis: JSON */
  quick_reaction_emojis?: any
  /** Sidebar Badge Style: Select */
  sidebar_badge_style?: 'Unread count' | 'Dot'
  /** Show All Discussions: Check */
  show_all_discussions: 0 | 1
  /** Space Sidebar Sort: Select */
  space_sidebar_sort?: 'Recent activity' | 'Alphabetical'
  /** Hide Inactive Spaces: Check */
  hide_inactive_spaces: 0 | 1
  /** Email Digest Frequency: Select */
  email_digest_frequency?: 'Off' | 'Weekly'
  /** Email Digest Day of Week: Select */
  email_digest_day_of_week?:
    | 'Monday'
    | 'Tuesday'
    | 'Wednesday'
    | 'Thursday'
    | 'Friday'
    | 'Saturday'
    | 'Sunday'
  /** Email Digest Last Sent On: Date */
  email_digest_last_sent_on?: string
}

// Last updated: 2024-02-06 12:18:02.871772
export interface GPPage extends DocType {
  /** Title: Data */
  title?: string
  /** Content: Text Editor */
  content?: string
  /** Project: Link (GP Project) */
  project?: string
  /** Slug: Data */
  slug?: string
  /** User: Link (User) */
  user?: string
  /** Team: Link (GP Team) */
  team?: string
}

// Last updated: 2022-12-09 12:53:23.011368
export interface GPMember extends ChildDocType {
  /** User: Link (User) */
  user?: string
  /** Community Admin: Check */
  is_admin?: 0 | 1
  /** Community Moderator: Check */
  is_moderator?: 0 | 1
}

// Last updated: 2026-11-12 12:00:00.000000
export interface GPNotification extends DocType {
  /** From User: Link (User) */
  from_user?: string
  /** Reacted By: JSON */
  reacted_by?: any
  /** Badge: Link (GP Badge) */
  badge?: string
  /** To User: Link (User) */
  to_user: string
  /** Type: Select */
  type: 'Mention' | 'Reaction' | 'Rich Quote' | 'Trust Level' | 'Badge' | 'Moderation'
  /** Message: Text Editor */
  message?: string
  /** Read: Check */
  read: 0 | 1
  /** Comment: Link (GP Comment) */
  comment?: string
  /** Discussion: Link (GP Discussion) */
  discussion?: string
  /** Poll: Link (GP Poll) */
  poll?: string
  /** Task: Link (GP Task) */
  task?: string
  /** Project: Link (GP Project) */
  project?: string
  /** Team: Link (GP Team) */
  team?: string
}

// Last updated: 2026-11-05 14:00:00.000000
export interface GPDiscussion extends DocType {
  /** Project: Link (GP Project) */
  project: string
  /** Content: Text Editor */
  content?: string
  /** Status: Data */
  status?: string
  /** Title: Data */
  title: string
  /** Team: Link (GP Team) */
  team?: string
  /** Last Post At: Datetime */
  last_post_at?: string
  /** Comments Count: Int */
  comments_count?: number
  /** Last Post By: Link (User) */
  last_post_by?: string
  /** Closed At: Datetime */
  closed_at?: string
  /** Closed By: Link (User) */
  closed_by?: string
  /** Slug: Data */
  slug?: string
  /** Participants Count: Int */
  participants_count?: number
  /** Pinned At: Datetime */
  pinned_at?: string
  /** Pinned By: Link (User) */
  pinned_by?: string
  /** Last Post Type: Select */
  last_post_type?: '' | 'GP Comment' | 'GP Poll'
  /** Last Post: Dynamic Link (last_post_type) */
  last_post?: string
  /** Tags: Table (GP Tag Link) */
  tags: GPTagLink[]
  /** Pin Scope: Select */
  pin_scope?: 'Category' | 'Space'
  /** Hidden At: Datetime */
  hidden_at?: string
  auto_hidden?: 0 | 1
  /** Spam Removed At: Datetime */
  spam_removed_at?: string
  /** Slow Mode Seconds: Int */
  slow_mode_seconds?: number
  /** Slow mode until: Datetime */
  slow_mode_until?: string
}

// Last updated: 2026-10-25 21:24:33.681459
export interface GPTeam extends DocType {
  /** Title: Data */
  title: string
  /** Cover Image: Attach Image */
  cover_image?: string
  /** Members: Table (GP Member) */
  members: GPMember[]
  /** Cover Image Position: Float */
  cover_image_position?: number
  /** Icon: Data */
  icon?: string
  /** Readme: Text Editor */
  readme?: string
  /** Archived At: Datetime */
  archived_at?: string
  /** Archived By: Link (User) */
  archived_by?: string
  /** Is Private (Legacy): Check */
  is_private: 0 | 1
  /** Image: Attach Image */
  image?: string
  /** Visibility: Select */
  visibility?: 'General' | 'Member Access' | 'Anonymous'
  /** Visibility Set By: Link (User) */
  visibility_set_by?: string
  /** Visibility Set At: Datetime */
  visibility_set_at?: string
  /** Approval post count: Int */
  approval_post_count?: number
}

// Last updated: 2026-10-19 12:00:00.000000
export interface GPGuestAccess extends DocType {
  /** User: Link (User) */
  user: string
  /** Project: Link (GP Project) */
  project: string
  /** Team: Link (GP Team) */
  team?: string
}

// Last updated: 2026-10-19 13:00:00.000000
export interface GPInvitation extends DocType {
  /** Email: Data */
  email: string
  /** Key: Data */
  key?: string
  /** Status: Select */
  status?: '' | 'Pending' | 'Accepted' | 'Expired'
  /** Invited By: Link (User) */
  invited_by?: string
  /** Accepted At: Datetime */
  accepted_at?: string
  /** Created Account: Check */
  created_account: 0 | 1
  /** Teams: Small Text */
  teams?: string
  /** Projects: Small Text */
  projects?: string
  /** Role: Select */
  role: '' | 'Gameplan Admin' | 'Gameplan Member' | 'Gameplan Guest'
}

// Last updated: 2026-10-01 06:12:56.974120
export interface GPProject extends DocType {
  /** Title: Data */
  title: string
  /** Description: Text Editor */
  description?: string
  /** Team: Link (GP Team) */
  team?: string
  /** Members: Table (GP Member) */
  members: GPMember[]
  /** Icon: Data */
  icon?: string
  /** Readme: Text Editor */
  readme?: string
  /** Tasks Count: Int */
  tasks_count?: number
  /** Discussions Count: Int */
  discussions_count?: number
  /** Archived At: Datetime */
  archived_at?: string
  /** Archived By: Link (User) */
  archived_by?: string
  /** Is Private (Legacy): Check */
  is_private: 0 | 1
  /** Visibility: Select */
  visibility?: 'General' | 'Member Access' | 'Anonymous'
  /** Visibility Set By: Link (User) */
  visibility_set_by?: string
  /** Visibility Set At: Datetime */
  visibility_set_at?: string
  /** Is Anonymous Readable: Check */
  is_anonymous_readable: 0 | 1
}

// Last updated: 2026-10-16 20:00:00.000000
export interface GPReaction extends DocType {
  /** Reference DocType: Link (DocType) */
  reference_doctype: string
  /** Reference Name: Dynamic Link (reference_doctype) */
  reference_name: string
  /** Emoji: Data */
  emoji: string
  /** User: Data */
  user: string
}

// Last updated: 2026-10-21 12:00:00.000000
export interface GPComment extends DocType {
  /** Content: Text Editor */
  content: string
  /** Reference DocType: Link (DocType) */
  reference_doctype?: string
  /** Reference Name: Dynamic Link (reference_doctype) */
  reference_name?: string
  /** Edited At: Datetime */
  edited_at?: string
  /** Hidden At: Datetime */
  hidden_at?: string
  /** Deleted At: Datetime */
  deleted_at?: string
  /** Highlighted By: Link (User) */
  highlighted_by?: string
  /** Highlighted At: Datetime */
  highlighted_at?: string
  /** Hidden Automatically: Check */
  auto_hidden?: 0 | 1
  /** Tags: Table (GP Tag Link) */
  tags: GPTagLink[]
  /** Spam Removed At: Datetime */
  spam_removed_at?: string
}

// Last updated: 2023-05-05 17:19:19.900086
export interface GPPollOption extends ChildDocType {
  /** Title: Data */
  title: string
  /** Percentage: Percent */
  percentage?: number
  /** Votes: Int */
  votes?: number
}

// Last updated: 2023-05-10 16:53:16.263855
export interface GPPollVote extends ChildDocType {
  /** User: Link (User) */
  user: string
  /** Option: Data */
  option?: string
}

// Last updated: 2026-10-17 12:00:00.000000
export interface GPPoll extends DocType {
  /** Title: Data */
  title: string
  /** Options: Table (GP Poll Option) */
  options: GPPollOption[]
  /** Multiple Answers: Check */
  multiple_answers: 0 | 1
  /** Anonymous: Check */
  anonymous: 0 | 1
  /** Discussion: Link (GP Discussion) */
  discussion?: string
  /** Votes: Table (GP Poll Vote) */
  votes: GPPollVote[]
  /** Total Votes: Int */
  total_votes?: number
  /** Stopped At: Datetime */
  stopped_at?: string
  /** Comment: Link (GP Comment) */
  comment?: string
  /** In Opening Post: Check */
  opening_post?: 0 | 1
}

// Last updated: 2026-10-19 12:00:00.000000
export interface GPActivity extends DocType {
  /** Reference DocType: Link (DocType) */
  reference_doctype?: string
  /** Reference Name: Dynamic Link (reference_doctype) */
  reference_name?: string
  /** User: Link (User) */
  user?: string
  /** Action: Data */
  action?: string
  /** Data: Code */
  data?: string
}

// Last updated: 2026-10-19 12:00:00.000000
export interface GPSearchFeedback extends DocType {
  /** User: Link (User) */
  user: string
  /** Helpful: Select */
  helpful: '' | 'Yes' | 'No'
  /** Query: Data */
  query?: string
}

// Last updated: 2026-11-04 20:24:33.637866
export interface GPDraft extends DocType {
  /** Title: Data */
  title?: string
  /** Content: Text Editor */
  content?: string
  /** Type: Select */
  type?: 'Discussion' | 'Comment'
  /** Mode: Select */
  mode?: 'New' | 'Edit'
  /** Reference DocType: Link (DocType) */
  reference_doctype?: string
  /** Reference Name: Dynamic Link (reference_doctype) */
  reference_name?: string
  /** Project: Link (GP Project) */
  project?: string
  /** Team: Link (GP Team) */
  team?: string
  /** Scheduled At: Datetime */
  scheduled_at?: string
  /** Publication error: Small Text */
  publication_error?: string
}

// Last updated: 2025-05-22 13:12:57.407226
export interface GPTagLink extends ChildDocType {
  /** Tag: Link (GP Tag) */
  tag?: string
  /** Label: Data */
  label?: string
}

// Last updated: 2026-10-19 12:00:00.000000
export interface GPTag extends DocType {
  /** Label: Data */
  label?: string
}

// Last updated: 2023-01-31 15:15:16.167656
export interface GPPinnedProject extends DocType {
  /** Project: Link (GP Project) */
  project: string
  /** Team: Link (GP Team) */
  team?: string
  /** User: Link (User) */
  user: string
  /** Order: Int */
  order?: number
}

// Last updated: 2026-06-30 00:00:00.000000
export interface GPCustomEmoji extends DocType {
  /** Title: Data */
  title: string
  /** Image: Attach Image */
  image: string
  /** Keywords: Small Text */
  keywords?: string
}

// Last updated: 2026-08-02 10:00:00.000000
export interface GPProfileBentoCard extends ChildDocType {
  /** Card ID: Data */
  card_id: string
  /** Source: Select */
  source?: 'custom' | 'field'
  /** Field: Data */
  field?: string
  /** Type: Select */
  type: 'Card' | 'Blank'
  /** Size: Select */
  size: '1x1' | '1x2' | '2x1' | '2x2' | '4x1' | '4x2'
  /** Title: Data */
  title?: string
  /** Text: Small Text */
  text?: string
  /** URL: Data */
  url?: string
  /** Image: Attach Image */
  image?: string
  /** Image Rendering: Select */
  image_rendering?: 'Cover' | 'Natural' | 'Fit'
  /** Image Position: Int */
  image_position?: number
}

// Last updated: 2026-10-14 12:00:00.000000
export interface GPBookmark extends DocType {
  /** User: Link (User) */
  user: string
  /** Discussion: Link (GP Discussion) */
  discussion?: string
  /** Comment: Link (GP Comment) */
  comment?: string
}
