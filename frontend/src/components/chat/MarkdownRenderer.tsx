import type { ReactNode } from 'react'
import { isValidElement, useCallback, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import rehypeHighlight from 'rehype-highlight'
import remarkGfm from 'remark-gfm'
import { Check, Copy } from 'lucide-react'

function extractText(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(extractText).join('')
  if (isValidElement<{ children?: ReactNode }>(node)) {
    return extractText(node.props.children)
  }
  return ''
}

function CodeBlock({
  className,
  children,
}: {
  className?: string
  children?: ReactNode
}) {
  const [copied, setCopied] = useState(false)
  const rawCode = extractText(children).replace(/\n$/, '')
  const langMatch = /language-([\w+-]+)/.exec(className ?? '')
  const language = langMatch ? langMatch[1] : 'text'

  const handleCopy = useCallback(async () => {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(rawCode)
      } else {
        const ta = document.createElement('textarea')
        ta.value = rawCode
        ta.style.position = 'fixed'
        ta.style.opacity = '0'
        document.body.appendChild(ta)
        ta.select()
        document.execCommand('copy')
        ta.remove()
      }
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    } catch {
      // ignore clipboard failures silently
    }
  }, [rawCode])

  return (
    <div className="my-3 overflow-hidden rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-900/90">
      <div className="flex items-center justify-between border-b border-slate-200 bg-slate-100/80 px-3 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-800/80">
        <span className="font-mono text-[11px] font-medium text-slate-600 dark:text-slate-300">
          {language}
        </span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          aria-label={copied ? 'Copied code' : 'Copy code'}
          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-slate-600 transition-colors hover:bg-slate-200 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-700 dark:hover:text-white"
        >
          {copied ? (
            <>
              <Check className="h-3.5 w-3.5 text-emerald-500" />
              <span>Copied</span>
            </>
          ) : (
            <>
              <Copy className="h-3.5 w-3.5" />
              <span>Copy</span>
            </>
          )}
        </button>
      </div>
      <pre className="overflow-x-auto p-3 text-[13px] leading-relaxed">
        <code className={className}>{children}</code>
      </pre>
    </div>
  )
}

export interface MarkdownRendererProps {
  content: string
  streaming?: boolean
}

export function MarkdownRenderer({ content, streaming = false }: MarkdownRendererProps) {
  return (
    <div className={`anybot-markdown break-words text-sm leading-relaxed ${streaming ? 'anybot-cursor' : ''}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[[rehypeHighlight, { detect: true, ignoreMissing: true }]]}
        // Raw HTML is never enabled (skipHtml is default true in react-markdown; explicit for clarity)
        skipHtml
        components={{
          a: ({ href, children, ...props }) => {
            const safeHref =
              href && /^(https?:|mailto:|\/)/i.test(href) ? href : undefined
            return (
              <a
                {...props}
                href={safeHref}
                target={safeHref && /^https?:/i.test(safeHref) ? '_blank' : undefined}
                rel={safeHref && /^https?:/i.test(safeHref) ? 'noopener noreferrer' : undefined}
              >
                {children}
              </a>
            )
          },
          pre: ({ children }) => {
            if (isValidElement<{ className?: string; children?: ReactNode }>(children)) {
              return (
                <CodeBlock className={children.props.className}>
                  {children.props.children}
                </CodeBlock>
              )
            }
            return <pre>{children}</pre>
          },
          code: ({ className, children, ...props }) => {
            const isBlock = typeof className === 'string' && /language-|hljs/.test(className)
            if (isBlock) {
              return (
                <code className={className} {...props}>
                  {children}
                </code>
              )
            }
            return (
              <code
                className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[12.5px] text-slate-900 dark:bg-slate-800 dark:text-slate-100"
                {...props}
              >
                {children}
              </code>
            )
          },
          table: ({ children, ...props }) => (
            <div className="my-2 overflow-x-auto">
              <table {...props}>{children}</table>
            </div>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
}
