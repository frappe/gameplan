// The profile bento editor's logic, run against the real modules: how the grid packs cards,
// where a dragged card lands, what the customize draft holds, and when a bound value is
// written. The customize page itself is walked once in cypress/e2e/profile/.
import './support/register.mjs'
import assert from 'node:assert/strict'
import { beforeEach, describe, test } from 'node:test'
import { shellScrollContainer } from './support/stubs/frappe-ui.mjs'
import { withScope } from './support/stubs/vue.mjs'

const bento = '../src/components/ProfileBento/'
const { createProfileBentoLayout, profileBentoRowsForHeight, profileBentoHeightForRows } =
  await import(`${bento}profileBentoLayout.ts`)
const { useProfileBentoDrag } = await import(`${bento}useProfileBentoDrag.ts`)
const { useProfileBentoCustomization } = await import(`${bento}useProfileBentoCustomization.ts`)
const { useProfileFieldDraft } = await import(`${bento}useProfileFieldDraft.ts`)
const { applyProfileBoundValues } = await import(`${bento}profileBoundValues.ts`)
const { profileBoundFields } = await import(`${bento}types.ts`)

/** The computed default: one card per bound field, in the order the server lays them out. */
const defaultCards = () =>
  profileBoundFields.map((spec) => ({
    id: spec.id,
    type: 'Card',
    size: spec.size,
    title: spec.title,
    source: 'field',
    field: spec.field,
    format: spec.format,
  }))
const ids = (cards) => cards.map((card) => card.id)

// 400px wide, 16px gutters, 4 columns: every cell is 88px square.
const WIDTH = 400
const GAP = 16

describe('packing the grid', () => {
  test('lays the default out in three bands', () => {
    const { rects, height } = createProfileBentoLayout(defaultCards(), WIDTH, GAP)
    const at = (id) => {
      const { left, top, width, height } = rects.get(id)
      return [left, top, width, height]
    }
    assert.deepEqual(at('cover'), [0, 0, 400, 88])
    assert.deepEqual(at('avatar'), [0, 104, 88, 88])
    assert.deepEqual(at('full-name'), [104, 104, 88, 88])
    assert.deepEqual(at('bio'), [208, 104, 192, 88])
    assert.deepEqual(at('about'), [0, 208, 400, 192])
    assert.equal(height, 400)
  })

  test('fills the first hole a card fits, in reading order', () => {
    const { rects } = createProfileBentoLayout(
      [
        { id: 'tall', size: '1x2' },
        { id: 'wide', size: '4x1' },
        { id: 'small', size: '1x1' },
      ],
      WIDTH,
      GAP,
    )
    // The wide card cannot share the tall one's rows, so the small one backfills beside it.
    assert.equal(rects.get('wide').top, 208)
    assert.deepEqual([rects.get('small').left, rects.get('small').top], [104, 0])
  })

  test('clamps a card wider than the grid instead of never placing it', () => {
    const { rects } = createProfileBentoLayout([{ id: 'cover', size: '4x1' }], WIDTH, GAP, 2)
    assert.equal(rects.get('cover').width, WIDTH)
  })

  test('grows an expanded card but never shrinks it below its size', () => {
    const grown = createProfileBentoLayout([{ id: 'about', size: '4x2', rows: 3 }], WIDTH, GAP)
    const kept = createProfileBentoLayout([{ id: 'about', size: '4x2', rows: 1 }], WIDTH, GAP)
    assert.equal(grown.rects.get('about').height, profileBentoHeightForRows(3, 88, GAP))
    assert.equal(kept.rects.get('about').height, profileBentoHeightForRows(2, 88, GAP))
  })

  test('turns a measured height into the rows that cover it', () => {
    for (const rows of [1, 2, 5]) {
      const height = profileBentoHeightForRows(rows, 88, GAP)
      assert.equal(profileBentoRowsForHeight(height, 88, GAP), rows)
      assert.equal(profileBentoRowsForHeight(height + 1, 88, GAP), rows + 1)
    }
    assert.equal(profileBentoRowsForHeight(0, 88, GAP), 1)
  })
})

