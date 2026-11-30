import { MaybeRefOrGetter, effectScope, toValue } from 'vue'

// Detached on purpose. An entry created while a component was setting up belongs to that
// component's scope, so its watchers and computeds stop the moment that component unmounts
// and every later caller inherits a dead object. This scope is never disposed, which is what
// a cache shared across mounts needs.
const documentScope = effectScope(true)

/**
 * Build a composable that shares one document instance per name.
 *
 * `create` is called once per name and receives that name as a plain string, so each entry
 * stays bound to the document it is filed under. Binding an entry to the caller's getter
 * instead is what made discussions and tasks open the wrong document: a route reuses one
 * page component across documents (opening a post from search while reading another one),
 * so the entry followed that component to the next document and then served it to whoever
 * asked for the original name next.
 *
 * The composable returns a view onto the entry for the caller's *current* name, resolved on
 * every property read. A caller whose name changes therefore keeps reading the right
 * document without re-running setup.
 *
 * Read through the view every time. Anything captured from it once stays bound to the entry
 * that was current at capture time: a destructured `doc`, a method held in a variable, or a
 * callback handed to `onSuccess` during setup. Watch a property instead.
 */
export function createSharedDoc<T extends object>(create: (name: string) => T) {
  const view = createSharedEntry(create)
  return (name: MaybeRefOrGetter<string>) => view(name, (entry) => entry)
}

/**
 * Like `createSharedDoc`, for an entry that holds more than one object. A caller passes
 * `pick` to choose the object it gets, resolved on every read just the same.
 */
export function createSharedEntry<T>(create: (name: string) => T) {
  const cache: Record<string, T> = {}

  function entryFor(name: MaybeRefOrGetter<string>): T {
    const key = String(toValue(name) ?? '')
    if (!cache[key]) {
      cache[key] = documentScope.run(() => create(key)) as T
    }
    return cache[key]
  }

  return function view<V extends object>(name: MaybeRefOrGetter<string>, pick: (entry: T) => V): V {
    const target = () => pick(entryFor(name))
    return new Proxy({} as V, {
      get: (_target, property) => Reflect.get(target(), property),
      // Forwarded so a write cannot land on the empty target, where the `get` trap would
      // never read it back and the value would disappear without an error.
      set: (_target, property, value) => Reflect.set(target(), property, value),
      deleteProperty: (_target, property) => Reflect.deleteProperty(target(), property),
      has: (_target, property) => Reflect.has(target(), property),
      ownKeys: () => Reflect.ownKeys(target()),
      getOwnPropertyDescriptor: (_target, property) => {
        const descriptor = Reflect.getOwnPropertyDescriptor(target(), property)
        // The proxy target is an empty object, so a non-configurable descriptor for a key it
        // does not own would break the Proxy invariants and throw.
        return descriptor && { ...descriptor, configurable: true }
      },
    })
  }
}
