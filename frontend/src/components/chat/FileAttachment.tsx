import { useEffect, useState } from 'react'
import { Download, FileCode, FileText, Image as ImageIcon, Loader2, Sparkles, X } from 'lucide-react'
import type { FileRecord } from '../../types/api'
import { downloadAuthenticatedFile, filesApi } from '../../api/endpoints'
import { formatBytes, isImageFile } from '../../lib/format'
import { useUiStore } from '../../stores/uiStore'
import { Badge } from '../ui/Badge'

function AuthenticatedImagePreview({ file }: { file: FileRecord }) {
  const [src, setSrc] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    const controller = new AbortController()
    let objectUrl: string | null = null

    filesApi
      .fetchContentBlob(file.id, controller.signal)
      .then((blob) => {
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setSrc(objectUrl)
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true)
      })

    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [file.id])

  if (failed) {
    return (
      <div className="flex h-24 w-36 items-center justify-center rounded-lg border border-slate-200 bg-slate-100 text-xs text-slate-500 dark:border-slate-700 dark:bg-slate-800">
        Preview unavailable
      </div>
    )
  }

  if (!src) {
    return (
      <div className="flex h-24 w-36 items-center justify-center rounded-lg border border-slate-200 bg-slate-100 dark:border-slate-700 dark:bg-slate-800">
        <Loader2 className="h-4 w-4 animate-spin text-slate-400" />
      </div>
    )
  }

  return (
    <img
      src={src}
      alt={file.original_name}
      className="max-h-56 max-w-xs rounded-lg border border-slate-200 object-contain dark:border-slate-700"
    />
  )
}

export function FileAttachmentCard({ file }: { file: FileRecord }) {
  const pushToast = useUiStore((s) => s.pushToast)
  const [downloading, setDownloading] = useState(false)
  const isImage = file.kind === 'image' || isImageFile(file)
  const isGenerated = file.source === 'tool' || file.kind === 'generated'

  const handleDownload = async () => {
    setDownloading(true)
    try {
      await downloadAuthenticatedFile(file)
    } catch (err) {
      pushToast(err instanceof Error ? err.message : 'Failed to download file.', 'error')
    } finally {
      setDownloading(false)
    }
  }

  return (
    <div className="flex flex-col gap-1.5 rounded-xl border border-slate-200 bg-white/90 p-2 dark:border-slate-700 dark:bg-slate-900/80">
      {isImage && <AuthenticatedImagePreview file={file} />}
      <div className="flex items-center gap-2">
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
          {isImage ? (
            <ImageIcon className="h-4 w-4" />
          ) : /json|javascript|typescript|python|code/.test(file.mime_type) ? (
            <FileCode className="h-4 w-4" />
          ) : (
            <FileText className="h-4 w-4" />
          )}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-xs font-medium text-slate-800 dark:text-slate-100">
              {file.original_name}
            </span>
            {isGenerated && (
              <Badge tone="indigo">
                <Sparkles className="h-2.5 w-2.5" />
                Generated
              </Badge>
            )}
          </div>
          <div className="text-[11px] text-slate-500 dark:text-slate-400">
            {formatBytes(file.size_bytes)} · {file.mime_type}
          </div>
        </div>
        <button
          type="button"
          onClick={() => void handleDownload()}
          disabled={downloading}
          aria-label={`Download ${file.original_name}`}
          className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-600 hover:bg-slate-100 hover:text-indigo-600 disabled:opacity-50 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-indigo-400"
        >
          {downloading ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <Download className="h-4 w-4" />
          )}
        </button>
      </div>
    </div>
  )
}

export interface PendingUploadItem {
  localId: string
  file: File
  progress: number
  status: 'uploading' | 'ready' | 'error'
  error?: string
  record?: FileRecord
  previewUrl?: string
}

export function PendingUploadChip({
  item,
  onRemove,
}: {
  item: PendingUploadItem
  onRemove: (localId: string) => void
}) {
  return (
    <div className="relative flex max-w-[240px] items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800/80">
      {item.previewUrl ? (
        <img
          src={item.previewUrl}
          alt={item.file.name}
          className="h-7 w-7 shrink-0 rounded object-cover"
        />
      ) : (
        <FileText className="h-4 w-4 shrink-0 text-slate-500" />
      )}
      <div className="min-w-0 flex-1">
        <div className="truncate font-medium text-slate-800 dark:text-slate-100">
          {item.file.name}
        </div>
        {item.status === 'uploading' && (
          <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
            <div
              className="h-full bg-indigo-500 transition-all"
              style={{ width: `${item.progress}%` }}
            />
          </div>
        )}
        {item.status === 'ready' && (
          <div className="text-[10px] text-slate-500 dark:text-slate-400">
            {formatBytes(item.file.size)}
          </div>
        )}
        {item.status === 'error' && (
          <div className="truncate text-[10px] text-rose-600 dark:text-rose-400">
            {item.error ?? 'Upload failed'}
          </div>
        )}
      </div>
      <button
        type="button"
        onClick={() => onRemove(item.localId)}
        aria-label={`Remove ${item.file.name}`}
        className="rounded p-0.5 text-slate-500 hover:bg-slate-200 hover:text-slate-900 dark:hover:bg-slate-700 dark:hover:text-white"
      >
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  )
}
