import { createElement } from 'react'
import { Bot as BotIcon } from 'lucide-react'
import {
  botInitials,
  isEmojiAvatar,
  resolveAvatarIcon,
} from '../../lib/botAvatar'

export interface BotAvatarProps {
  icon?: string | null
  name?: string | null
  /** Classes for the outer badge (size, rounding, colours). */
  className?: string
  /** Classes for the rendered Lucide icon / fallback icon. */
  iconClassName?: string
}

/**
 * Shared bot avatar badge.
 * - known icon slug (e.g. "sparkles") -> Lucide icon
 * - single emoji -> the emoji
 * - empty / unknown value -> 1–2 initials from the bot name (or a Bot icon)
 * Always `overflow-hidden shrink-0`, so nothing spills out of the badge.
 */
export function BotAvatar({ icon, name, className = '', iconClassName = 'h-1/2 w-1/2' }: BotAvatarProps) {
  const Icon = resolveAvatarIcon(icon)
  const emoji = !Icon && isEmojiAvatar(icon) ? icon!.trim() : null
  const initials = !Icon && !emoji ? botInitials(name) || botInitials(icon) : ''

  const kind = Icon ? 'icon' : emoji ? 'emoji' : initials ? 'initials' : 'fallback'

  return (
    <span
      aria-hidden="true"
      data-testid="bot-avatar"
      data-avatar-kind={kind}
      className={`inline-flex shrink-0 items-center justify-center overflow-hidden leading-none select-none ${className}`}
    >
      {Icon
        ? createElement(Icon, { className: iconClassName })
        : emoji ? (
        <span className="max-w-full truncate">{emoji}</span>
      ) : initials ? (
        <span className="max-w-full truncate text-[0.8em] font-semibold tracking-tight">{initials}</span>
      ) : (
        <BotIcon className={iconClassName} />
      )}
    </span>
  )
}
