<template>
  <Teleport to="body">
    <Transition
      enter-active-class="transition-opacity duration-150 ease-in-out"
      leave-active-class="transition-opacity duration-150 ease-in-out"
      enter-from-class="opacity-0"
      leave-to-class="opacity-0"
      appear
    >
      <div
        v-if="file"
        ref="viewer"
        tabindex="-1"
        class="fixed inset-0 z-50 flex flex-col bg-black text-white outline-none sm:bg-black/90"
        role="dialog"
        aria-modal="true"
        :aria-label="file.name"
      >
        <header class="grid grid-cols-[1fr_auto_1fr] items-center gap-3 p-4">
          <div class="flex min-w-0 items-center gap-2.5">
            <UserAvatar :user="file.owner" size="lg" class="hidden shrink-0 sm:block" />
            <div class="hidden min-w-0 sm:block">
              <div class="truncate text-base-medium">{{ author }}</div>
              <div class="mt-0.5 text-sm text-gray-400">{{ sentAt }}</div>
            </div>
          </div>

          <div class="flex items-center gap-3">
            <div v-if="files.length > 1" :class="group">
              <Tooltip text="Previous">
                <button
                  :class="[control, 'rounded-l-4']"
                  aria-label="Previous file"
                  :disabled="index === 0"
                  @click="go(-1)"
                >
                  <span class="lucide-chevron-left size-4" />
                </button>
              </Tooltip>
              <span class="select-none px-2 text-sm tabular-nums text-gray-400">
                {{ index + 1 }}/{{ files.length }}
              </span>
              <Tooltip text="Next">
                <button
                  :class="[control, 'rounded-r-4']"
                  aria-label="Next file"
                  :disabled="index === files.length - 1"
                  @click="go(1)"
                >
                  <span class="lucide-chevron-right size-4" />
                </button>
              </Tooltip>
            </div>

            <div v-if="zoomable" :class="[group, 'hidden sm:flex']">
              <Tooltip text="Zoom out">
                <button :class="[control, 'rounded-l-4']" aria-label="Zoom out" @click="zoomBy(-1)">
                  <span class="lucide-minus size-4" />
                </button>
              </Tooltip>
              <Tooltip text="Reset zoom">
                <button :class="[control, 'text-sm text-gray-400']" @click="setZoom(100)">
                  {{ zoom }}%
                </button>
              </Tooltip>
              <Tooltip text="Zoom in">
                <button :class="[control, 'rounded-r-4']" aria-label="Zoom in" @click="zoomBy(1)">
                  <span class="lucide-plus size-4" />
                </button>
              </Tooltip>
            </div>

            <div :class="group">
              <Tooltip text="Download">
                <button
                  :class="[control, 'rounded-l-4', !canShare && 'max-sm:rounded-r-4']"
                  aria-label="Download"
                  @click="downloadFile(file)"
                >
                  <span class="lucide-download size-4" />
                </button>
              </Tooltip>
              <Tooltip v-if="canShare" text="Share">
                <button :class="[control, 'max-sm:rounded-r-4']" aria-label="Share" @click="share">
                  <span class="lucide-share-2 size-4" />
                </button>
              </Tooltip>
              <Tooltip :text="isFullscreen ? 'Exit fullscreen' : 'Enter fullscreen'">
                <button
                  :class="[control, 'hidden rounded-r-4 sm:block']"
                  :aria-label="isFullscreen ? 'Exit fullscreen' : 'Enter fullscreen'"
                  @click="toggleFullscreen"
                >
                  <span
                    :class="isFullscreen ? 'lucide-minimize' : 'lucide-maximize'"
                    class="size-4"
                  />
                </button>
              </Tooltip>
            </div>
          </div>

          <div class="flex justify-end">
            <div :class="group">
              <Tooltip text="Close">
                <button :class="[control, 'rounded-4']" aria-label="Close" @click="emit('close')">
                  <span class="lucide-x size-4" />
                </button>
              </Tooltip>
            </div>
          </div>
        </header>

        <div
          ref="stage"
          class="relative flex min-h-0 flex-1 items-center justify-center overflow-hidden"
          :class="file.kind !== 'pdf' && 'px-3 sm:px-16'"
          @click.self="emit('close')"
        >
          <img
            v-if="file.kind === 'image'"
            ref="image"
            :key="file.url"
            :src="file.url"
            :alt="file.name"
            draggable="false"
            class="max-h-full max-w-full select-none rounded-5 object-contain"
            :class="[
              dragging ? 'cursor-grabbing' : 'transition-transform duration-150',
              zoom > 100 ? 'touch-none' : '',
              zoom > 100 && !dragging ? 'cursor-grab' : '',
              zoom <= 100 ? 'cursor-zoom-in' : '',
            ]"
            :style="{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom / 100})` }"
            @dblclick="toggleZoom"
            @pointerdown="startDrag"
            @pointermove="drag"
            @pointerup="endDrag"
            @pointercancel="endDrag"
          />
          <video
            v-else-if="file.kind === 'video'"
            :key="file.url"
            :src="file.url"
            controls
            autoplay
            class="max-h-full max-w-full rounded-5"
          />
          <PdfPages
            v-else-if="file.kind === 'pdf' && !pdfFailed"
            :key="file.url"
            :url="file.url"
            :zoom="zoom"
            @error="pdfFailed = true"
            @close="emit('close')"
          />
          <div
            v-else
            class="flex w-80 max-w-full flex-col items-center rounded-7 bg-gray-900 px-6 py-8 text-center"
          >
            <div class="grid size-16 place-items-center rounded-6 bg-white/10">
              <span :class="[fileIcon(file.name), 'size-8 text-gray-200']" aria-hidden="true" />
            </div>
            <div class="mt-4 text-sm text-gray-400">No preview available</div>
            <button
              class="mt-4 rounded-6 bg-white px-3 py-1.5 text-base-medium text-gray-900 transition-colors hover:bg-gray-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40"
              @click="downloadFile(file)"
            >
              Download
            </button>
          </div>
        </div>

        <footer class="flex items-center justify-center gap-2 px-4 pb-5 pt-3">
          <span class="truncate text-base-medium">{{ file.name }}</span>
          <span
            v-if="file.size"
            class="shrink-0 rounded-full bg-white/10 px-2 py-0.5 text-xs text-gray-300"
          >
            {{ formatBytes(file.size) }}
          </span>
        </footer>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, useTemplateRef, watch } from 'vue'
