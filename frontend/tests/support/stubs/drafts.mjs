/** The shared GP Draft list. Creating a draft goes to frappe-ui's `server.insert`. */
import { server, requests } from './frappe-ui.mjs'

export const drafts = { data: [], removeRow() {} }

export async function createDraft(fields) {
  requests.push({ type: 'insert', doctype: 'GP Draft', args: fields })
  const doc = await server.insert(fields, 'GP Draft')
  if (!doc?.name) throw new Error('Could not create the draft')
  return doc
}

export const listLocalDrafts = async () => []
