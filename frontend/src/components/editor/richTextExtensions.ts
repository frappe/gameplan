import { RichTextKit } from 'frappe-ui/editor'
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
import { DiscussionCardExtension } from '@/components/DiscussionCard/discussion-card-extension'
import { LinkCardExtension } from '@/components/LinkCard/link-card-extension'

/**
 * The rich extension stack (articles, pages, discussion bodies, task descriptions):
 * RichTextKit + @-mentions + #-tags + RichQuote + collapsible sections + footnotes.
 * Specialized wrappers compose this instead of repeating the
 * `RichTextKit.configure(...)` block. `suggestions: false`
 * keeps mention/tag nodes rendering but disables the live popups (used by Pages).
 *
 * Kept in its own module (not config.ts) so RichTextKit stays out of the kit-free
 * GPEditor chunk and only loads on routes that use a rich editor.
 */
export function richTextExtensions(opts: { suggestions?: boolean } = {}) {
  return [
    RichTextKit.configure({
      heading: { levels: [...gameplanHeadingLevels] },
      table: { cellMinWidth: 25 },
      // The footnotes list closes the document; no empty paragraph after it.
      starterKit: { trailingNode: { notAfter: ['footnotes'] } },
      // The kit's stock slash registry is replaced by the same registry plus the
      // gameplan-only "Collapsible section" and "Footnote" commands.
      slashCommands: false,
      ...suggestionConfig(opts.suggestions ?? true),
    }),
    gameplanSlashCommands(),
    ...collapsibleExtensions(),
    ...footnoteExtensions(),
    ...richQuoteExtensions(),
    DiscussionCardExtension,
    LinkCardExtension,
    DiscussionLinkPasteExtension,
    LinkEditingExtension,
    ...((opts.suggestions ?? true) ? [discussionLinkExtension(), mentionExtension()] : []),
  ]
}
