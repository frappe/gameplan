<template>
  <div class="relative size-full">
    <div v-if="loading" class="absolute inset-0 grid place-items-center">
      <LoadingIndicator class="size-5 text-gray-400" />
    </div>
    <ScrollArea ref="area" orientation="both" class="size-full">
      <div v-if="!loading" class="mx-auto flex w-fit flex-col items-center gap-3 py-1">
        <div
          v-for="(size, i) in sizes"
          :key="i"
          :data-page="i + 1"
          class="overflow-hidden rounded-5 bg-white"
          :style="{
            width: `${pageWidth}px`,
            height: `${(pageWidth * size.height) / size.width}px`,
          }"
        >
          <canvas :ref="(el) => (canvases[i] = el as HTMLCanvasElement)" class="size-full" />
        </div>
      </div>
    </ScrollArea>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'
import { useDebounceFn, useEventListener, useResizeObserver } from '@vueuse/core'
import { LoadingIndicator, ScrollArea } from 'frappe-ui'
import type { PDFDocumentLoadingTask, PDFDocumentProxy, RenderTask } from 'pdfjs-dist'

const MAX_FIT_WIDTH = 900

const props = defineProps<{ url: string; zoom: number }>()
const emit = defineEmits<{ error: []; close: [] }>()

const area = useTemplateRef<InstanceType<typeof ScrollArea>>('area')
const scroller = computed<HTMLElement | null>(() => area.value?.viewportElement ?? null)
const canvases: HTMLCanvasElement[] = []
const loading = ref(true)
const sizes = ref<{ width: number; height: number }[]>([])
const fitWidth = ref(0)
const pageWidth = computed(() => Math.round((fitWidth.value * props.zoom) / 100))

let task: PDFDocumentLoadingTask | null = null
let pdf: PDFDocumentProxy | null = null
let observer: IntersectionObserver | null = null
let drawing: RenderTask | null = null
let pumping = false
const visible = new Set<number>()
const drawnAt = new Map<number, number>()

onMounted(async () => {
  try {
    const pdfjs = await import('pdfjs-dist')
    const { default: workerSrc } = await import('pdfjs-dist/build/pdf.worker.min.mjs?url')
    pdfjs.GlobalWorkerOptions.workerSrc = workerSrc
    task = pdfjs.getDocument({ url: props.url })
    pdf = await task.promise
    const pages = await Promise.all(
      Array.from({ length: pdf.numPages }, (_, i) => pdf!.getPage(i + 1)),
    )
    sizes.value = pages.map((page) => {
      const { width, height } = page.getViewport({ scale: 1 })
      return { width, height }
    })
    measure()
    loading.value = false
    await nextTick()
    observe()
  } catch {
    emit('error')
  }
})

function measure() {
  if (scroller.value) fitWidth.value = Math.min(scroller.value.clientWidth - 16, MAX_FIT_WIDTH)
}

function observe() {
  observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        const n = Number((entry.target as HTMLElement).dataset.page)
        if (entry.isIntersecting) {
          visible.add(n)
        } else {
          visible.delete(n)
          release(n)
        }
      }
      pump()
    },
    { root: scroller.value, rootMargin: '100% 0px' },
  )
  scroller.value?.querySelectorAll('[data-page]').forEach((el) => observer!.observe(el))
}

function release(n: number) {
  const canvas = canvases[n - 1]
  if (canvas && drawnAt.has(n)) {
    canvas.width = 0
    canvas.height = 0
  }
  drawnAt.delete(n)
}

async function pump() {
  if (pumping) return
  pumping = true
  try {
    while (pdf) {
      const target = Math.round(pageWidth.value * (window.devicePixelRatio || 1))
      const next = [...visible].sort((a, b) => a - b).find((n) => drawnAt.get(n) !== target)
      if (!next) break
      await draw(next, target)
    }
  } catch {
    return
  } finally {
    pumping = false
  }
}

async function draw(n: number, target: number) {
  const page = await pdf!.getPage(n)
  const canvas = canvases[n - 1]
  if (!canvas || !visible.has(n)) return
  const viewport = page.getViewport({ scale: target / page.getViewport({ scale: 1 }).width })
  const offscreen = document.createElement('canvas')
  offscreen.width = Math.floor(viewport.width)
  offscreen.height = Math.floor(viewport.height)
  drawing = page.render({ canvas: offscreen, viewport })
  try {
    await drawing.promise
  } catch (error) {
    if ((error as Error)?.name !== 'RenderingCancelledException') drawnAt.set(n, target)
    return
  } finally {
    drawing = null
  }
  if (!visible.has(n)) return
  canvas.width = offscreen.width
  canvas.height = offscreen.height
  canvas.getContext('2d')?.drawImage(offscreen, 0, 0)
  drawnAt.set(n, target)
}

const redraw = useDebounceFn(() => {
  drawing?.cancel()
  pump()
}, 150)

watch(pageWidth, redraw)
useResizeObserver(scroller, measure)
useEventListener(scroller, 'click', (event: MouseEvent) => {
  if (!(event.target as Element).closest('[data-page]')) emit('close')
})

onBeforeUnmount(() => {
  observer?.disconnect()
  drawing?.cancel()
  pdf = null
  task?.destroy()
})
</script>
