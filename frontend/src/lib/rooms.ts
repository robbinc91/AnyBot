import type {
  Bot,
  DelegationMode,
  DelegationRecord,
  DelegationStatus,
  Message,
  Room,
  RoomParticipant,
  ToolCallItem,
} from '../types/api'

export interface BotAccent {
  avatar: string
  badge: string
  border: string
  dot: string
  name: string
}

const BOT_ACCENTS: BotAccent[] = [
  {
    avatar: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300',
    badge: 'bg-indigo-50 text-indigo-700 ring-indigo-200 dark:bg-indigo-950/70 dark:text-indigo-300 dark:ring-indigo-800',
    border: 'border-l-indigo-500',
    dot: 'bg-indigo-500',
    name: 'text-indigo-700 dark:text-indigo-300',
  },
  {
    avatar: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
    badge: 'bg-emerald-50 text-emerald-700 ring-emerald-200 dark:bg-emerald-950/70 dark:text-emerald-300 dark:ring-emerald-800',
    border: 'border-l-emerald-500',
    dot: 'bg-emerald-500',
    name: 'text-emerald-700 dark:text-emerald-300',
  },
  {
    avatar: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300',
    badge: 'bg-amber-50 text-amber-800 ring-amber-200 dark:bg-amber-950/70 dark:text-amber-300 dark:ring-amber-800',
    border: 'border-l-amber-500',
    dot: 'bg-amber-500',
    name: 'text-amber-700 dark:text-amber-300',
  },
  {
    avatar: 'bg-sky-100 text-sky-700 dark:bg-sky-950 dark:text-sky-300',
    badge: 'bg-sky-50 text-sky-700 ring-sky-200 dark:bg-sky-950/70 dark:text-sky-300 dark:ring-sky-800',
    border: 'border-l-sky-500',
    dot: 'bg-sky-500',
    name: 'text-sky-700 dark:text-sky-300',
  },
  {
    avatar: 'bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300',
    badge: 'bg-rose-50 text-rose-700 ring-rose-200 dark:bg-rose-950/70 dark:text-rose-300 dark:ring-rose-800',
    border: 'border-l-rose-500',
    dot: 'bg-rose-500',
    name: 'text-rose-700 dark:text-rose-300',
  },
  {
    avatar: 'bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300',
    badge: 'bg-violet-50 text-violet-700 ring-violet-200 dark:bg-violet-950/70 dark:text-violet-300 dark:ring-violet-800',
    border: 'border-l-violet-500',
    dot: 'bg-violet-500',
    name: 'text-violet-700 dark:text-violet-300',
  },
]

function hashString(input: string): number {
  let hash = 0
  for (let i = 0; i < input.length; i++) {
    hash = (hash * 31 + input.charCodeAt(i)) | 0
  }
  return Math.abs(hash)
}

export function getBotAccent(botKey: string | null | undefined, index?: number): BotAccent {
  if (typeof index === 'number' && index >= 0) {
    return BOT_ACCENTS[index % BOT_ACCENTS.length]
  }
  if (!botKey) return BOT_ACCENTS[0]
  return BOT_ACCENTS[hashString(botKey) % BOT_ACCENTS.length]
}

export interface ResolvedParticipant {
  bot_id: string
  name: string
  avatar_icon: string | null
  description: string | null
  position: number
}

export function resolveParticipant(
  participant: RoomParticipant,
  botMap: Map<string, Bot>,
): ResolvedParticipant {
  const bot = botMap.get(participant.bot_id)
  return {
    bot_id: participant.bot_id,
    name: participant.bot_name || participant.name || bot?.name || 'Bot',
    avatar_icon: participant.avatar_icon ?? bot?.avatar_icon ?? null,
    description: participant.description ?? bot?.description ?? null,
    position: participant.position,
  }
}

/**
 * Formats a bot mention for insertion into the room composer.
 * Single-word names use @BotName; multi-word or names with punctuation use @"Bot Name".
 */
export function formatBotMention(botName: string): string {
  const trimmed = botName.trim()
  if (/^[A-Za-z0-9_-]+$/.test(trimmed)) {
    return `@${trimmed}`
  }
  return `@"${trimmed.replace(/"/g, '')}"`
}

export interface MentionMatch {
  start: number
  end: number
  query: string
}

