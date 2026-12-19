/**
 * Import first, before any app module: installs the loader hooks and the browser globals the
 * app modules touch while they load. App modules are then imported with `await import()`.
 */
import { register } from 'node:module'

register('./loader.mjs', import.meta.url)

/**
 * Node's BroadcastChannel holds the process open until it is closed, and the draft store never
 * closes its channel. This one delivers to the other channels of the same name in this process,
 * as the browser delivers to other tabs, and holds nothing open.
 */
class LocalBroadcastChannel extends EventTarget {
  static channels = new Set()

  constructor(name) {
    super()
    this.name = name
    LocalBroadcastChannel.channels.add(this)
  }

  postMessage(data) {
    for (const channel of LocalBroadcastChannel.channels) {
      if (channel === this || channel.name !== this.name) continue
      queueMicrotask(() => channel.dispatchEvent(new MessageEvent('message', { data })))
    }
  }

  close() {
    LocalBroadcastChannel.channels.delete(this)
  }
}

globalThis.BroadcastChannel = LocalBroadcastChannel
