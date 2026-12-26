import { useEffect, useState } from 'react'

type Health = {
  status: string
  db: string
  redis: string
  version: string
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/v1/health', { signal: controller.signal })
      .then(async (res) => {
        const body = (await res.json()) as Health
        setHealth(body)
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError('Backend unreachable')
      })
    return () => controller.abort()
  }, [])

  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 bg-slate-50 p-6 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <h1 className="text-3xl font-semibold tracking-tight">AnyBot</h1>
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Self-hosted AI assistant — PWA scaffold
      </p>
      <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-1 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <dt className="font-medium">API</dt>
        <dd>{error ?? (health ? health.status : 'checking…')}</dd>
        {health && (
          <>
            <dt className="font-medium">Database</dt>
            <dd>{health.db}</dd>
            <dt className="font-medium">Redis</dt>
            <dd>{health.redis}</dd>
            <dt className="font-medium">Version</dt>
            <dd>{health.version}</dd>
          </>
        )}
      </dl>
    </main>
  )
}