/**
 * Detects an active @mention token immediately before the cursor.
 * Triggers only at the start of text or after whitespace so email addresses do not trigger it.
 */
export function findActiveMention(text: string, cursorPos: number): MentionMatch | null {
  const before = text.slice(0, cursorPos)
  // Match @"partial name or @partialWord (no closing quote yet)
  const quoted = /(?:^|\s)(@"([^"\n]*))$/.exec(before)
  if (quoted) {
    const token = quoted[1]
    return {
      start: cursorPos - token.length,
      end: cursorPos,
      query: quoted[2],
    }
  }
  const simple = /(?:^|\s)(@([^\s@"\n]*))$/.exec(before)
  if (simple) {
    const token = simple[1]
    return {
      start: cursorPos - token.length,
      end: cursorPos,
      query: simple[2],
    }
  }
  return null
}

export function applyMentionInsertion(
  text: string,
  match: MentionMatch,
  botName: string,
): { nextText: string; nextCursor: number } {
  const formatted = `${formatBotMention(botName)} `
  const nextText = text.slice(0, match.start) + formatted + text.slice(match.end)
  return {
    nextText,
    nextCursor: match.start + formatted.length,
  }
}

export interface ParsedDelegationInfo {
  delegationId: string | null
  targetBotId: string | null
  targetBotName: string
  mode: DelegationMode
  status: DelegationStatus
  task: string
  context: string | null
  outputText: string | null
  errorText: string | null
  targetConversationId: string | null
  rawArgsFallback: string | null
  rawOutputFallback: string | null
}

function tryParseJsonObject(value: unknown): Record<string, unknown> | null {
  if (!value) return null
  if (typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>
  }
  if (typeof value === 'string') {
    try {
      const parsed = JSON.parse(value)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed as Record<string, unknown>
      }
    } catch {
      return null
    }
  }
  return null
}

export function extractDelegationInfo(
  toolCall: ToolCallItem,
  record?: DelegationRecord | null,
  botMap?: Map<string, Bot>,
): ParsedDelegationInfo {
  const argsObj = tryParseJsonObject(toolCall.arguments)
  const outObj = tryParseJsonObject(toolCall.output)

  const delegationId =
    record?.id ??
    toolCall.delegation_id ??
    (typeof outObj?.delegation_id === 'string' ? outObj.delegation_id : null)

  const targetBotId =
    record?.target_bot_id ??
    toolCall.target_bot_id ??
    (typeof outObj?.target_bot_id === 'string' ? outObj.target_bot_id : null)

  const argTarget =
    typeof argsObj?.target_bot === 'string'
      ? argsObj.target_bot
      : typeof argsObj?.target_bot_name === 'string'
        ? argsObj.target_bot_name
        : null

  const mappedTargetName = targetBotId ? botMap?.get(targetBotId)?.name ?? null : null

  const targetBotName =
    record?.target_bot_name ||
    toolCall.target_bot_name ||
    (typeof outObj?.target_bot_name === 'string' ? outObj.target_bot_name : null) ||
    mappedTargetName ||
    argTarget ||
    'Collaborator bot'

  const rawMode =
    record?.mode ??
    toolCall.mode ??
    (outObj?.mode === 'async' || argsObj?.mode === 'async' ? 'async' : 'sync')
  const mode: DelegationMode = rawMode === 'async' ? 'async' : 'sync'

  const rawStatusFromOut =
    typeof outObj?.status === 'string' ? outObj.status.toLowerCase() : null
  const validStatuses = new Set<DelegationStatus>([
    'queued',
    'running',
    'completed',
    'failed',
    'timed_out',
    'cancelled',
  ])

  let status: DelegationStatus
  if (record?.status && validStatuses.has(record.status)) {
    status = record.status
  } else if (toolCall.delegation_status && validStatuses.has(toolCall.delegation_status)) {
    status = toolCall.delegation_status
  } else if (rawStatusFromOut && validStatuses.has(rawStatusFromOut as DelegationStatus)) {
    status = rawStatusFromOut as DelegationStatus
  } else if (
    toolCall.status === 'error' ||
    toolCall.status === 'denied' ||
    toolCall.status === 'expired'
  ) {
    const errLower = (toolCall.error ?? '').toLowerCase()
    status = errLower.includes('cancel')
      ? 'cancelled'
      : errLower.includes('timed out') || errLower.includes('timeout')
        ? 'timed_out'
        : 'failed'
  } else if (toolCall.status === 'done') {
    if (outObj?.error) {
      const outErr = String(outObj.error).toLowerCase()
      status = outErr.includes('timeout') || outErr.includes('timed_out') ? 'timed_out' : 'failed'
    } else if (mode === 'async' && outObj?.status === 'queued') {
      status = 'queued'
    } else {
      status = 'completed'
    }
  } else if (toolCall.status === 'pending') {
    status = 'queued'
  } else {
    status = 'running'
  }

  const task =
    record?.task ??
    (typeof argsObj?.task === 'string'
      ? argsObj.task
      : typeof argsObj?.message === 'string'
        ? argsObj.message
        : '')

  const context =
    record?.context ?? (typeof argsObj?.context === 'string' ? argsObj.context : null)

  let outputText: string | null = record?.response_text ?? null
  if (!outputText && outObj) {
    if (typeof outObj.reply === 'string') outputText = outObj.reply
    else if (typeof outObj.response_text === 'string') outputText = outObj.response_text
    else if (typeof outObj.message === 'string' && !outObj.error) outputText = outObj.message
  }
  if (!outputText && typeof toolCall.output === 'string' && !outObj) {
    outputText = toolCall.output
  }

  let errorText: string | null = record?.error ?? toolCall.error ?? null
  if (!errorText && outObj?.error) {
    const detail =
      typeof outObj.detail === 'string'
        ? outObj.detail
        : typeof outObj.message === 'string'
          ? outObj.message
          : null
    errorText = detail ? `${String(outObj.error)}: ${detail}` : String(outObj.error)
  }

  const targetConversationId =
    record?.target_conversation_id ??
    (typeof outObj?.target_conversation_id === 'string' ? outObj.target_conversation_id : null)

  const rawArgsFallback =
    !argsObj && typeof toolCall.arguments === 'string' && toolCall.arguments.trim()
      ? toolCall.arguments
      : null

  const rawOutputFallback =
    !outputText && !errorText && outObj && Object.keys(outObj).length > 0
      ? JSON.stringify(outObj, null, 2)
      : null

  return {
    delegationId,
    targetBotId,
    targetBotName,
    mode,
    status,
    task,
    context,
    outputText,
    errorText,
    targetConversationId,
    rawArgsFallback,
    rawOutputFallback,
  }
}

export function upsertToolCall(
  list: ToolCallItem[],
  next: Partial<ToolCallItem> & { id: string; name: string; status: ToolCallItem['status'] },
): ToolCallItem[] {
  const idx = list.findIndex((t) => t.id === next.id)
  if (idx === -1) {
    return [...list, { arguments: null, ...next }]
  }
  const copy = [...list]
  const existing = copy[idx]
  copy[idx] = {
    ...existing,
    ...next,
    arguments: next.arguments !== undefined ? next.arguments : existing.arguments,
  }
  return copy
}

export function mergeMessages(existing: Message[], incoming: Message[]): Message[] {
  const map = new Map<string, Message>()
  for (const m of existing) map.set(m.id, m)
  for (const m of incoming) {
    const prev = map.get(m.id)
    map.set(m.id, prev ? { ...prev, ...m } : m)
  }
  return Array.from(map.values()).sort((a, b) => {
    if (a.seq !== b.seq) return a.seq - b.seq
    return a.created_at.localeCompare(b.created_at)
  })
}

/**
 * Resolves the effective leader bot ID for a room (§17.3).
 * Uses leader_bot_id, falling back to coordinator_bot_id, then the lowest-position participant.
 */
export function getRoomLeaderBotId(
  room: Pick<Room, 'leader_bot_id' | 'coordinator_bot_id' | 'participants'> | null | undefined,
): string | null {
  if (!room) return null
  if (room.leader_bot_id) return room.leader_bot_id
  if (room.coordinator_bot_id) return room.coordinator_bot_id
  if (room.participants.length === 0) return null
  const sorted = [...room.participants].sort((a, b) => a.position - b.position)
  return sorted[0]?.bot_id ?? null
}

export type ManagementToolCategory = 'bot' | 'group' | 'workflow'

export interface ManagementToolMeta {
  label: string
  category: ManagementToolCategory
  isWrite: boolean
  isDestructive?: boolean
}

const MANAGEMENT_TOOL_META: Record<string, ManagementToolMeta> = {
  list_bots: { label: 'List Bots', category: 'bot', isWrite: false },
  inspect_bot: { label: 'Inspect Bot', category: 'bot', isWrite: false },
  list_groups: { label: 'List Groups', category: 'group', isWrite: false },
  inspect_group: { label: 'Inspect Group', category: 'group', isWrite: false },
  list_workflows: { label: 'List Workflows', category: 'workflow', isWrite: false },
  create_bot: { label: 'Create Bot', category: 'bot', isWrite: true },
  update_bot: { label: 'Update Bot', category: 'bot', isWrite: true },
  delete_bot: { label: 'Delete Bot', category: 'bot', isWrite: true, isDestructive: true },
  create_group: { label: 'Create Group', category: 'group', isWrite: true },
  update_group: { label: 'Update Group', category: 'group', isWrite: true },
  add_group_member: { label: 'Add Group Member', category: 'group', isWrite: true },
  remove_group_member: { label: 'Remove Group Member', category: 'group', isWrite: true },
  set_group_leader: { label: 'Set Group Leader', category: 'group', isWrite: true },
  create_workflow: { label: 'Create Workflow', category: 'workflow', isWrite: true },
  update_workflow: { label: 'Update Workflow', category: 'workflow', isWrite: true },
  delete_workflow: {
    label: 'Delete Workflow',
    category: 'workflow',
    isWrite: true,
    isDestructive: true,
  },
}

export function isManagementTool(name: string): boolean {
  return Object.prototype.hasOwnProperty.call(MANAGEMENT_TOOL_META, name)
}

export function getManagementToolMeta(name: string): ManagementToolMeta | null {
  return MANAGEMENT_TOOL_META[name] ?? null
}

export function summarizeManagementAction(
  name: string,
  args: Record<string, unknown> | string | null,
  output?: unknown,
): string | null {
  const argsObj = tryParseJsonObject(args)
  const outObj = tryParseJsonObject(output)

  const str = (obj: Record<string, unknown> | null, keys: string[]): string | null => {
    if (!obj) return null
    for (const k of keys) {
      const v = obj[k]
      if (typeof v === 'string' && v.trim()) return v.trim()
    }
    return null
  }

  switch (name) {
    case 'create_bot':
    case 'update_bot':
    case 'delete_bot':
    case 'inspect_bot': {
      const target =
        str(outObj, ['name', 'bot_name']) ?? str(argsObj, ['name', 'bot', 'bot_name', 'bot_id'])
      return target ? `Bot: ${target}` : null
    }
    case 'create_group':
    case 'update_group':
    case 'inspect_group': {
      const title =
        str(outObj, ['title', 'name']) ?? str(argsObj, ['title', 'group', 'room'])
      const membersCount = Array.isArray(argsObj?.members) ? argsObj.members.length : null
      if (title && membersCount !== null) return `Group: ${title} (${membersCount} members)`
      return title ? `Group: ${title}` : null
    }
    case 'add_group_member':
    case 'remove_group_member':
    case 'set_group_leader': {
      const group = str(outObj, ['title', 'group']) ?? str(argsObj, ['group', 'room'])
      const bot = str(outObj, ['bot_name', 'leader_name']) ?? str(argsObj, ['bot', 'leader'])
      if (group && bot) return `${bot} → ${group}`
      return bot ?? group
    }
    case 'create_workflow':
    case 'update_workflow':
    case 'delete_workflow': {
      const wfName =
        str(outObj, ['name', 'workflow_name']) ?? str(argsObj, ['name', 'workflow'])
      const stepsCount = Array.isArray(argsObj?.steps)
        ? argsObj.steps.length
        : Array.isArray(outObj?.steps)
          ? outObj.steps.length
          : null
      if (wfName && stepsCount !== null) {
        return `Workflow: ${wfName} (${stepsCount} ${stepsCount === 1 ? 'step' : 'steps'})`
      }
      return wfName ? `Workflow: ${wfName}` : null
    }
    case 'list_workflows': {
      const group = str(argsObj, ['group', 'room'])
      return group ? `Group: ${group}` : 'All groups'
    }
    default:
      return null
  }
}
