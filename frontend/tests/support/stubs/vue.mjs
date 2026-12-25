/**
 * Enough of Vue's reactivity for composables to run in Node.
 *
 * Writing a ref schedules a flush of every watcher, and `nextTick` resolves after that flush,
 * which is the order Vue guarantees: a watcher sees a change before a `nextTick` callback
 * queued alongside it. Watchers compare their source by value (arrays item by item), so a
 * test changes state by assigning a ref, not by mutating an object inside one.
 */

const watchers = new Set()
let flushing = null

function scheduleFlush() {
  flushing ??= Promise.resolve().then(() => {
    flushing = null
    flushWatchers()
  })
}

export function flushWatchers() {
  for (const watcher of [...watchers]) {
    if (!watchers.has(watcher)) continue
    const next = watcher.read()
    if (same(next, watcher.last)) continue
    const previous = watcher.last
    watcher.last = next
    watcher.callback(next, previous)
  }
}

function same(a, b) {
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((value, index) => Object.is(value, b[index]))
  }
  return Object.is(a, b)
}

export function ref(initial) {
  let value = initial
  return {
    __v_isRef: true,
    get value() {
      return value
    },
    set value(next) {
      value = next
      scheduleFlush()
    },
  }
}

export const shallowRef = ref

export function computed(getterOrOptions) {
  const get = typeof getterOrOptions === 'function' ? getterOrOptions : getterOrOptions.get
  return {
    __v_isRef: true,
    get value() {
      return get()
    },
    set value(next) {
      getterOrOptions.set?.(next)
    },
  }
}

export const reactive = (object) => object
export const readonly = (object) => object
export const toRaw = (value) => value
export const markRaw = (value) => value
export const isRef = (value) => Boolean(value?.__v_isRef)
export const unref = (value) => (isRef(value) ? value.value : value)
export const toValue = (source) => (typeof source === 'function' ? source() : unref(source))

export function watch(source, callback, options = {}) {
  const read = () => (Array.isArray(source) ? source.map(toValue) : toValue(source))
  const watcher = { read, callback, last: read() }
  watchers.add(watcher)
  if (options.immediate) callback(watcher.last, undefined)
  return () => watchers.delete(watcher)
}

export function nextTick(callback) {
  const after = flushing ?? Promise.resolve()
  return callback ? after.then(callback) : after
}

/**
 * Runs `setup` as a component would, and returns what it returns plus `dispose`, which ends
 * the scope as unmounting does: its dispose callbacks run and its watchers stop. Watchers a
 * module registers when it loads live outside any scope and are never stopped.
 */
let scope = null
export function withScope(setup) {
  const outer = scope
  scope = { disposers: [], watchers: new Set(watchers) }
  try {
    const result = setup()
    const { disposers, watchers: before } = scope
    const dispose = () => {
      for (const callback of disposers.splice(0)) callback()
      for (const watcher of [...watchers]) if (!before.has(watcher)) watchers.delete(watcher)
    }
    return { ...result, dispose }
  } finally {
    scope = outer
  }
}

export const onScopeDispose = (callback) => void scope?.disposers.push(callback)
export const onUnmounted = onScopeDispose
export const getCurrentScope = () => scope ?? undefined
export const effectScope = () => ({ run: (fn) => fn(), stop() {} })

// Types the source imports without `import type`.
export var MaybeRef, MaybeRefOrGetter, Ref, ComputedRef, App
