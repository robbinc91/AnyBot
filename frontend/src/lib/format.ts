export const DEFAULT_MAX_UPLOAD_BYTES = 25 * 1024 * 1024 // 26,214,400 bytes (25 MiB)

export const ALLOWED_IMAGE_TYPES = new Set([
  'image/png',
  'image/jpeg',
  'image/webp',
])

export const ALLOWED_DOCUMENT_TYPES = new Set([
  'application/pdf',
  'text/plain',
  'text/markdown',
  'text/csv',
  'application/json',
  'text/javascript',
  'application/javascript',
  'text/typescript',
  'text/x-python',
  'text/x-c',
  'text/x-java-source',
  'text/x-go',
  'text/x-rust',
  'text/x-yaml',
  'application/x-yaml',
  'application/xml',
  'text/xml',
  'text/css',
  'text/x-sh',
  'application/sql',
  'text/x-sql',
])

export const ALLOWED_EXTENSIONS = new Set([
  '.png', '.jpg', '.jpeg', '.webp',
  '.pdf', '.txt', '.md', '.markdown', '.csv', '.json',
  '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx',
  '.py', '.rb', '.go', '.rs', '.java', '.kt', '.c', '.h', '.cpp', '.hpp', '.cs',
  '.php', '.sh', '.bash', '.zsh', '.ps1',
  '.yaml', '.yml', '.toml', '.ini', '.cfg', '.xml', '.css', '.scss', '.sql', '.graphql',
  '.dockerfile', '.log',
])

export const DISALLOWED_EXTENSIONS = new Set([
  '.exe', '.dll', '.msi', '.bat', '.cmd', '.com', '.scr', '.zip', '.tar', '.gz', '.7z', '.rar',
  '.html', '.htm', '.svg',
])

export const FILE_INPUT_ACCEPT = [
  'image/png', 'image/jpeg', 'image/webp', '.png', '.jpg', '.jpeg', '.webp',
  '.pdf', '.txt', '.md', '.csv', '.json',
  '.js', '.ts', '.tsx', '.jsx', '.py', '.go', '.rs', '.java', '.c', '.cpp', '.cs',
  '.sh', '.yaml', '.yml', '.toml', '.xml', '.css', '.sql', '.log',
].join(',')

export function getExtension(filename: string): string {
  const lower = filename.toLowerCase()
  const idx = lower.lastIndexOf('.')
  return idx >= 0 ? lower.slice(idx) : ''
}

export function isImageFile(file: { type?: string; mime_type?: string; name?: string; original_name?: string }): boolean {
  const mime = (file.type ?? file.mime_type ?? '').toLowerCase()
  if (ALLOWED_IMAGE_TYPES.has(mime)) return true
  const ext = getExtension(file.name ?? file.original_name ?? '')
  return ext === '.png' || ext === '.jpg' || ext === '.jpeg' || ext === '.webp'
}

export interface FileValidationResult {
  valid: boolean
  error?: string
}

export function validateUploadFile(
  file: Pick<File, 'name' | 'size' | 'type'>,
  maxBytes: number = DEFAULT_MAX_UPLOAD_BYTES,
): FileValidationResult {
  if (file.size > maxBytes) {
    return {
      valid: false,
      error: `"${file.name}" exceeds the ${formatBytes(maxBytes)} upload limit (${formatBytes(file.size)}).`,
    }
  }
  const ext = getExtension(file.name)
  if (ext && DISALLOWED_EXTENSIONS.has(ext)) {
    return {
      valid: false,
      error: `File type "${ext}" is not allowed for "${file.name}".`,
    }
  }
  const mime = (file.type || '').toLowerCase()
  const mimeAllowed =
    ALLOWED_IMAGE_TYPES.has(mime) ||
    ALLOWED_DOCUMENT_TYPES.has(mime)
  const extAllowed = ext ? ALLOWED_EXTENSIONS.has(ext) : false

  // Browsers often send empty or octet-stream MIME for code/md files — allow by extension in that case.
  if (mimeAllowed || ((mime === '' || mime === 'application/octet-stream') && extAllowed) || extAllowed) {
    if (mime && (mime === 'text/html' || mime === 'image/svg+xml' || mime === 'application/zip' || mime === 'application/x-msdownload')) {
      return {
        valid: false,
        error: `File MIME type "${mime}" is not allowed for "${file.name}".`,
      }
    }
    return { valid: true }
  }

  return {
    valid: false,
    error: `Unsupported file type for "${file.name}". Supported: PNG, JPG, WEBP, PDF, TXT, MD, CSV, JSON, and code files.`,
  }
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '0 B'
  if (bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const exp = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const value = bytes / Math.pow(1024, exp)
  return `${value >= 10 || exp === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[exp]}`
}

export function formatDuration(ms: number | null | undefined, startedAt?: string | null, finishedAt?: string | null): string | null {
  let duration = ms
  if (duration == null && startedAt && finishedAt) {
    const diff = new Date(finishedAt).getTime() - new Date(startedAt).getTime()
    if (Number.isFinite(diff) && diff >= 0) duration = diff
  }
  if (duration == null || !Number.isFinite(duration)) return null
  if (duration < 1000) return `${Math.round(duration)} ms`
  return `${(duration / 1000).toFixed(duration < 10000 ? 2 : 1)} s`
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const diffSec = Math.round((Date.now() - date.getTime()) / 1000)
  if (diffSec < 60) return 'just now'
  const diffMin = Math.round(diffSec / 60)
  if (diffMin < 60) return `${diffMin}m ago`
  const diffHr = Math.round(diffMin / 60)
  if (diffHr < 24) return `${diffHr}h ago`
  const diffDay = Math.round(diffHr / 24)
  if (diffDay < 7) return `${diffDay}d ago`
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export function safeJsonStringify(value: unknown): string {
  if (typeof value === 'string') {
    try {
      return JSON.stringify(JSON.parse(value), null, 2)
    } catch {
      return value
    }
  }
  if (value == null) return ''
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}
