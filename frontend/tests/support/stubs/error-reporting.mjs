/** Reported errors, for a test to assert on. */
export const captured = []
export const captureError = (error, context) => void captured.push({ error, context })
