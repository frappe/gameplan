import { Extension, getMarkRange } from '@tiptap/core'
import { isHistoryTransaction } from '@tiptap/pm/history'
import { Mapping } from '@tiptap/pm/transform'
import { Plugin, PluginKey } from '@tiptap/pm/state'
import { parseDiscussionUrl } from '@/utils/discussionLinks'

function isUrlText(text: string, href: string) {
  return href === text || href === `http://${text}` || href === `https://${text}`
}

function hrefForText(text: string, oldText: string, oldHref: string) {
  const prefix = oldHref.slice(0, oldHref.length - oldText.length)
  const hasProtocol = /^https?:\/\//i.test(text)
  if (!prefix && !hasProtocol) return null
  try {
    const { hostname } = new URL(hasProtocol ? text : prefix + text)
    return /(^localhost|\.localhost|\.[a-z]{2,}|^\d+(\.\d+){3})$/i.test(hostname)
      ? prefix + text
      : null
  } catch {
    return null
  }
}

export const LinkEditingExtension = Extension.create({
  name: 'linkEditing',

  addKeyboardShortcuts() {
    return {
      Backspace: () => {
        const { state } = this.editor
        const { $from, empty } = state.selection
        const type = state.schema.marks.link
        const mark = $from.nodeBefore?.marks.find((m) => m.type === type)
        if (!empty || !mark || !parseDiscussionUrl(mark.attrs.href)) return false
        const range = getMarkRange(state.doc.resolve($from.pos - 1), type, mark.attrs)
        if (!range) return false
        if (isUrlText(state.doc.textBetween(range.from, range.to), mark.attrs.href)) return false
        return this.editor.commands.deleteRange(range)
      },
    }
  },

  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: new PluginKey('urlLinkFollowsText'),
        appendTransaction: (transactions, oldState, newState) => {
          if (!transactions.some((tr) => tr.docChanged) || transactions.some(isHistoryTransaction))
            return null
          const type = newState.schema.marks.link
          const mapping = new Mapping()
          transactions.forEach((tr) => mapping.appendMapping(tr.mapping))
          const tr = newState.tr

          oldState.doc.descendants((node, pos) => {
            const mark = node.marks.find((m) => m.type === type)
            if (!node.isText || !mark || !isUrlText(node.text!, mark.attrs.href)) return
            const from = mapping.map(pos, 1)
            let to = mapping.map(pos + node.nodeSize, -1)
            if (from >= to) return
            const $to = newState.doc.resolve(to)
            const rest = $to.parent.textBetween($to.parentOffset, $to.parent.content.size, ' ', ' ')
            to += rest.match(/^\S*/)![0].length
            const typed = newState.doc.textBetween(from, to, ' ', ' ').split(/\s/)[0]
            const text = typed.replace(/[.,;:!?'"]+$/, '')
            if (text === node.text) {
              tr.removeMark(from + text.length, from + typed.length, type)
              return
            }
            const href = hrefForText(text, node.text!, mark.attrs.href)
            const replaced =
              mapping.mapResult(pos, 1).deletedAfter &&
              mapping.mapResult(pos + node.nodeSize, -1).deletedBefore
            if (
              replaced &&
              (!href || !newState.doc.rangeHasMark(from, to, type.create(mark.attrs)))
            )
              return
            tr.removeMark(from, to, type)
            if (href) tr.addMark(from, from + text.length, type.create({ ...mark.attrs, href }))
          })

          return tr.docChanged ? tr : null
        },
      }),
    ]
  },
})
