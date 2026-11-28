const configured = import.meta.env.VITE_API_BASE_URL?.trim().replace(/\/+$/, '') ?? ''
const backend = (() => {
  if (!configured) return null
  try {
    const url = new URL(configured, location.origin)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password ||
        url.search || url.hash || url.pathname !== '/' ||
        (url.origin !== location.origin && url.protocol !== 'https:' && !import.meta.env.DEV)) return null
    return url.origin
  } catch {
    return null
  }
})()

const external = backend !== null && backend !== location.origin
export const readOnly = import.meta.env.MODE === 'public' || external || !!(configured && !backend)
export const hasBackend = configured ? !!backend : !readOnly
export const localSession = !readOnly && hasBackend
export const apiUrl = (path: string) => {
  if (!path.startsWith('/api/') || path.startsWith('//')) throw new Error('Ungültiger API-Pfad')
  return (backend ?? '') + path
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

export async function api<T>(path: string, options: { signal?: AbortSignal; body?: unknown; post?: boolean } = {}) {
  if (!hasBackend || (options.post && !localSession)) throw new Error('Die Simulation ist schreibgeschützt.')
  const response = await fetch(apiUrl(path), {
    method: options.post ? 'POST' : 'GET',
    credentials: readOnly ? 'omit' : 'same-origin',
    cache: 'no-store',
    signal: options.signal ?? AbortSignal.timeout(5000),
    headers: { Accept: 'application/json', ...(options.body === undefined ? {} : { 'Content-Type': 'application/json' }) },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}))
    throw new ApiError(response.status, problem.detail ?? problem.title ?? `HTTP ${response.status}`)
  }
  return await response.json() as T
}