describe('dragging a card', () => {
  // The grid sits 120px down the page; the scroll container shows 0–300px of it.
  const GRID = { left: 40, top: 120 }
  let container
  let frames

  beforeEach(() => {
    globalThis.window = new EventTarget()
    globalThis.document = { body: { classList: { add() {}, remove() {} } } }
    frames = []
    globalThis.requestAnimationFrame = (callback) => frames.push(callback)
    globalThis.cancelAnimationFrame = () => {}
    container = scroller({ top: 0, bottom: 300, scrollHeight: 700 })
    shellScrollContainer.value = null
  })

  /** A scroll container that clamps like the browser's. */
  function scroller({ top, bottom, scrollHeight }) {
    let scrollTop = 0
    const max = scrollHeight - (bottom - top)
    return {
      getBoundingClientRect: () => ({ top, bottom }),
      get scrollTop() {
        return scrollTop
      },
      set scrollTop(value) {
        scrollTop = Math.max(0, Math.min(max, value))
      },
      max,
    }
  }

  /** The grid and its cards, placed where the committed order packs them on screen. */
  function setup(cards = defaultCards()) {
    const drops = []
    const origin = () => ({ left: GRID.left, top: GRID.top - container.scrollTop })
    const slot = (id) => {
      const rect = createProfileBentoLayout(cards, WIDTH, GAP).rects.get(id)
      const { left, top } = origin()
      return {
        left: left + rect.left,
        top: top + rect.top,
        width: rect.width,
        height: rect.height,
        right: left + rect.left + rect.width,
        bottom: top + rect.top + rect.height,
      }
    }
    const grid = {
      getBoundingClientRect: origin,
      querySelector: (selector) => {
        const id = /data-profile-card-id="([^"]+)"/.exec(selector)[1]
        return { getBoundingClientRect: () => slot(id) }
      },
    }
    const drag = withScope(() =>
      useProfileBentoDrag({
        cards: () => cards,
        gridElement: { value: grid },
        gridWidth: { value: WIDTH },
        gap: GAP,
        columns: 4,
        rowSpan: () => undefined,
        enabled: () => true,
        onDrop: (order, cardId) => drops.push({ order, cardId }),
      }),
    )
    return { drag, drops, slot }
  }

  const pointer = (type, x, y) => Object.assign(new Event(type), { clientX: x, clientY: y })
  const settle = () => new Promise((resolve) => setTimeout(resolve))

  /** Press `id`, lift it past the drag threshold, and move it so its middle is at `landing`. */
  async function dragOnto({ drag, slot }, id, landing, grab = 'centre') {
    const source = slot(id)
    const press =
      grab === 'centre'
        ? { x: source.left + source.width / 2, y: source.top + source.height / 2 }
        : { x: source.right - 20, y: source.bottom - 20 }
    const begin = { x: press.x + 10, y: press.y + 10 }
    drag.startPointerDrag(id, pointer('pointerdown', press.x, press.y))
    window.dispatchEvent(pointer('pointermove', begin.x, begin.y))
    await settle()
    assert.equal(drag.draggingCardId.value, id, 'the card is in the air')
    // The pointer, worked back from where the card's own middle has to end up.
    const offset = { x: begin.x - source.left, y: begin.y - source.top }
    const drop = {
      x: landing.x - source.width / 2 + offset.x,
      y: landing.y - source.height / 2 + offset.y,
    }
    window.dispatchEvent(pointer('pointermove', drop.x, drop.y))
    await settle()
    window.dispatchEvent(pointer('pointerup', drop.x, drop.y))
  }

  const middle = (rect) => ({
    x: rect.left + rect.width / 2 - 4,
    y: rect.top + rect.height / 2 - 4,
  })

  test('drops by where the card is, not by where it was grabbed', async () => {
    for (const grab of ['centre', 'corner']) {
      const grid = setup()
      await dragOnto(grid, 'about', middle(grid.slot('cover')), grab)
      assert.deepEqual(grid.drops, [
        { order: ['about', 'cover', 'avatar', 'full-name', 'bio'], cardId: 'about' },
      ])
      grid.drag.dispose()
    }
  })

  test('drops into the gutter between two cards, which is on neither of them', async () => {
    const grid = setup()
    const name = grid.slot('full-name')
    await dragOnto(grid, 'about', { x: name.right + 6, y: name.top + name.height / 2 })
    assert.deepEqual(grid.drops[0].order, ['cover', 'avatar', 'full-name', 'about', 'bio'])
  })

  test('moves a card past a row as soon as it clears the row', async () => {
    const grid = setup()
    const about = grid.slot('about')
    await dragOnto(grid, 'avatar', {
      x: about.left + about.width / 4,
      y: about.top + about.height / 8,
    })
    assert.deepEqual(grid.drops[0].order, ['cover', 'full-name', 'bio', 'avatar', 'about'])
  })

  test('scrolls while the card is held at the bottom edge, and drops where the scroll took it', async () => {
    shellScrollContainer.value = container
    const grid = setup()
    const cover = grid.slot('cover')
    const press = { x: cover.left + cover.width / 2, y: cover.top + cover.height / 2 }
    grid.drag.startPointerDrag('cover', pointer('pointerdown', press.x, press.y))
    window.dispatchEvent(pointer('pointermove', press.x + 10, press.y + 10))
    await settle()
    // Two pixels off the bottom of the container. A held pointer sends no more events, so
    // only the frame loop can move the page from here.
    window.dispatchEvent(pointer('pointermove', press.x, 298))
    await settle()
    assert.deepEqual(ids(grid.drag.dragCards.value).at(-1), 'about', 'not past About yet')

    for (let frame = 0; frame < 60 && frames.length; frame++) frames.shift()()
    assert.equal(container.scrollTop, container.max, 'the page scrolled to the bottom')

    window.dispatchEvent(pointer('pointerup', press.x, 298))
    assert.deepEqual(grid.drops[0].order.at(-1), 'cover')
  })

  test('treats a press that barely moves as a click', async () => {
    const grid = setup()
    const avatar = grid.slot('avatar')
    grid.drag.startPointerDrag('avatar', pointer('pointerdown', avatar.left + 10, avatar.top + 10))
    window.dispatchEvent(pointer('pointermove', avatar.left + 13, avatar.top + 13))
    await settle()
    window.dispatchEvent(pointer('pointerup', avatar.left + 13, avatar.top + 13))
    assert.equal(grid.drag.draggingCardId.value, '')
    assert.deepEqual(grid.drops, [])
  })

  test('drops nothing when the gesture is cancelled', async () => {
    const grid = setup()
    const about = grid.slot('about')
    grid.drag.startPointerDrag('about', pointer('pointerdown', about.left + 50, about.top + 50))
    window.dispatchEvent(pointer('pointermove', about.left + 60, about.top + 60))
    await settle()
    window.dispatchEvent(pointer('pointermove', 50, 130))
    await settle()
    window.dispatchEvent(pointer('pointercancel', 50, 130))
    window.dispatchEvent(pointer('pointerup', 50, 130))
    assert.deepEqual(grid.drops, [])
    assert.deepEqual(grid.drag.dragCards.value, [])
  })
})