import { useEventListener, useFullscreen } from '@vueuse/core'
import { Tooltip, dayjsLocal, toast } from 'frappe-ui'
import UserAvatar from '@/components/UserAvatar.vue'
import { useSessionUser, useUser } from '@/data/users'
import { downloadFile, fileIcon, formatBytes, type ViewerFile } from './messageFiles'
import PdfPages from './PdfPages.vue'

const ZOOM_STEP = 25
const MIN_ZOOM = 25
const MAX_ZOOM = 300
const DOUBLE_CLICK_ZOOM = 200

const props = defineProps<{
  files: ViewerFile[]
  start: number
}>()

const emit = defineEmits<{ close: [] }>()

const group = 'flex items-center rounded-4 bg-black/65'
const control =
  'p-2 text-white transition-colors hover:bg-gray-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-white/40 disabled:opacity-40 disabled:hover:bg-transparent'

const sessionUser = useSessionUser()
const viewer = useTemplateRef<HTMLElement>('viewer')
const { isFullscreen, toggle: toggleFullscreen } = useFullscreen(viewer)
const index = ref(Math.max(0, props.start))
const zoom = ref(100)
const pan = ref({ x: 0, y: 0 })
const dragging = ref(false)
const image = useTemplateRef<HTMLImageElement>('image')
const file = computed(() => props.files[index.value])
const author = computed(() =>
  file.value.owner === sessionUser.name ? 'You' : useUser(file.value.owner).full_name,
)
const sentAt = computed(() => dayjsLocal(file.value.creation).format('D MMM YYYY, h:mm A'))
const canShare = typeof navigator !== 'undefined' && 'share' in navigator && 'canShare' in navigator
const pdfFailed = ref(false)
const zoomable = computed(
  () => file.value.kind === 'image' || (file.value.kind === 'pdf' && !pdfFailed.value),
)

watch(index, () => {
  zoom.value = 100
  pan.value = { x: 0, y: 0 }
  pdfFailed.value = false
})

function go(step: number) {
  index.value = Math.min(Math.max(index.value + step, 0), props.files.length - 1)
}

type Point = { clientX: number; clientY: number }

function clampPan(x: number, y: number) {
  const el = image.value
  const area = stage.value
  if (!el || !area) return { x: 0, y: 0 }
  const scale = zoom.value / 100
  const maxX = Math.max(0, (el.offsetWidth * scale - area.clientWidth) / 2)
  const maxY = Math.max(0, (el.offsetHeight * scale - area.clientHeight) / 2)
  return {
    x: Math.min(Math.max(x, -maxX), maxX),
    y: Math.min(Math.max(y, -maxY), maxY),
  }
}

