import { ApiError, extractErrorMessage, refreshAccessToken } from './client'
import { useAuthStore } from '../stores/authStore'
import type { FileRecord } from '../types/api'

/**
 * Upload a file with progress reporting via XMLHttpRequest.
 * Supports Bearer auth, httpOnly cookies (withCredentials), and single retry on 401.
 */
export async function uploadFileWithProgress(
  file: File,
  opts: {
    conversation_id?: string
    bot_id?: string
    onProgress?: (percent: number) => void
    signal?: AbortSignal
  } = {},
): Promise<FileRecord> {
  const attempt = (token: string | null): Promise<{ status: number; body: unknown; ok: boolean }> =>
    new Promise((resolve, reject) => {
      const form = new FormData()
      form.append('file', file)
      if (opts.conversation_id) form.append('conversation_id', opts.conversation_id)
      if (opts.bot_id) form.append('bot_id', opts.bot_id)

      const xhr = new XMLHttpRequest()
      xhr.open('POST', '/api/v1/files', true)
      xhr.withCredentials = true
      if (token) {
        xhr.setRequestHeader('Authorization', `Bearer ${token}`)
      }

      const abortHandler = () => xhr.abort()
      opts.signal?.addEventListener('abort', abortHandler, { once: true })

      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && opts.onProgress) {
          opts.onProgress(Math.round((ev.loaded / ev.total) * 100))
        }
      }

      xhr.onload = () => {
        opts.signal?.removeEventListener('abort', abortHandler)
        let body: unknown = xhr.responseText
        const ct = xhr.getResponseHeader('content-type') ?? ''
        if (ct.includes('application/json') && xhr.responseText) {
          try {
            body = JSON.parse(xhr.responseText)
          } catch {
            // keep text
          }
        }
        resolve({ status: xhr.status, body, ok: xhr.status >= 200 && xhr.status < 300 })
      }

      xhr.onerror = () => {
        opts.signal?.removeEventListener('abort', abortHandler)
        reject(new Error('Network error during file upload.'))
      }

      xhr.onabort = () => {
        opts.signal?.removeEventListener('abort', abortHandler)
        reject(new DOMException('Upload aborted', 'AbortError'))
      }

      xhr.send(form)
    })

  let result = await attempt(useAuthStore.getState().accessToken)
  if (result.status === 401) {
    const newToken = await refreshAccessToken()
    if (newToken) {
      result = await attempt(newToken)
    }
  }

  if (!result.ok) {
    const { message, code } = extractErrorMessage(result.body, `Upload failed (${result.status})`)
    if (result.status === 403 && code === 'password_change_required') {
      useAuthStore.getState().markPasswordChangeRequired()
    }
    throw new ApiError(result.status, message, code, result.body)
  }

  return result.body as FileRecord
}
