<template>
  <div class="flex h-full flex-1" v-if="task.doc">
    <div class="w-full flex-1">
      <div class="relative p-3 sm:p-6">
        <div class="absolute right-0 top-0 p-6" v-show="task.setValue.loading">
          <LoadingText text="Saving..." />
        </div>
        <div class="mb-2 flex items-center justify-between space-x-2">
          <input
            type="text"
            placeholder="Title"
            class="-ms-0.5 w-full rounded-1 border-none p-0.5 text-3xl-semibold bg-surface-base text-ink-gray-8 focus:outline-none focus:ring-2 focus:ring-outline-gray-3"
            :readonly="!canWriteTask"
            @blur="
              canEditTask
                ? setTaskValue({ title: ($event.target as HTMLInputElement).value })
                : null
            "
            v-model="task.doc.title"
            v-focus
          />
          <DropdownMoreOptions
            v-if="canEditTask"
            align="end"
            :options="[
              {
                label: 'Delete',
                onClick: deleteTask,
                condition: () => canEditTask && canDeleteContent(task.doc, space, useSessionUser()),
              },
            ]"
          />
        </div>
        <TaskDescriptionEditor
          ref="description"
          editor-class="prose-v3 max-w-none focus-within:ring-2 focus-within:ring-outline-gray-3 rounded-1 p-0.5 -ms-0.5 min-h-[4rem]"
          placeholder="Description"
          :content="task.doc.description"
          :editable="canWriteTask"
          @blur="
            canEditTask && !$refs.description.editor.isEmpty
              ? setTaskValue({ description: $refs.description.editor.getHTML() })
              : null
          "
        />
        <div class="mt-8 flex flex-wrap items-center gap-2 sm:hidden">
          <Combobox
            placeholder="Assign a user"
            :options="assignableUsers"
            :modelValue="task.doc.assigned_to"
            :disabled="!canEditTask"
            @update:modelValue="changeAssignee"
          />
          <DatePicker
            v-model="task.doc.due_date"
            variant="subtle"
            placeholder="Due date"
            format="D MMM, YYYY"
            :disabled="!canEditTask"
            @update:modelValue="setTaskValue({ due_date: $event })"
          />
          <Dropdown :options="statusOptions" :disabled="!canEditTask">
            <Button :disabled="!canEditTask">
              <template #prefix>
                <TaskStatusIcon :status="task.doc.status" />
              </template>
              {{ task.doc.status || 'Set status' }}
            </Button>
          </Dropdown>
          <Dropdown :options="priorityOptions" :disabled="!canEditTask">
            <Button :disabled="!canEditTask">
              <template v-if="task.doc.priority" #prefix>
                <TaskPriorityIcon :priority="task.doc.priority" />
              </template>
              {{ task.doc.priority || 'Set priority' }}
            </Button>
          </Dropdown>
          <Combobox
            placeholder="Select space"
            :options="spaceOptions"
            :modelValue="spaceMove.shown(task.doc.project)"
            :disabled="!canEditTask"
            @update:modelValue="changeSpace"
          />
        </div>
        <CommentsList
          class="mt-8"
          doctype="GP Task"
          :name="taskId"
          :space="space"
          :read-only-mode="readOnlyMode"
        />
      </div>
    </div>
    <div class="hidden w-[20rem] shrink-0 border-l sm:block">
      <div class="grid grid-cols-[max-content_minmax(0,1fr)] items-center gap-x-4 gap-y-6 p-6 text-base text-ink-gray-6">
        <div>Assignee</div>
        <div>
          <Combobox
            class="w-full"
            placeholder="Assign a user"
            :options="assignableUsers"
            :modelValue="task.doc.assigned_to"
            :disabled="!canEditTask"
            @update:modelValue="changeAssignee"
            align="end"
          >
            <template #item-prefix="{ item }">
              <UserAvatar :user="item.value" size="xs" />
            </template>
          </Combobox>
        </div>
        <div>Due Date</div>
        <div>
          <DatePicker
            v-model="task.doc.due_date"
            variant="subtle"
            placeholder="Due date"
            format="D MMM, YYYY"
            align="end"
            :disabled="!canEditTask"
            @update:modelValue="setTaskValue({ due_date: $event })"
          />
        </div>
        <div>Space</div>
        <div>
          <Combobox
            class="w-full"
            placeholder="Select space"
            align="end"
            :options="spaceOptions"
            :modelValue="spaceMove.shown(task.doc.project)"
            :disabled="!canEditTask"
            @update:modelValue="changeSpace"
          />
        </div>
        <div>Status</div>
        <div>
          <!-- statusOptions carry an onClick for the mobile Dropdown; Select ignores it, so
               the desktop control has to persist the change itself. -->
          <Select
            v-model="task.doc.status"
            :options="statusOptions"
            placeholder="Set status"
            :disabled="!canEditTask"
            @update:modelValue="setTaskValue({ status: $event })"
          >
            <template #item-prefix="{ item }">
              <TaskStatusIcon :status="item.value" />
            </template>
          </Select>
        </div>
        <div>Priority</div>
        <div>
          <Select
            v-model="task.doc.priority"
            :options="priorityOptions"
            placeholder="Set priority"
            :disabled="!canEditTask"
            @update:modelValue="setTaskValue({ priority: $event })"
          >
            <template #item-prefix="{ item }">
              <TaskPriorityIcon :priority="item.value" />
            </template>
          </Select>
        </div>
      </div>
    </div>
  </div>
  <OfflineContentFallback
    v-else-if="loadFailure"
    class="mx-auto mt-14 max-w-2xl px-6"
    v-bind="loadFailure"
    @retry="task.reload()"
  />
