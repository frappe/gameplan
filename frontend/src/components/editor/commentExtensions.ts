import {
  CommentKit,
  TaskList,
  TaskItem,
  Iframe,
  Toc,
  TextStyle,
  Color,
  Highlight,
  TextAlign,
} from 'frappe-ui/editor'
import {
  gameplanHeadingLevels,
  suggestionConfig,
  richQuoteExtensions,
  DiscussionLinkPasteExtension,
  discussionLinkExtension,
  mentionExtension,
} from './config'
import { collapsibleExtensions } from './collapsible'
import { footnoteExtensions } from './footnotes'
import { gameplanSlashCommands } from './slashCommands'
import { LinkEditingExtension } from './linkEditing'
import { CustomEmojiExtension } from './customEmojiExtension'
import { DiscussionCardExtension } from '@/components/DiscussionCard/discussion-card-extension'
import { LinkCardExtension } from '@/components/LinkCard/link-card-extension'
import { PollBlockExtension } from '@/components/PollBlock/poll-block-extension'
import type { RichQuoteController } from '@/components/RichQuoteExtension/useRichQuotes'

/**
 * The comment stack: CommentKit + tables + task lists + embeds + table of
 * contents + @-mentions + #-tags + RichQuote + slash commands. Used by
 * CommentEditor — which also renders the discussion post body — so blocks
 * created while composing a discussion (RichTextKit) render and edit here too.
 *
 * SlashCommands self-prunes via each command's `isAvailable` predicate, so the
 * "/" menu only offers what the loaded schema supports. We layer task-list /
 * iframe / toc onto CommentKit (a lighter kit that omits them) so the comment
 * box and the discussion post body get the SAME slash menu as the discussion
 * compose editor (richTextExtensions) — otherwise editing a saved post loses
 * the task-list / embed / table-of-contents commands it was composed with.
 *
 * Kept in its own module (not config.ts) so CommentKit only loads in the comment
 * box chunk, never in the rich-editor or shared GPEditor chunks.
 */
export function commentExtensions(
  opts: { controller?: RichQuoteController | null; sourceId?: string } = {},
) {
  return [
    CommentKit.configure({
      heading: { levels: [...gameplanHeadingLevels] },
      table: { cellMinWidth: 25 },
      // The footnotes list closes the document; no empty paragraph after it.
      starterKit: { trailingNode: { notAfter: ['footnotes'] } },
      ...suggestionConfig(true),
    }),
    // TaskItem requires TaskList; Iframe ships the `openIframeDialog` command and
    // Toc the `tocNode` — each unlocks its matching "/" command via isAvailable.
    TaskList,
    TaskItem,
    Iframe,
    Toc,
    // Color writes a `color` attribute onto the TextStyle mark (no node of its
    // own), so the two register together — this is what unlocks the FontColor
    // toolbar button (isAvailable: hasExtension('namedColor')). Highlight backs
    // the picker's second column (text + highlight), whose setHighlight path
    // calls toggleHighlightByName — without it the picker throws.
    TextStyle,
    Color,
    Highlight,
    // Discussion bodies are composed with RichTextKit, which can center or
    // right-align headings and paragraphs. Without TextAlign here, the post body
    // renders them left-aligned and the next edit saves the alignment away.
    TextAlign,
    CustomEmojiExtension,
    discussionLinkExtension(),
    mentionExtension(),
    DiscussionCardExtension,
    LinkCardExtension,
    DiscussionLinkPasteExtension,
    LinkEditingExtension,
    PollBlockExtension,
    // Collapsible sections load here too, so a section written in a discussion
    // body still renders and edits when that body is reopened in CommentEditor.
    ...collapsibleExtensions(),
    ...footnoteExtensions(),
    gameplanSlashCommands(),
    ...richQuoteExtensions(opts.controller, opts.sourceId),
  ]
}