describe('the customize draft', () => {
  function editor({ load = { cards: defaultCards(), isDefault: true }, reset = load } = {}) {
    const saved = []
    const source = {
      load: async () => structuredClone(load),
      save: async (cards) => void saved.push(cards),
      reset: async () => (reset instanceof Error ? Promise.reject(reset) : structuredClone(reset)),
    }
    return { draft: useProfileBentoCustomization(source), saved }
  }
  const ticked = (draft) => [...draft.boundFieldsInDraft.value].sort()

  test('ticks exactly the fields whose cards are in the layout', async () => {
    const { draft } = editor()
    await draft.loadDraft()
    assert.deepEqual(ticked(draft), ['bio', 'cover_image', 'full_name', 'image', 'readme'])
    assert.equal(draft.isDefaultLayout.value, true)
    assert.equal(draft.isDirty.value, false)

    // Removing the card in the grid unticks the row: the checklist has no state of its own.
    draft.removeCard('about')
    assert.equal(draft.boundFieldsInDraft.value.has('readme'), false)

    draft.toggleBoundField('bio', false)
    assert.deepEqual(ids(draft.cards.value), ['cover', 'avatar', 'full-name'])

    // Ticking adds the card at its declared size, once, and leaves the selection alone.
    draft.toggleBoundField('bio', true)
    draft.toggleBoundField('bio', true)
    assert.deepEqual(ids(draft.cards.value), ['cover', 'avatar', 'full-name', 'bio'])
    assert.equal(draft.cards.value.at(-1).size, '2x1')
    assert.equal(draft.selectedCardId.value, '')
    assert.equal(draft.isDirty.value, true)
  })

  test('drops the copy of a bound value the read path sends along', async () => {
    const loaded = defaultCards().map((card) =>
      card.id === 'bio' ? { ...card, text: 'A stale copy' } : card,
    )
    const { draft, saved } = editor({ load: { cards: loaded, isDefault: false } })
    await draft.loadDraft()
    await draft.saveDraft()
    assert.equal(saved[0].find((card) => card.id === 'bio').text, undefined)
  })

  test('saves the layout it shows, and leaves the default behind', async () => {
    const { draft, saved } = editor()
    await draft.loadDraft()
    draft.toggleBoundField('cover_image', false)
    draft.reorderCards(['bio', 'avatar', 'full-name', 'about'])
    await draft.saveDraft()

    assert.deepEqual(ids(saved[0]), ['bio', 'avatar', 'full-name', 'about'])
    assert.equal(draft.isDirty.value, false)
    assert.equal(draft.isDefaultLayout.value, false)
  })

  test('ignores a reorder that does not name every card exactly once', async () => {
    const { draft } = editor()
    await draft.loadDraft()
    draft.reorderCards(['about', 'cover'])
    draft.reorderCards(['cover', 'avatar', 'full-name', 'bio', 'about'])
    assert.deepEqual(ids(draft.cards.value), ['cover', 'avatar', 'full-name', 'bio', 'about'])
    assert.equal(draft.isDirty.value, false)
  })

  test('restores the default from the server answer, and a failed restore changes nothing', async () => {
    const failing = editor({ load: { cards: defaultCards().slice(1) }, reset: new Error('503') })
    await failing.draft.loadDraft()
    await assert.rejects(failing.draft.resetDraft())
    assert.deepEqual(ids(failing.draft.cards.value), ['avatar', 'full-name', 'bio', 'about'])
    assert.equal(failing.draft.isResetting.value, false)

    const { draft } = editor({
      load: { cards: defaultCards().slice(1) },
      reset: { cards: defaultCards(), isDefault: true },
    })
    await draft.loadDraft()
    await draft.resetDraft()
    assert.deepEqual(ids(draft.cards.value), ids(defaultCards()))
    assert.equal(draft.isDefaultLayout.value, true)
    assert.equal(draft.isDirty.value, false)
  })

  test('keeps a custom card editable and a bound one tied to the profile', async () => {
    const { draft } = editor()
    await draft.loadDraft()
    draft.addCard('Card')
    const custom = draft.selectedCard.value
    assert.equal(custom.source, 'custom', 'a new card is selected, ready to fill in')

    draft.updateSelectedText('x'.repeat(200))
    assert.equal(custom.text.length, 140)
    assert.equal(draft.selectedTextCharactersLeft.value, 0)

    // A bound card's image is the profile's; an upload onto the card would be lost on save.
    draft.setCardImage('avatar', '/files/upload.png')
    assert.equal(draft.cards.value.find((card) => card.id === 'avatar').image, undefined)
    draft.setCardImage(custom.id, '/files/upload.png')
    assert.equal(custom.image, '/files/upload.png')
  })
})

