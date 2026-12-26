import { Loader2 } from 'lucide-react'

export function Spinner({ label = 'Loading…', className = 'h-5 w-5' }: { label?: string; className?: string }) {
  return (
    <span role="status" aria-label={label} className="inline-flex items-center gap-2">
      <Loader2 className={`animate-spin text-indigo-500 ${className}`} />
      <span className="sr-only">{label}</span>
    </span>
  )
}
