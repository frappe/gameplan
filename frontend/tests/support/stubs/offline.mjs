/** The service-worker side of offline support: a fixed cache generation, and no worker. */
export const DOWNLOADS_LOCK = 'gameplan-offline-downloads'
export const getWorkerCacheGeneration = async () => 'generation-1'
export const onBeforeClear = () => {}
