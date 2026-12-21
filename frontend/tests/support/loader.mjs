/**
 * Module hooks that let `node --test` import the app's own TypeScript, with no installed
 * dependencies. CI runs these tests from a plain checkout, before any `yarn install`.
 *
 * - `@/` resolves to `src/`, and an extensionless import finds its `.ts` file, as Vite does.
 * - Packages (`vue`, `frappe-ui`, ...) resolve to the small in-memory stand-ins in `stubs/`.
 * - A few app modules that boot the whole app when imported (the router, the session, the
 *   service worker) resolve to stand-ins too. Everything else under `src/` is the real file.
 * - A `.ts` file is type-stripped by Node, once private constructor parameters are written
 *   out. Each type it exports also gets an empty `export var` of the same name, because the
 *   source sometimes imports a type without `import type`, which only a bundler forgives.
 */
import { existsSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const src = new URL('../../src/', import.meta.url)
const stubs = new URL('./stubs/', import.meta.url)

const packages = {
  vue: 'vue.mjs',
  'frappe-ui': 'frappe-ui.mjs',
  '@vueuse/core': 'vueuse.mjs',
  'idb-keyval': 'idb-keyval.mjs',
}

/** App modules replaced in tests, by their path under `src/`. */
const appModules = {
  'data/session.ts': 'session.mjs',
  'data/drafts.ts': 'drafts.mjs',
  'data/customEmojis.ts': 'custom-emojis.mjs',
  'data/offline/requests.ts': 'requests.mjs',
  'data/offline/resources.ts': 'resources.mjs',
  'offline.ts': 'offline.mjs',
  'utils/publicAccess.ts': 'public-access.mjs',
  'utils/errorReporting.ts': 'error-reporting.mjs',
}

export async function resolve(specifier, context, nextResolve) {
  if (Object.hasOwn(packages, specifier)) {
    return { url: new URL(packages[specifier], stubs).href, shortCircuit: true }
  }
  let url = null
  if (specifier.startsWith('@/')) url = new URL(specifier.slice(2), src)
  else if (/^\.\.?\//.test(specifier) && context.parentURL?.startsWith(src.href)) {
    url = new URL(specifier, context.parentURL)
  }
  if (!url) return nextResolve(specifier, context)

  url = withExtension(url)
  const stub = appModules[url.pathname.slice(src.pathname.length)]
  return { url: stub ? new URL(stub, stubs).href : url.href, shortCircuit: true }
}

export async function load(url, context, nextLoad) {
  if (!url.startsWith(src.href) || !new URL(url).pathname.endsWith('.ts')) {
    return nextLoad(url, context)
  }
  const file = new URL(url)
  file.search = ''
  const source = plainConstructors(readFileSync(fileURLToPath(file), 'utf8'))
  return {
    format: 'module-typescript',
    source: source + typePlaceholders(source),
    shortCircuit: true,
  }
}

function withExtension(url) {
  if (/\.[a-z]+$/i.test(url.pathname)) return url
  for (const suffix of ['.ts', '/index.ts']) {
    const candidate = new URL(url.href)
    candidate.pathname += suffix
    if (existsSync(fileURLToPath(candidate))) return candidate
  }
  return url
}

const NAME = '[A-Za-z_$][\\w$]*'

/** `constructor(private x: T) {}` declares and assigns a field, which type stripping cannot do. */
function plainConstructors(source) {
  return source.replace(
    new RegExp(`constructor\\(private (${NAME}): ([^,()]+)\\) \\{\\}`, 'g'),
    'private $1: $2\n  constructor($1: $2) { this.$1 = $1 }',
  )
}

function typePlaceholders(source) {
  const values = new Set()
  for (const [, name] of source.matchAll(
    new RegExp(`export\\s+(?:async\\s+)?(?:const|let|var|function\\*?|class)\\s+(${NAME})`, 'g'),
  )) {
    values.add(name)
  }
  const types = new Set()
  for (const [, name] of source.matchAll(
    new RegExp(`export\\s+(?:declare\\s+)?(?:interface|type)\\s+(${NAME})`, 'g'),
  )) {
    types.add(name)
  }
  for (const [, list] of source.matchAll(/export\s+type\s*\{([^}]*)\}/g)) {
    for (const entry of list.split(',')) {
      const name = entry
        .trim()
        .split(/\s+as\s+/)
        .pop()
      if (name) types.add(name)
    }
  }
  const placeholders = [...types].filter((name) => !values.has(name))
  return placeholders.length ? `\nexport var ${placeholders.join(', ')};\n` : '\n'
}
