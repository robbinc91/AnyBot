import type { ChangeEvent, DragEvent, KeyboardEvent } from 'react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Paperclip, Send, Square } from 'lucide-react'
import type { FileRecord } from '../../types/api'
import { uploadFileWithProgress } from '../../api/upload'
import {
  DEFAULT_MAX_UPLOAD_BYTES,
  FILE_INPUT_ACCEPT,
  isImageFile,
  validateUploadFile,
} from '../../lib/format'
import {
  applyMentionInsertion,
  findActiveMention,
  formatBotMention,
  getBotAccent,
  type MentionMatch,
} from '../../lib/rooms'
import { BotAvatar } from '../common/BotAvatar'
import { PendingUploadChip, type PendingUploadItem } from './FileAttachment'
import { useUiStore } from '../../stores/uiStore'

export interface MentionBotOption {
  id: string
  name: string
  avatar_icon?: string | null
  description?: string | null
}

export interface ComposerProps {
  conversationId?: string
  botId?: string
  /** Bot display name used in the composer placeholder. */
  botName?: string
  /** Optional explicit placeholder override (e.g., for group rooms). */
  placeholder?: string
  /** Optional list of bots for @mention autocomplete (used in group rooms). */
  mentionBots?: MentionBotOption[]
  disabled?: boolean
  disabledReason?: string
  isStreaming: boolean
  isStopping?: boolean
  maxUploadBytes?: number
  modelSupportsVision?: boolean | null
  activeModelId?: string | null
  onSend: (content: string, files: FileRecord[]) => void
  onStop: () => void
}

