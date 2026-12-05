<template>
  <div class="relative flex items-center text-p-base text-ink-gray-5">
    <div
      class="me-3 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-surface-gray-2 text-ink-gray-8"
    >
      <span class="lucide-lock h-4 w-4" v-if="activity.action === 'Discussion Closed'" />
      <span class="lucide-unlock h-4 w-4" v-else-if="activity.action === 'Discussion Reopened'" />
      <span
        class="lucide-edit-3 h-4 w-4"
        v-else-if="activity.action === 'Discussion Title Changed'"
      />
      <span class="lucide-pin h-4 w-4" v-else-if="activity.action === 'Discussion Pinned'" />
      <span class="lucide-pin-off h-4 w-4" v-else-if="activity.action === 'Discussion Unpinned'" />
      <span
        class="lucide-corner-up-right h-4 w-4"
        v-else-if="activity.action === 'Discussion Moved'"
      />
      <span
        class="lucide-badge-check h-4 w-4"
        v-else-if="activity.action === 'Comment Highlighted'"
      />
      <span
        class="lucide-badge-x h-4 w-4"
        v-else-if="activity.action === 'Comment Unhighlighted'"
      />
      <span class="lucide-edit-3 h-4 w-4" v-else-if="activity.action === 'Task Value Changed'" />
      <span
        class="lucide-corner-down-right h-4 w-4"
        v-else-if="activity.action === 'Discussion Referenced'"
      />
    </div>
    <p>
      <UserProfileLink class="font-medium text-ink-gray-7 hover:text-ink-gray-5" :user="user.name">
        {{ user.full_name }}
      </UserProfileLink>
      <span v-if="activity.action == 'Discussion Closed'"> closed this discussion</span>
      <span v-if="activity.action == 'Discussion Reopened'"> reopened this discussion</span>
      <span v-if="activity.action == 'Discussion Pinned'"> pinned this discussion</span>
      <span v-if="activity.action == 'Discussion Unpinned'"> unpinned this discussion</span>
      <span v-if="activity.action == 'Discussion Referenced'">
        referenced this discussion in
        <router-link
          :to="
            discussionRoute(
              activity.data.project!,
              activity.data.discussion!,
              activity.data.comment,
            )
          "
          class="text-ink-gray-8 hover:text-ink-gray-5"
        >
          {{ activity.data.title }}
        </router-link>
      </span>
      <template
        v-if="
          activity.action == 'Comment Highlighted' || activity.action == 'Comment Unhighlighted'
        "
      >
        {{
          activity.action == 'Comment Highlighted'
            ? ' accepted '
            : ' removed the accepted answer from '
        }}
        <button
          v-if="activity.data.comment_owner"
          type="button"
          class="text-ink-gray-8 hover:text-ink-gray-5"
          @click="emit('open-comment', activity.data.comment)"
        >
          {{ $user(activity.data.comment_owner).full_name }}'s reply
        </button>
        <template v-else>a reply</template>
        <template v-if="activity.action == 'Comment Highlighted'"> as the answer</template>
      </template>
      <span v-if="activity.action == 'Discussion Title Changed'">
        changed the title from
        <span class="text-ink-gray-8">{{ activity.data.old_title }}</span> to
        <span class="text-ink-gray-8">{{ activity.data.new_title }}</span>
      </span>
      <span v-if="activity.action == 'Discussion Moved'">
        moved this discussion from
        <router-link
          :to="{
            name: 'Space',
            params: {
              communityId: getSpace(activity.data.old_project)?.team,
              spaceId: activity.data.old_project,
            },
          }"
          class="text-ink-gray-8 hover:text-ink-gray-5"
        >
          {{ spaceTitle(activity.data.old_project) }}
        </router-link>
        to
        <router-link
          :to="{
            name: 'Space',
            params: {
              communityId: getSpace(activity.data.new_project)?.team,
              spaceId: activity.data.new_project,
            },
          }"
          class="text-ink-gray-8 hover:text-ink-gray-5"
        >
          {{ spaceTitle(activity.data.new_project) }}
        </router-link>
      </span>
      <span class="text-ink-gray-5" v-if="activity.action == 'Task Value Changed'">
        <template v-if="activity.data.field === 'assigned_to'">
          <template v-if="assignedUser">
            assigned this to
            <UserProfileLink
              class="font-medium text-ink-gray-7 hover:text-ink-gray-5"
              :user="assignedUser.name"
            >
              {{ assignedUser.full_name }}
            </UserProfileLink>
          </template>
          <template v-else>unassigned this</template>
        </template>
        <template v-else-if="activity.data.field === 'description'">
          updated the description
        </template>
        <template v-else-if="activity.data.field === 'project'">
          changed project
          <span v-if="activity.data.old_value">from&nbsp;</span>
          <router-link
            :to="{
              name: 'Space',
              params: {
                communityId: getSpace(activity.data.old_value)?.team,
                spaceId: activity.data.old_value,
              },
            }"
            class="text-ink-gray-8 hover:text-ink-gray-5"
          >
            {{ spaceTitle(activity.data.old_value) }}
          </router-link>
          to
          <router-link
            :to="{
              name: 'Space',
              params: {
                communityId: getSpace(activity.data.new_value)?.team,
                spaceId: activity.data.new_value,
              },
            }"
            class="text-ink-gray-8 hover:text-ink-gray-5"
          >
            {{ spaceTitle(activity.data.new_value) }}
          </router-link>
        </template>
        <template v-else>
          changed {{ activity.data.field_label }}
          <span v-if="activity.data.old_value">from&nbsp;</span>
          <span class="text-ink-gray-7">{{ activity.data.old_value }}</span> to
          <span class="text-ink-gray-7">{{ activity.data.new_value }}</span>
        </template> </span
      >&nbsp;<Tooltip :text="fullTimestamp(activity.creation)">
        <time class="text-ink-gray-5" :datetime="activity.creation">
          {{ timeAgo(activity.creation) }}
        </time>
      </Tooltip>
    </p>
  </div>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { dayjsLocal, Tooltip } from 'frappe-ui'
import { timeAgo } from '@/utils'
import UserProfileLink from './UserProfileLink.vue'
import { getSpace } from '@/data/spaces'
import { fullTimestamp } from '@/utils'
import { spaceTitle } from '@/utils/formatters'
import { discussionRoute } from '@/utils/discussionLinks'
import { useUser } from '@/data/users'

interface Activity {
  action: string
  user: string
  creation: string
  data: {
    old_title?: string
    new_title?: string
    old_project?: string
    new_project?: string
    field?: string
    field_label?: string
    old_value?: string
    new_value?: string
    discussion?: string
    comment?: string
    title?: string
    project?: string
    comment_owner?: string
  }
}

const props = defineProps<{
  activity: Activity
}>()

const emit = defineEmits<{
  'open-comment': [comment: string]
}>()

const user = computed(() => useUser(props.activity.user))
// Clearing an assignee logs the same activity with an empty new_value, so there is no
// user to name — the template renders "unassigned this" instead.
const assignedUser = computed(() =>
  props.activity.data?.new_value ? useUser(props.activity.data.new_value) : null,
)
</script>