describe('bound values', () => {
  const profile = {
    user: 'member@example.com',
    full_name: '  ',
    bio: 'Async first.',
    readme: '<p></p>',
    image: '/files/avatar.png',
    cover_image: '/files/cover.png',
    cover_image_position: 140,
  }

  test('shows each bound card its profile value, and an empty field as no value', () => {
    const cards = applyProfileBoundValues(defaultCards(), profile)
    const card = (id) => cards.find((c) => c.id === id)
    assert.equal(card('bio').text, 'Async first.')
    assert.equal(card('avatar').image, '/files/avatar.png')
    // A blank name falls back to the user, and an empty TipTap document is no readme at all.
    assert.equal(card('full-name').text, 'member@example.com')
    assert.equal(card('about').text, undefined)
    // Where the cover sits belongs to the image, so it comes from the profile, clamped.
    assert.equal(card('cover').imagePosition, 100)
  })

  test('leaves a custom card as it is', () => {
    const custom = { id: 'notes', type: 'Card', size: '2x1', source: 'custom', text: 'Mine' }
    assert.deepEqual(applyProfileBoundValues([custom], profile), [custom])
  })
})

describe('staged profile edits', () => {
  const storedValues = {
    bio: 'Async first.',
    readme: '<p>About me</p>',
    image: '',
    cover_image: '/files/cover.png',
    cover_image_position: 30,
    firstName: 'Maya',
    lastName: 'Rao',
  }

  function fieldDraft({ fail = false } = {}) {
    const writes = []
    let reloads = 0
    const stored = { ...storedValues }
    const draft = useProfileFieldDraft({
      editor: () => ({
        isNameLoaded: true,
        firstName: stored.firstName,
        lastName: stored.lastName,
        save: async (update) => {
          if (fail) throw new Error('Could not save')
          writes.push(update)
        },
      }),
      stored: () => stored,
      onSaved: () => void reloads++,
    })
    return { ...draft, writes, reloads: () => reloads }
  }

  test('holds an edit until Save, then writes only what changed', async () => {
    const draft = fieldDraft()
    draft.draft.value.stage({ field: 'bio', value: 'Docs before code.' })
    draft.draft.value.stage({ field: 'cover_image_position', value: 30 })
    assert.equal(draft.draft.value.values.bio, 'Docs before code.')
    assert.deepEqual(draft.writes, [], 'nothing is written while typing')
    assert.equal(draft.isDirty.value, true)

    assert.equal(await draft.save(), true)
    // The cover was staged back onto its stored position, which is no change at all.
    assert.deepEqual(draft.writes, [{ field: 'bio', value: 'Docs before code.' }])
    assert.equal(draft.reloads(), 1)
    assert.equal(draft.isDirty.value, false)
  })

  test('writes a name as a pair, taking the untyped half from the profile', async () => {
    const draft = fieldDraft()
    draft.draft.value.stage({ field: 'full_name', firstName: 'Mira' })
    await draft.save()
    assert.deepEqual(draft.writes, [{ field: 'full_name', firstName: 'Mira', lastName: 'Rao' }])
  })

  test('discards back to the stored value, not to an earlier staged one', () => {
    const draft = fieldDraft()
    draft.draft.value.stage({ field: 'readme', value: '<p>First pass</p>' })
    draft.draft.value.stage({ field: 'readme', value: '<p>Second pass</p>' })
    draft.draft.value.reset('readme')
    assert.equal(draft.draft.value.values.readme, '<p>About me</p>')
    assert.equal(draft.isDirty.value, false)
  })

  test('keeps the staged edit when the write fails, so Save can be pressed again', async () => {
    const draft = fieldDraft({ fail: true })
    draft.draft.value.stage({ field: 'bio', value: 'Not saved yet.' })
    assert.equal(await draft.save(), false)
    assert.equal(draft.draft.value.values.bio, 'Not saved yet.')
    assert.equal(draft.isSaving.value, false)
  })
})
