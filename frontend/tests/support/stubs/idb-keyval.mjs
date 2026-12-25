/**
 * idb-keyval over in-memory maps, one per database and object store. Values are structured
 * clones on the way in and out, as IndexedDB's are, so a caller cannot change a stored record
 * by holding on to it. A write applies at once, which is all a single-threaded test can see of
 * a transaction.
 */

const databases = new Map()
const failures = []

/** The live map behind one object store, for a test to seed or inspect. */
export function storeContents(db = 'keyval-store', name = 'keyval') {
  const id = `${db}/${name}`
  if (!databases.has(id)) databases.set(id, new Map())
  return databases.get(id)
}

/** Empties every store. The maps stay, because `createStore` callers hold on to theirs. */
export function resetDatabases() {
  for (const records of databases.values()) records.clear()
  failures.length = 0
}

/** The next call of `operation` on that store throws `error`, as a flaky IndexedDB does. */
export function failNext(operation, error, db = 'gameplan-drafts', name = 'records') {
  failures.push({ operation, error, id: `${db}/${name}` })
}

function request(result) {
  return { result, error: null }
}

function objectStore(id, records) {
  const run = (operation, action) => {
    const index = failures.findIndex((f) => f.operation === operation && f.id === id)
    if (index !== -1) throw failures.splice(index, 1)[0].error
    return request(action())
  }
  return {
    transaction: { complete: true },
    get: (key) => run('get', () => structuredClone(records.get(key))),
    getAll: () => run('getAll', () => [...records.values()].map((v) => structuredClone(v))),
    getAllKeys: () => run('getAllKeys', () => [...records.keys()]),
    put: (value, key) => run('put', () => void records.set(key, structuredClone(value))),
    delete: (key) => run('delete', () => void records.delete(key)),
    clear: () => run('clear', () => void records.clear()),
  }
}

export function promisifyRequest(target) {
  if (target?.complete) return Promise.resolve()
  return target.error ? Promise.reject(target.error) : Promise.resolve(target.result)
}

export function createStore(db, name) {
  const records = storeContents(db, name)
  return (mode, callback) =>
    Promise.resolve().then(() => callback(objectStore(`${db}/${name}`, records)))
}

let defaultStore = null
const store = (custom) => custom ?? (defaultStore ??= createStore('keyval-store', 'keyval'))

export const get = (key, custom) => store(custom)('readonly', (s) => promisifyRequest(s.get(key)))

export const set = (key, value, custom) =>
  store(custom)('readwrite', (s) => promisifyRequest(s.put(value, key)))

export const setMany = (entries, custom) =>
  store(custom)('readwrite', (s) => {
    for (const [key, value] of entries) s.put(value, key)
  })

export const getMany = (keys, custom) =>
  store(custom)('readonly', (s) => Promise.all(keys.map((key) => promisifyRequest(s.get(key)))))

export const update = (key, updater, custom) =>
  store(custom)('readwrite', async (s) => {
    const current = await promisifyRequest(s.get(key))
    s.put(updater(current), key)
  })

export const del = (key, custom) =>
  store(custom)('readwrite', (s) => promisifyRequest(s.delete(key)))

export const delMany = (keys, custom) =>
  store(custom)('readwrite', (s) => {
    for (const key of keys) s.delete(key)
  })

export const clear = (custom) => store(custom)('readwrite', (s) => promisifyRequest(s.clear()))

export const keys = (custom) => store(custom)('readonly', (s) => promisifyRequest(s.getAllKeys()))

export const values = (custom) => store(custom)('readonly', (s) => promisifyRequest(s.getAll()))

export const entries = (custom) =>
  store(custom)('readonly', async (s) => {
    const [allKeys, allValues] = [
      await promisifyRequest(s.getAllKeys()),
      await promisifyRequest(s.getAll()),
    ]
    return allKeys.map((key, index) => [key, allValues[index]])
  })
