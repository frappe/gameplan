/** The signed-in user. A test signs someone else in by assigning `session.user`. */
import { ref } from './vue.mjs'

export const session = { user: 'member@example.com', isLoggedIn: true }
export const sessionUser = ref(session.user)
export const isSessionUser = (user) => user === session.user