export function Composer({
  conversationId,
  botId,
  botName,
  placeholder,
  mentionBots,
  disabled = false,
  disabledReason,
  isStreaming,
  isStopping = false,
  maxUploadBytes = DEFAULT_MAX_UPLOAD_BYTES,
  modelSupportsVision,
  activeModelId,
  onSend,
  onStop,
}: ComposerProps) {
  const pushToast = useUiStore((s) => s.pushToast)
  const [text, setText] = useState('')
  const [uploads, setUploads] = useState<PendingUploadItem[]>([])
  const [isDragging, setIsDragging] = useState(false)
  const [mentionMatch, setMentionMatch] = useState<MentionMatch | null>(null)
  const [mentionIndex, setMentionIndex] = useState(0)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const previewUrlsRef = useRef<string[]>([])

  useEffect(() => {
    const urls = previewUrlsRef.current
    return () => {
      for (const u of urls) URL.revokeObjectURL(u)
    }
  }, [])

  // Auto-grow textarea height up to 200px
  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }, [text])

  const filteredMentions = useMemo(() => {
    if (!mentionMatch || !mentionBots || mentionBots.length === 0) return []
    const q = mentionMatch.query.trim().toLowerCase()
    if (!q) return mentionBots
    return mentionBots.filter((b) => b.name.toLowerCase().includes(q))
  }, [mentionBots, mentionMatch])

  const mentionOpen = Boolean(mentionMatch) && filteredMentions.length > 0 && !disabled

  const hasImageAttached = uploads.some(
    (u) => u.status !== 'error' && isImageFile(u.file),
  )
  const showNonVisionWarning = hasImageAttached && modelSupportsVision === false

  const isUploading = uploads.some((u) => u.status === 'uploading')
  const readyFiles = uploads.filter((u) => u.status === 'ready' && u.record).map((u) => u.record!)
  const canSend =
    !disabled && !isStreaming && !isUploading && (text.trim().length > 0 || readyFiles.length > 0)

  const handleFiles = useCallback(
    (fileList: FileList | File[]) => {
      const incoming = Array.from(fileList)
      for (const file of incoming) {
        const validation = validateUploadFile(file, maxUploadBytes)
        if (!validation.valid) {
          pushToast(validation.error ?? 'Invalid file.', 'error')
          continue
        }
        const localId = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
        const previewUrl =
          isImageFile(file) && typeof URL.createObjectURL === 'function'
            ? URL.createObjectURL(file)
            : undefined
        if (previewUrl) previewUrlsRef.current.push(previewUrl)

        const newItem: PendingUploadItem = {
          localId,
          file,
          progress: 0,
          status: 'uploading',
          previewUrl,
        }
        setUploads((prev) => [...prev, newItem])

        void uploadFileWithProgress(file, {
          conversation_id: conversationId,
          bot_id: botId,
          onProgress: (percent) => {
            setUploads((prev) =>
              prev.map((u) => (u.localId === localId ? { ...u, progress: percent } : u)),
            )
          },
        })
          .then((record) => {
            setUploads((prev) =>
              prev.map((u) =>
                u.localId === localId ? { ...u, status: 'ready', progress: 100, record } : u,
              ),
            )
          })
          .catch((err: unknown) => {
            const msg = err instanceof Error ? err.message : 'Upload failed.'
            pushToast(msg, 'error')
            setUploads((prev) =>
              prev.map((u) => (u.localId === localId ? { ...u, status: 'error', error: msg } : u)),
            )
          })
      }
    },
    [botId, conversationId, maxUploadBytes, pushToast],
  )

  const updateMentionState = (value: string, cursorPos: number | null) => {
    if (!mentionBots || mentionBots.length === 0 || cursorPos === null) {
      setMentionMatch(null)
      return
    }
    const found = findActiveMention(value, cursorPos)
    setMentionMatch(found)
    setMentionIndex(0)
  }

  const selectMention = (bot: MentionBotOption) => {
    if (!mentionMatch) return
    const { nextText, nextCursor } = applyMentionInsertion(text, mentionMatch, bot.name)
    setText(nextText)
    setMentionMatch(null)
    setMentionIndex(0)
    requestAnimationFrame(() => {
      const el = textareaRef.current
      if (el) {
        el.focus()
        el.setSelectionRange(nextCursor, nextCursor)
      }
    })
  }

  const removeUpload = (localId: string) => {
    setUploads((prev) => {
      const target = prev.find((u) => u.localId === localId)
      if (target?.previewUrl) URL.revokeObjectURL(target.previewUrl)
      return prev.filter((u) => u.localId !== localId)
    })
  }

  const submit = () => {
    if (!canSend) return
    onSend(text.trim(), readyFiles)
    setText('')
    setMentionMatch(null)
    setMentionIndex(0)
    setUploads((prev) => {
      for (const u of prev) {
        if (u.previewUrl) URL.revokeObjectURL(u.previewUrl)
      }
      return []
    })
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (mentionOpen) {
      const count = filteredMentions.length
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setMentionIndex((idx) => (idx + 1) % count)
        return
      }
      if (e.key === 'ArrowUp') {
        e.preventDefault()
        setMentionIndex((idx) => (idx - 1 + count) % count)
        return
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault()
        const target = filteredMentions[Math.min(mentionIndex, count - 1)]
        if (target) selectMention(target)
        return
      }
      if (e.key === 'Escape') {
        e.preventDefault()
        setMentionMatch(null)
        return
      }
    }

    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      submit()
    }
  }

  const handleFileInputChange = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      handleFiles(e.target.files)
      e.target.value = ''
    }
  }

  const handleDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    setIsDragging(false)
    if (disabled) return
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFiles(e.dataTransfer.files)
    }
  }

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault()
        if (!disabled) setIsDragging(true)
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setIsDragging(false)
      }}
      onDrop={handleDrop}
      className={`border-t border-slate-200 bg-white px-3 py-3 dark:border-slate-800 dark:bg-slate-950 md:px-6 ${
        isDragging ? 'ring-2 ring-inset ring-indigo-500 bg-indigo-50/40 dark:bg-indigo-950/30' : ''
      }`}
    >
      <div className="relative mx-auto max-w-3xl">
        {disabled && disabledReason && (
          <div className="mb-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
            {disabledReason}
          </div>
        )}

        {showNonVisionWarning && (
          <div
            role="alert"
            data-testid="non-vision-warning"
            className="mb-2 flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-200"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>
              The selected model{activeModelId ? ` (${activeModelId})` : ''} does not appear to
              support vision. Attached image bytes will be omitted and the server will return a
              non-fatal notice. Switch to a vision-capable model to analyze images.
            </span>
          </div>
        )}

        {uploads.length > 0 && (
          <div className="mb-2 flex flex-wrap gap-2">
            {uploads.map((item) => (
              <PendingUploadChip key={item.localId} item={item} onRemove={removeUpload} />
            ))}
          </div>
        )}

        {mentionOpen && (
          <div
            role="listbox"
            aria-label="Mention a bot"
            data-testid="mention-autocomplete"
            className="absolute right-0 bottom-full left-0 z-20 mb-2 max-h-56 overflow-y-auto rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl dark:border-slate-700 dark:bg-slate-900"
          >
            {filteredMentions.map((bot, idx) => {
              const active = idx === Math.min(mentionIndex, filteredMentions.length - 1)
              const accent = getBotAccent(bot.id, mentionBots?.findIndex((m) => m.id === bot.id))
              return (
                <button
                  key={bot.id}
                  type="button"
                  role="option"
                  aria-selected={active}
                  onMouseDown={(e) => {
                    e.preventDefault()
                    selectMention(bot)
                  }}
                  onMouseEnter={() => setMentionIndex(idx)}
                  className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition-colors ${
                    active
                      ? 'bg-indigo-50 text-indigo-900 dark:bg-indigo-950/80 dark:text-indigo-100'
                      : 'text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-800'
                  }`}
                >
                  <BotAvatar
                    icon={bot.avatar_icon}
                    name={bot.name}
                    className={`h-6 w-6 rounded-lg text-xs ${accent.avatar}`}
                    iconClassName="h-3.5 w-3.5"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-semibold">{bot.name}</span>
                      <span className="font-mono text-[10px] text-slate-400">
                        {formatBotMention(bot.name)}
                      </span>
                    </div>
                    {bot.description && (
                      <div className="truncate text-[10px] text-slate-500 dark:text-slate-400">
                        {bot.description}
                      </div>
                    )}
                  </div>
                </button>
              )
            })}
          </div>
        )}

        <div className="flex items-end gap-2 rounded-2xl border border-slate-300 bg-white p-2 shadow-sm transition-colors focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-900 dark:focus-within:border-indigo-400">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept={FILE_INPUT_ACCEPT}
            onChange={handleFileInputChange}
            className="hidden"
            aria-label="Attach files"
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={disabled || isStreaming}
            aria-label="Attach file"
            title="Attach file (PNG, JPG, WEBP, PDF, TXT, MD, CSV, JSON, code up to 25 MB)"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-800 disabled:opacity-40 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
          >
            <Paperclip className="h-4 w-4" />
          </button>

          <textarea
            ref={textareaRef}
            value={text}
            onChange={(e) => {
              const nextVal = e.target.value
              setText(nextVal)
              updateMentionState(nextVal, e.target.selectionStart)
            }}
            onClick={(e) => updateMentionState(text, e.currentTarget.selectionStart)}
            onKeyUp={(e) => {
              if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) {
                updateMentionState(text, e.currentTarget.selectionStart)
              }
            }}
            onBlur={() => {
              setMentionMatch(null)
            }}
            onKeyDown={handleKeyDown}
            disabled={disabled}
            rows={1}
            placeholder={
              isDragging
                ? 'Drop files here to attach…'
                : disabled
                  ? 'This conversation is read-only'
                  : placeholder || `Message ${botName?.trim() || 'AnyBot'}…`
            }
            aria-label="Message input"
            aria-autocomplete={mentionBots && mentionBots.length > 0 ? 'list' : undefined}
            aria-expanded={mentionOpen ? true : undefined}
            className="max-h-[200px] min-h-[40px] flex-1 resize-none overflow-y-auto bg-transparent px-1 py-2 text-sm leading-6 text-slate-900 placeholder:text-slate-400 focus:outline-none disabled:opacity-50 dark:text-slate-100 dark:placeholder:text-slate-500"
          />

          {isStreaming ? (
            <button
              type="button"
              onClick={onStop}
              disabled={isStopping}
              aria-label="Stop generating"
              className="flex h-9 shrink-0 items-center gap-1.5 rounded-xl bg-rose-600 px-3 text-xs font-medium text-white transition-colors hover:bg-rose-700 disabled:opacity-60"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              <span>Stop</span>
            </button>
          ) : (
            <button
              type="button"
              onClick={submit}
              disabled={!canSend}
              aria-label="Send message"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white transition-colors hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300 dark:bg-indigo-500 dark:hover:bg-indigo-600 dark:disabled:bg-slate-700"
            >
              <Send className="h-4 w-4" />
            </button>
          )}
        </div>
        <p className="mt-1.5 text-center text-[10px] text-slate-400 dark:text-slate-500">
          <span className="hidden sm:inline">
            {mentionBots && mentionBots.length > 0 ? 'Type @ to mention a bot · ' : ''}
            Shift+Enter for new line ·{' '}
          </span>
          Files up to {Math.round(maxUploadBytes / (1024 * 1024))} MB · Drag &amp; drop supported
        </p>
      </div>
    </div>
  )
}
