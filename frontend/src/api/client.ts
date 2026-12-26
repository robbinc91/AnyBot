import { useAuthStore } from '../stores/authStore'
import type { ApiErrorBody, AuthTokenResponse } from '../types/api'

export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  readonly body?: unknown

  constructor(status: number, message: string, code?: string, body?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.body = body
  }
}

export function extractErrorMessage(body: unknown, fallback: string): { message: string; code?: string } {
  if (typeof body === 'string' && body.trim()) {
    return { message: body }
  }
  if (body && typeof body === 'object') {
    const err = body as ApiErrorBody
    if (typeof err.detail === 'string' && err.detail.trim()) {
      return { message: err.detail, code: err.code }
    }
    if (Array.isArray(err.detail) && err.detail.length > 0) {
      const msgs = err.detail
        .map((d) => d.msg ?? d.message ?? '')
        .filter(Boolean)
        .join('; ')
      if (msgs) return { message: msgs, code: err.code }
    }
    if (typeof err.message === 'string' && err.message.trim()) {
      return { message: err.message, code: err.code }
    }
    if (typeof err.error === 'string' && err.error.trim()) {
      return { message: err.error, code: err.code }
    }
    if (err.code) {
      return { message: fallback, code: err.code }
    }
  }
  return { message: fallback }
}

const AUTH_NO_REFRESH_PATHS = [
  '/api/v1/auth/login',
  '/api/v1/auth/setup',
  '/api/v1/auth/register',
  '/api/v1/auth/refresh',
  '/api/v1/auth/logout',
  '/api/v1/auth/setup-status',
]

function isNoRefreshPath(path: string): boolean {
  const clean = path.split('?')[0]
  return AUTH_NO_REFRESH_PATHS.some((p) => clean === p)
}

// Single-flight refresh promise so concurrent 401s trigger only ONE /auth/refresh request.
let refreshPromise: Promise<string | null> | null = null

export async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise

  refreshPromise = (async () => {
    try {
      const res = await fetch('/api/v1/auth/refresh', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      })
      if (!res.ok) {
        useAuthStore.getState().clearSession()
        return null
      }
      const data = (await res.json()) as AuthTokenResponse
      useAuthStore.getState().setSession(data)
      return data.access_token
    } catch {
      return null
    } finally {
      refreshPromise = null
    }
  })()

  return refreshPromise
}

export function resetRefreshStateForTests(): void {
  refreshPromise = null
}

async function parseErrorResponse(res: Response): Promise<ApiError> {
  let body: unknown
  const contentType = res.headers.get('content-type') ?? ''
  try {
    if (contentType.includes('application/json')) {
      body = await res.json()
    } else {
      body = await res.text()
    }
  } catch {
    body = null
  }
  const { message, code } = extractErrorMessage(body, `Request failed (${res.status})`)
  if (res.status === 403 && code === 'password_change_required') {
    useAuthStore.getState().markPasswordChangeRequired()
  }
  return new ApiError(res.status, message, code, body)
}

export interface ApiFetchOptions extends RequestInit {
  skipAuth?: boolean
  skipRefresh?: boolean
}

export async function apiFetchRaw(path: string, options: ApiFetchOptions = {}): Promise<Response> {
  const { skipAuth = false, skipRefresh = false, headers: rawHeaders, ...rest } = options

  const makeRequest = (token: string | null) => {
    const headers = new Headers(rawHeaders)
    if (!skipAuth && token && !headers.has('Authorization')) {
      headers.set('Authorization', `Bearer ${token}`)
    }
    if (
      rest.body &&
      !(rest.body instanceof FormData) &&
      !(rest.body instanceof Blob) &&
      !headers.has('Content-Type')
    ) {
      headers.set('Content-Type', 'application/json')
    }
    return fetch(path, {
      ...rest,
      headers,
      credentials: 'include',
    })
  }

  let res = await makeRequest(useAuthStore.getState().accessToken)

  if (
    res.status === 401 &&
    !skipAuth &&
    !skipRefresh &&
    !isNoRefreshPath(path)
  ) {
    const newToken = await refreshAccessToken()
    if (newToken) {
      res = await makeRequest(newToken)
    } else {
      throw await parseErrorResponse(res)
    }
  }

  if (!res.ok) {
    throw await parseErrorResponse(res)
  }

  return res
}

export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const res = await apiFetchRaw(path, options)
  if (res.status === 204) {
    return undefined as T
  }
  const text = await res.text()
  if (!text) return undefined as T
  return JSON.parse(text) as T
}

export async function apiFetchBlob(path: string, signal?: AbortSignal): Promise<Blob> {
  const res = await apiFetchRaw(path, { method: 'GET', signal })
  return res.blob()
}