function setZoom(value: number, anchor?: Point) {
  const previous = zoom.value
  zoom.value = Math.round(Math.min(Math.max(value, MIN_ZOOM), MAX_ZOOM))
  const ratio = zoom.value / previous
  let px = 0
  let py = 0
  const rect = stage.value?.getBoundingClientRect()
  if (anchor && rect) {
    px = anchor.clientX - (rect.left + rect.width / 2)
    py = anchor.clientY - (rect.top + rect.height / 2)
  }
  pan.value = clampPan(px - (px - pan.value.x) * ratio, py - (py - pan.value.y) * ratio)
}

function toggleZoom(event: MouseEvent) {
  if (zoom.value > 100) setZoom(100)
  else setZoom(DOUBLE_CLICK_ZOOM, event)
}

const pointers = new Set<number>()
let dragFrom = { x: 0, y: 0, panX: 0, panY: 0 }

function startDrag(event: PointerEvent) {
  pointers.add(event.pointerId)
  if (zoom.value <= 100 || pointers.size > 1) {
    dragging.value = false
    return
  }
  image.value?.setPointerCapture(event.pointerId)
  dragFrom = { x: event.clientX, y: event.clientY, panX: pan.value.x, panY: pan.value.y }
  dragging.value = true
}

function drag(event: PointerEvent) {
  if (!dragging.value) return
  pan.value = clampPan(
    dragFrom.panX + event.clientX - dragFrom.x,
    dragFrom.panY + event.clientY - dragFrom.y,
  )
}

function endDrag(event: PointerEvent) {
  pointers.delete(event.pointerId)
  dragging.value = false
}

function zoomBy(direction: number) {
  setZoom(zoom.value + direction * ZOOM_STEP)
}

const stage = useTemplateRef<HTMLElement>('stage')
let pinchStart = 0
let pinchZoom = 100

function distance(touches: TouchList) {
  return Math.hypot(
    touches[1].clientX - touches[0].clientX,
    touches[1].clientY - touches[0].clientY,
  )
}

useEventListener(
  stage,
  'wheel',
  (event: WheelEvent) => {
    if (!zoomable.value || (file.value.kind === 'pdf' && !event.ctrlKey)) return
    event.preventDefault()
    const change = -event.deltaY * (event.ctrlKey ? 0.5 : 0.2)
    let next = zoom.value + change
    const crossesFit = (zoom.value - 100) * (next - 100) < 0
    if (crossesFit && Math.abs(next - 100) < Math.abs(change) * 1.5) next = 100
    setZoom(next, file.value.kind === 'image' ? event : undefined)
  },
  { passive: false },
)

useEventListener(
  stage,
  'touchstart',
  (event: TouchEvent) => {
    if (event.touches.length !== 2 || file.value.kind !== 'image') return
    pinchStart = distance(event.touches)
    pinchZoom = zoom.value
  },
  { passive: true },
)

useEventListener(
  stage,
  'touchmove',
  (event: TouchEvent) => {
    if (event.touches.length !== 2 || !pinchStart) return
    event.preventDefault()
    const [a, b] = [event.touches[0], event.touches[1]]
    setZoom((pinchZoom * distance(event.touches)) / pinchStart, {
      clientX: (a.clientX + b.clientX) / 2,
      clientY: (a.clientY + b.clientY) / 2,
    })
  },
  { passive: false },
)

useEventListener(stage, 'touchend', () => (pinchStart = 0))

async function share() {
  const current = file.value
  try {
    const blob = await (await fetch(current.url)).blob()
    const shared = new File([blob], current.name, { type: blob.type })
    if (!navigator.canShare({ files: [shared] })) {
      toast.error("This file can't be shared from this browser")
      return
    }
    await navigator.share({ files: [shared], title: current.name })
  } catch (error) {
    if ((error as DOMException)?.name !== 'AbortError') toast.error('Could not share this file')
  }
}

useEventListener(window, 'keydown', (event: KeyboardEvent) => {
  if (event.key === 'Escape') {
    if (isFullscreen.value) return
    event.preventDefault()
    event.stopPropagation()
    emit('close')
  } else if (event.key === 'ArrowLeft') go(-1)
  else if (event.key === 'ArrowRight') go(1)
})

onMounted(() => viewer.value?.focus())
</script>
