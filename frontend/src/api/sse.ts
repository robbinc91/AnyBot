import { apiFetchRaw, type ApiFetchOptions } from './client'
import type { SseEvent } from '../types/api'

export interface ParsedSseMessage {
  event: string
  data: string
  id?: string
}

/**
 * Incremental SSE stream parser supporting CRLF/LF delimiters, heartbeat comments (: ping),
 * multi-line data fields, event types, and id fields.
 */
export async function* parseSseStream(
  body: ReadableStream<Uint8Array>,
  signal?: AbortSignal,
): AsyncGenerator<ParsedSseMessage> {
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  const abortHandler = () => {
    void reader.cancel().catch(() => undefined)
  }
  signal?.addEventListener('abort', abortHandler, { once: true })

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      // Normalize CRLF -> LF
      buffer = buffer.replace(/\r\n/g, '\n').replace(/\r/g, '\n')

      let sepIndex = buffer.indexOf('\n\n')
      while (sepIndex !== -1) {
        const rawBlock = buffer.slice(0, sepIndex)
        buffer = buffer.slice(sepIndex + 2)
        const parsed = parseSseBlock(rawBlock)
        if (parsed) yield parsed
        sepIndex = buffer.indexOf('\n\n')
      }
    }
    buffer += decoder.decode()
    if (buffer.trim()) {
      const parsed = parseSseBlock(buffer.replace(/\r\n/g, '\n'))
      if (parsed) yield parsed
    }
  } finally {
    signal?.removeEventListener('abort', abortHandler)
    try {
      reader.releaseLock()
    } catch {
      // ignore
    }
  }
}

function parseSseBlock(block: string): ParsedSseMessage | null {
  const lines = block.split('\n')
  let event = 'message'
  let id: string | undefined
  const dataLines: string[] = []

  for (const line of lines) {
    if (!line || line.startsWith(':')) continue // heartbeat / comment
    const colonIdx = line.indexOf(':')
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx)
    let value = colonIdx === -1 ? '' : line.slice(colonIdx + 1)
    if (value.startsWith(' ')) value = value.slice(1)

    if (field === 'event') {
      event = value
    } else if (field === 'data') {
      dataLines.push(value)
    } else if (field === 'id') {
      id = value
    }
  }

  if (dataLines.length === 0) return null
  return {
    event,
    data: dataLines.join('\n'),
    ...(id !== undefined ? { id } : {}),
  }
}

export async function consumeSse(
  path: string,
  options: ApiFetchOptions,
  onEvent: (event: SseEvent) => void,
): Promise<void> {
  const headers = new Headers(options.headers)
  headers.set('Accept', 'text/event-stream')
  const res = await apiFetchRaw(path, { ...options, headers })

  if (!res.body) {
    throw new Error('SSE response did not include a readable stream body.')
  }

  for await (const raw of parseSseStream(res.body, options.signal ?? undefined)) {
    let parsedData: unknown
    try {
      parsedData = JSON.parse(raw.data)
    } catch {
      continue
    }
    onEvent({
      event: raw.event,
      id: raw.id,
      data: parsedData,
    } as SseEvent)
  }
}