</template>

<script setup lang="ts">
import { h, computed, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import TaskDescriptionEditor from '@/components/editor/TaskDescriptionEditor.vue'
import CommentsList from '@/components/CommentsList.vue'
import TaskStatusIcon from '@/components/NewTaskDialog/TaskStatusIcon.vue'
import TaskPriorityIcon from '@/components/icons/TaskPriorityIcon.vue'
import DropdownMoreOptions from './DropdownMoreOptions.vue'
import OfflineContentFallback from './OfflineContentFallback.vue'
import {
  LoadingText,
  DatePicker,
  Button,
  Combobox,
  Select,
  Dropdown,
  dialog,
  toast,
} from 'frappe-ui'
import UserAvatar from '@/components/UserAvatar.vue'
import { vFocus } from '@/directives'
import { activeUsers } from '@/data/users'
import { useGroupedSpaceOptions } from '@/data/groupedSpaces'
import { getSpace, useSpace } from '@/data/spaces'
import { provideThreadReactions } from '@/data/reactions'
import { useTask, useTaskSpaceMove } from '@/data/tasks'
import { GPTask } from '@/types/doctypes'
import { useSessionUser } from '@/data/users'
import { canDeleteContent, canEditContent } from '@/utils/permissions'
import { spaces } from '@/data/spaces'
import { useCommandPaletteCommands } from './CommandPalette/registry'
import { isOnline } from '@/data/online'
import { useLoadFailure } from '@/data/loadFailure'

const props = defineProps<{
  taskId: string
  readOnlyMode?: boolean
}>()

const router = useRouter()
const route = useRoute()

const task = useTask(() => props.taskId)
provideThreadReactions('GP Task', props.taskId)
const loadFailure = useLoadFailure(task, 'this task')
// `useSpace` rather than a bare `getSpace`, which throws on an undefined id. `canEditTask`
// reads this while a task that is not loaded yet still has no document.
const space = useSpace(() => task.doc?.project)
const canEditTask = computed(
  () => !props.readOnlyMode && canEditContent(task.doc, space.value, useSessionUser()),
)
const canWriteTask = computed(() => canEditTask.value && isOnline.value)

function setTaskValue(values: Parameters<typeof task.setValue.submit>[0]) {
  task.setValue.submit(values).catch(showSaveError)
}

function showSaveError() {
  toast.error('Could not save the task')
}

function deleteTask() {
  if (!canEditTask.value) return

  dialog.danger({
    title: 'Delete task',
    message: 'Are you sure you want to delete this task?',
    onConfirm: async () => {
      await task.delete.submit()
      router.back()
    },
  })
}

// The task resource is cached across mounts, so the callback must not outlive this one.
onUnmounted(
  task.onSuccess((doc) => {
    if (['Task', 'SpaceTask'].includes(route.name as string) && route.params.taskId === doc.name) {
      task.trackVisit.submit().catch(() => {})
    }
  }),
)

const assignableUsers = computed<{ label: string; value: string }[]>(() => {
  return [
    {
      label: 'No Assignee',
      value: '<no_assignee>',
    },
  ].concat(
    ...activeUsers.value.map((user) => ({
      label: user.full_name,
      value: user.name,
    })),
  )
})

const statusOptions = computed(() =>
  (['Backlog', 'Todo', 'In Progress', 'Done', 'Canceled'] as Array<GPTask['status']>).map(
    (status) => ({
      icon: () => h(TaskStatusIcon, { status }),
      label: status,
      value: status,
      onClick: () => canEditTask.value && setTaskValue({ status }),
    }),
  ),
)

const priorityOptions = computed(() =>
  (['Low', 'Medium', 'High'] as Array<GPTask['priority']>).map((priority) => ({
    icon: () => h(TaskPriorityIcon, { priority }),
    label: priority,
    value: priority,
    onClick: () => canEditTask.value && setTaskValue({ priority }),
  })),
)

const spaceOptions = useGroupedSpaceOptions({ filterFn: (space) => !space.archived_at })

useCommandPaletteCommands(
  computed(() => {
    if (!task.doc || !canEditTask.value) return []

    return [
      ...statusOptions.value.map((status) => ({
        title: `Set status to ${status.label}`,
        name: `task-status-${status.value}`,
        group: 'Task',
        icon: status.icon,
        aliases: ['status', status.label],
        onClick: status.onClick,
        defaultScore: task.doc?.status === status.value ? 0 : 2,
      })),
      ...priorityOptions.value.map((priority) => ({
        title: `Set priority to ${priority.label}`,
        name: `task-priority-${priority.value}`,
        group: 'Task',
        icon: priority.icon,
        aliases: ['priority', priority.label],
        onClick: priority.onClick,
        defaultScore: task.doc?.priority === priority.value ? 0 : 2,
      })),
      ...assignableUsers.value.map((user) => ({
        title: user.value === '<no_assignee>' ? 'Clear assignee' : `Assign to ${user.label}`,
        name: `task-assignee-${user.value}`,
        group: 'Task',
        icon: 'lucide-user-round',
        aliases: ['assignee', 'assign', user.label],
        onClick: () => changeAssignee(user.value),
        defaultScore: task.doc?.assigned_to === user.value ? 0 : 1,
      })),
      ...spaces.data
        .filter((space) => !space.archived_at && space.name !== spaceMove.shown(task.doc?.project))
        .map((space) => ({
          title: `Move task to ${space.title}`,
          name: `task-space-${space.name}`,
          group: 'Task',
          icon: 'lucide-log-out',
          aliases: ['move task', 'change space', space.title, space.team_title],
          onClick: () => changeSpace(space.name),
          defaultScore: 1,
        })),
      {
        title: 'Delete task',
        name: 'task-delete',
        group: 'Task',
        icon: 'lucide-trash-2',
        aliases: ['remove task'],
        onClick: deleteTask,
        condition: () =>
          canEditTask.value && canDeleteContent(task.doc, space.value, useSessionUser()),
        defaultScore: 1,
      },
    ]
  }),
)

// The combobox emits null while its search text is being cleared, before the user has
// picked anything. Saving that would unassign the task (and log an activity for it) every
// time someone types to filter the list. Clearing is a deliberate choice made through the
// "<no_assignee>" option instead.
function changeAssignee(option: string | null) {
  if (!canEditTask.value || option == null) return
  setTaskValue({ assigned_to: option === '<no_assignee>' ? '' : option })
}

const spaceMove = useTaskSpaceMove(() => props.taskId)
// The move outlives this page. Only a mounted page follows the task to its new space.
onUnmounted(spaceMove.onSaved(updateRoute))

function changeSpace(option: string | null) {
  if (!canEditTask.value || !task.doc || option == null) return
  spaceMove.change(option)
}

function updateRoute(spaceId: string | undefined) {
  if (task.doc) {
    router.replace({
      name: spaceId ? 'SpaceTask' : 'Task',
      params: spaceId
        ? {
            communityId: getSpace(spaceId)?.team,
            taskId: task.doc.name,
            spaceId,
          }
        : {
            taskId: task.doc.name,
          },
    })
  }
}
</script>
