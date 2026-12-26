import type { LucideIcon } from 'lucide-react'
import {
  Atom,
  Book,
  Bot as BotIcon,
  Brain,
  Briefcase,
  Bug,
  Calculator,
  Camera,
  Cloud,
  Code,
  Coffee,
  Compass,
  Cpu,
  Database,
  FileText,
  Flame,
  FlaskConical,
  Gamepad2,
  Globe,
  GraduationCap,
  Heart,
  Image,
  Key,
  Languages,
  Leaf,
  Lightbulb,
  Lock,
  Mail,
  Map,
  MessageSquare,
  Mic,
  Moon,
  Music,
  Palette,
  Pencil,
  Rocket,
  Search,
  Settings,
  Shield,
  Smile,
  Sparkles,
  Star,
  Sun,
  Terminal,
  User,
  Users,
  Wand,
  WandSparkles,
  Wrench,
  Zap,
} from 'lucide-react'

/**
 * Icon slugs the backend (or a user) may store in `bot.avatar_icon`.
 * Keys are normalised: lowercase, `_`/spaces collapsed to `-`.
 */
const ICON_SLUGS: Record<string, LucideIcon> = {
  sparkles: Sparkles,
  sparkle: Sparkles,
  bot: BotIcon,
  robot: BotIcon,
  code: Code,
  brain: Brain,
  terminal: Terminal,
  search: Search,
  book: Book,
  globe: Globe,
  cpu: Cpu,
  wrench: Wrench,
  shield: Shield,
  'message-square': MessageSquare,
  message: MessageSquare,
  chat: MessageSquare,
  zap: Zap,
  flame: Flame,
  star: Star,
  heart: Heart,
  'file-text': FileText,
  file: FileText,
  database: Database,
  wand: Wand,
  'wand-sparkles': WandSparkles,
  compass: Compass,
  rocket: Rocket,
  lightbulb: Lightbulb,
  palette: Palette,
  music: Music,
  camera: Camera,
  calculator: Calculator,
  bug: Bug,
  settings: Settings,
  pencil: Pencil,
  smile: Smile,
  sun: Sun,
  moon: Moon,
  cloud: Cloud,
  leaf: Leaf,
  coffee: Coffee,
  'gamepad-2': Gamepad2,
  gamepad: Gamepad2,
  'graduation-cap': GraduationCap,
  briefcase: Briefcase,
  mail: Mail,
  map: Map,
  key: Key,
  lock: Lock,
  mic: Mic,
  image: Image,
  atom: Atom,
  'flask-conical': FlaskConical,
  flask: FlaskConical,
  languages: Languages,
  users: Users,
  user: User,
}

export function normaliseSlug(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[\s_]+/g, '-')
}

/** Returns the Lucide icon for a known slug, or undefined. */
export function resolveAvatarIcon(icon: string | null | undefined): LucideIcon | undefined {
  if (!icon) return undefined
  return ICON_SLUGS[normaliseSlug(icon)]
}

function splitGraphemes(value: string): string[] {
  if (typeof Intl !== 'undefined' && 'Segmenter' in Intl) {
    const segmenter = new Intl.Segmenter(undefined, { granularity: 'grapheme' })
    return Array.from(segmenter.segment(value), (s) => s.segment)
  }
  return Array.from(value)
}

const EMOJI_RE = /\p{Extended_Pictographic}|\p{Regional_Indicator}|\u20E3/u

/**
 * True when `icon` is a single emoji grapheme (including ZWJ sequences,
 * skin-tone modifiers and flags) and not a textual slug.
 */
export function isEmojiAvatar(icon: string | null | undefined): boolean {
  if (!icon) return false
  const trimmed = icon.trim()
  if (!trimmed) return false
  const graphemes = splitGraphemes(trimmed)
  if (graphemes.length !== 1) return false
  // Plain ASCII (letters, digits, punctuation) is never an emoji.
  if (/^[\x20-\x7e]+$/.test(trimmed)) return false
  return EMOJI_RE.test(graphemes[0])
}

/** 1–2 uppercase initials derived from a bot name. */
export function botInitials(name: string | null | undefined): string {
  const words = (name ?? '')
    .trim()
    .split(/\s+/)
    .filter((w) => /[\p{L}\p{N}]/u.test(w))
  if (words.length === 0) return ''
  const firstChar = (w: string) => splitGraphemes(w).find((g) => /[\p{L}\p{N}]/u.test(g)) ?? ''
  if (words.length === 1) {
    return splitGraphemes(words[0])
      .filter((g) => /[\p{L}\p{N}]/u.test(g))
      .slice(0, 2)
      .join('')
      .toUpperCase()
  }
  return (firstChar(words[0]) + firstChar(words[words.length - 1])).toUpperCase()
}

/**
 * Label for a bot inside a native `<select>` `<option>` (which can only hold
 * text). Prefixes an emoji avatar, but never a slug like "sparkles".
 */
export function botOptionLabel(bot: { name: string; avatar_icon?: string | null }): string {
  return isEmojiAvatar(bot.avatar_icon) ? `${bot.avatar_icon!.trim()} ${bot.name}` : bot.name
}
