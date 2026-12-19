/** The real offline checks, without the `window.fetch` wrapper the real module installs. */
export {
  OFFLINE_ACTION_MESSAGE,
  OfflineError,
  refuseOffline,
  isNetworkError,
} from '../../../src/data/online.ts'
