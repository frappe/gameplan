// defining global components and properties here for autocompletion
// https://github.com/johnsoncodehk/volar/tree/master/extensions/vscode-vue-language-features

import { isSessionUser } from './data/session'
import { useUser } from './data/users'
import { getPlatform } from './utils'

declare module '@vue/runtime-core' {
  export interface GlobalComponents {
    RouterLink: (typeof import('vue-router'))['RouterLink']
    RouterView: (typeof import('vue-router'))['RouterView']
    Button: (typeof import('frappe-ui'))['Button']
    Input: (typeof import('frappe-ui'))['Input']
    TextInput: (typeof import('frappe-ui'))['TextInput']
    ErrorMessage: (typeof import('frappe-ui'))['ErrorMessage']
    Dialog: (typeof import('frappe-ui'))['Dialog']
    FeatherIcon: (typeof import('frappe-ui'))['FeatherIcon']
    Badge: (typeof import('frappe-ui'))['Badge']
    UserAvatar: typeof import('./components/UserAvatar.vue')
  }
}

declare module 'vue' {
  interface ComponentCustomProperties {
    $platform: ReturnType<typeof getPlatform>
    $user: typeof useUser
    $isSessionUser: typeof isSessionUser
  }
}

declare global {
  interface Window {
    site_name: string
    read_only_mode?: boolean
    system_timezone?: string
    max_file_size?: number | string
    /** GP Settings.enable_tasks_and_pages, from the boot data in `gameplan/www/g.py`. */
    enable_tasks_and_pages?: boolean
    /** Set from the boot data in `gameplan/www/g.py`; absent when the site has no DSN. */
    gameplan_frontend_sentry_dsn?: string
    /** Boot data: whether people who are not signed in may read Anonymous-tier spaces. */
    public_access_enabled?: boolean
    /** Boot data: whether the site lets people create their own account. */
    signup_enabled?: boolean
    /** Boot data: whether badges are on. */
    badges_enabled?: boolean
    /** Boot data: whether the user may change site-wide Frappe settings. */
    is_system_manager?: boolean
    /** Present only while Cypress drives the app. */
    Cypress?: unknown
    /** The realtime socket, exposed only under Cypress so specs can fake server events. */
    gameplanSocket?: import('socket.io-client').Socket
    site_settings?: Partial<import('./data/siteSettings').SiteSettings>
  }
}

export {}
