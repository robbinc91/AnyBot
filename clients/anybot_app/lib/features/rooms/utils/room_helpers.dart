import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../../chat/models/bot.dart';
import '../../chat/models/message.dart';
import '../models/room_models.dart';

/// Deterministic accent palette for per-bot attribution in group rooms.
class BotAccent {
  const BotAccent({
    required this.primary,
    required this.lightBg,
    required this.darkBg,
  });

  final Color primary;
  final Color lightBg;
  final Color darkBg;

  Color backgroundFor(Brightness brightness) =>
      brightness == Brightness.dark ? darkBg : lightBg;
}

const List<BotAccent> _kBotAccents = [
  BotAccent(
    primary: Color(0xFF4F46E5), // indigo
    lightBg: Color(0xFFEEF2FF),
    darkBg: Color(0xFF1E1B4B),
  ),
  BotAccent(
    primary: Color(0xFF059669), // emerald
    lightBg: Color(0xFFECFDF5),
    darkBg: Color(0xFF064E3B),
  ),
  BotAccent(
    primary: Color(0xFFD97706), // amber
    lightBg: Color(0xFFFFFBEB),
    darkBg: Color(0xFF78350F),
  ),
  BotAccent(
    primary: Color(0xFF0284C7), // sky
    lightBg: Color(0xFFF0F9FF),
    darkBg: Color(0xFF0C4A6E),
  ),
  BotAccent(
    primary: Color(0xFFE11D48), // rose
    lightBg: Color(0xFFFFF1F2),
    darkBg: Color(0xFF881337),
  ),
  BotAccent(
    primary: Color(0xFF7C3AED), // violet
    lightBg: Color(0xFFF5F3FF),
    darkBg: Color(0xFF4C1D95),
  ),
];

int _hashString(String input) {
  var hash = 0;
  for (final code in input.codeUnits) {
    hash = ((hash * 31) + code) & 0x7fffffff;
  }
  return hash;
}

BotAccent getBotAccent(String? botKey, {int? index}) {
  if (index != null && index >= 0) {
    return _kBotAccents[index % _kBotAccents.length];
  }
  if (botKey == null || botKey.isEmpty) {
    return _kBotAccents[0];
  }
  return _kBotAccents[_hashString(botKey) % _kBotAccents.length];
}

class ResolvedParticipant {
  const ResolvedParticipant({
    required this.botId,
    required this.name,
    this.avatarIcon,
    this.description,
    required this.position,
  });

  final String botId;
  final String name;
  final String? avatarIcon;
  final String? description;
  final int position;
}

ResolvedParticipant resolveParticipant(
  RoomParticipantModel participant,
  Map<String, BotModel> botMap,
) {
  final bot = botMap[participant.botId];
  final resolvedName = (participant.botName?.trim().isNotEmpty == true)
      ? participant.botName!.trim()
      : (participant.name?.trim().isNotEmpty == true)
          ? participant.name!.trim()
          : (bot?.name ?? 'Bot');
  return ResolvedParticipant(
    botId: participant.botId,
    name: resolvedName,
    avatarIcon: participant.avatarIcon ?? bot?.avatarIcon,
    description: participant.description ?? bot?.description,
    position: participant.position,
  );
}

String botInitials(String? name) {
  final words = (name ?? '')
      .trim()
      .split(RegExp(r'\s+'))
      .where((w) => RegExp(r'[A-Za-z0-9]').hasMatch(w))
      .toList();
  if (words.isEmpty) return 'B';
  if (words.length == 1) {
    final cleaned = words[0].replaceAll(RegExp(r'[^A-Za-z0-9]'), '');
    return cleaned.substring(0, cleaned.length >= 2 ? 2 : cleaned.length).toUpperCase();
  }
  final first = RegExp(r'[A-Za-z0-9]').stringMatch(words.first) ?? '';
  final last = RegExp(r'[A-Za-z0-9]').stringMatch(words.last) ?? '';
  return (first + last).toUpperCase();
}

/// True when [icon] looks like a short emoji rather than a textual icon slug.
bool isEmojiAvatar(String? icon) {
  if (icon == null) return false;
  final trimmed = icon.trim();
  if (trimmed.isEmpty) return false;
  // Plain ASCII words like "sparkles" or "bot" are textual slugs, not emojis.
  if (RegExp(r'^[\x20-\x7E]+$').hasMatch(trimmed)) return false;
  return trimmed.runes.length <= 4;
}

/// Formats a bot mention for insertion into the room composer:
/// single-word alphanumeric names use `@BotName`; multi-word or punctuation names use `@"Bot Name"`.
String formatBotMention(String botName) {
  final trimmed = botName.trim();
  if (RegExp(r'^[A-Za-z0-9_-]+$').hasMatch(trimmed)) {
    return '@$trimmed';
  }
  return '@"${trimmed.replaceAll('"', '')}"';
}

class MentionMatch {
  const MentionMatch({
    required this.start,
    required this.end,
    required this.query,
  });

  final int start;
  final int end;
  final String query;
}

/// Detects an active `@mention` token immediately before [cursorPos].
/// Triggers only at the start of text or after whitespace so emails like
/// `bob@alpha.com` never trigger the picker (§16.4 #10).
MentionMatch? findActiveMention(String text, int cursorPos) {
  if (cursorPos < 0 || cursorPos > text.length) return null;
  final before = text.substring(0, cursorPos);

  final quoted = RegExp(r'(?:^|\s)(@"([^"\n]*))$').firstMatch(before);
  if (quoted != null) {
    final token = quoted.group(1)!;
    return MentionMatch(
      start: cursorPos - token.length,
      end: cursorPos,
      query: quoted.group(2) ?? '',
    );
  }

  final simple = RegExp(r'(?:^|\s)(@([^\s@"\n]*))$').firstMatch(before);
  if (simple != null) {
    final token = simple.group(1)!;
    return MentionMatch(
      start: cursorPos - token.length,
      end: cursorPos,
      query: simple.group(2) ?? '',
    );
  }

  return null;
}

({String nextText, int nextCursor}) applyMentionInsertion(
  String text,
  MentionMatch match,
  String botName,
) {
  final formatted = '${formatBotMention(botName)} ';
  final nextText =
      text.substring(0, match.start) + formatted + text.substring(match.end);
  return (nextText: nextText, nextCursor: match.start + formatted.length);
}

const Set<String> kValidDelegationStatuses = {
  'queued',
  'running',
  'completed',
  'failed',
  'timed_out',
  'cancelled',
};

class ParsedDelegationInfo {
  const ParsedDelegationInfo({
    this.delegationId,
    this.targetBotId,
    required this.targetBotName,
    required this.mode,
    required this.status,
    required this.task,
    this.context,
    this.outputText,
    this.errorText,
    this.targetConversationId,
    this.rawArgsFallback,
    this.rawOutputFallback,
  });

  final String? delegationId;
  final String? targetBotId;
  final String targetBotName;
  final DelegationMode mode;
  final DelegationStatus status;
  final String task;
  final String? context;
  final String? outputText;
  final String? errorText;
  final String? targetConversationId;
  final String? rawArgsFallback;
  final String? rawOutputFallback;
}

Map<String, dynamic>? _tryParseJsonObject(Object? value) {
  if (value == null) return null;
  if (value is Map) {
    return Map<String, dynamic>.from(value);
  }
  if (value is String) {
    final trimmed = value.trim();
    if (trimmed.isEmpty) return null;
    try {
      final decoded = jsonDecode(trimmed);
      if (decoded is Map) {
        return Map<String, dynamic>.from(decoded);
      }
    } catch (_) {
      return null;
    }
  }
  return null;
}

String? _nonEmptyString(Object? value) {
  if (value is String && value.trim().isNotEmpty) return value;
  return null;
}

ParsedDelegationInfo extractDelegationInfo(
  ToolCallItem toolCall, {
  DelegationRecordModel? record,
  Map<String, BotModel>? botMap,
}) {
  final argsObj = _tryParseJsonObject(toolCall.arguments);
  final outObj = _tryParseJsonObject(toolCall.output);

  final delegationId = record?.id ??
      toolCall.delegationId ??
      _nonEmptyString(outObj?['delegation_id']);

  final targetBotId = record?.targetBotId ??
      toolCall.targetBotId ??
      _nonEmptyString(outObj?['target_bot_id']);

  final argTarget = _nonEmptyString(argsObj?['target_bot']) ??
      _nonEmptyString(argsObj?['target_bot_name']);

  final mappedTargetName = (targetBotId != null && botMap != null) ? botMap[targetBotId]?.name : null;

  final targetBotName = _nonEmptyString(record?.targetBotName) ??
      _nonEmptyString(toolCall.targetBotName) ??
      _nonEmptyString(outObj?['target_bot_name']) ??
      mappedTargetName ??
      argTarget ??
      'Collaborator bot';

  final rawMode = record?.mode ??
      toolCall.mode ??
      ((outObj?['mode'] == 'async' || argsObj?['mode'] == 'async')
          ? 'async'
          : 'sync');
  final DelegationMode mode = rawMode == 'async' ? 'async' : 'sync';

  final outStatusRaw = _nonEmptyString(outObj?['status'])?.toLowerCase();

  DelegationStatus status;
  if (record != null && kValidDelegationStatuses.contains(record.status)) {
    status = record.status;
  } else if (toolCall.delegationStatus != null &&
      kValidDelegationStatuses.contains(toolCall.delegationStatus)) {
    status = toolCall.delegationStatus!;
  } else if (outStatusRaw != null &&
      kValidDelegationStatuses.contains(outStatusRaw)) {
    status = outStatusRaw;
  } else if (toolCall.status == 'error' ||
      toolCall.status == 'denied' ||
      toolCall.status == 'expired') {
    final errLower = (toolCall.error ?? '').toLowerCase();
    if (errLower.contains('cancel')) {
      status = 'cancelled';
    } else if (errLower.contains('timed out') || errLower.contains('timeout')) {
      status = 'timed_out';
    } else {
      status = 'failed';
    }
  } else if (toolCall.status == 'done') {
    if (outObj?['error'] != null) {
      final outErr = outObj!['error'].toString().toLowerCase();
      status = (outErr.contains('timeout') || outErr.contains('timed_out'))
          ? 'timed_out'
          : 'failed';
    } else if (mode == 'async' && outStatusRaw == 'queued') {
      status = 'queued';
    } else {
      status = 'completed';
    }
  } else if (toolCall.status == 'running') {
    status = 'running';
  } else {
    status = 'queued';
  }

  final task = _nonEmptyString(record?.task) ??
      _nonEmptyString(argsObj?['task']) ??
      _nonEmptyString(argsObj?['message']) ??
      '';

  final context =
      _nonEmptyString(record?.context) ?? _nonEmptyString(argsObj?['context']);

  final outputText = _nonEmptyString(record?.responseText) ??
      _nonEmptyString(outObj?['reply']) ??
      _nonEmptyString(outObj?['response']) ??
      _nonEmptyString(outObj?['response_text']) ??
      _nonEmptyString(outObj?['message']) ??
      (outObj == null ? _nonEmptyString(toolCall.output) : null);

  String? errorText =
      _nonEmptyString(record?.error) ?? _nonEmptyString(toolCall.error);
  if (errorText == null && outObj?['error'] != null) {
    final errVal = outObj!['error'].toString();
    final detail = _nonEmptyString(outObj['detail']) ??
        _nonEmptyString(outObj['message']);
    errorText = detail != null ? '$errVal: $detail' : errVal;
  }

  final targetConversationId = record?.targetConversationId ??
      _nonEmptyString(outObj?['target_conversation_id']);

  final rawArgsFallback =
      argsObj == null ? _nonEmptyString(toolCall.arguments) : null;

  String? rawOutputFallback;
  if (outputText == null &&
      errorText == null &&
      outObj != null &&
      outObj.isNotEmpty) {
    try {
      rawOutputFallback = const JsonEncoder.withIndent('  ').convert(outObj);
    } catch (_) {
      rawOutputFallback = outObj.toString();
    }
  }

  return ParsedDelegationInfo(
    delegationId: delegationId,
    targetBotId: targetBotId,
    targetBotName: targetBotName,
    mode: mode,
    status: status,
    task: task,
    context: context,
    outputText: outputText,
    errorText: errorText,
    targetConversationId: targetConversationId,
    rawArgsFallback: rawArgsFallback,
    rawOutputFallback: rawOutputFallback,
  );
}

String? formatDurationLabel(
  int? durationMs, {
  DateTime? startedAt,
  DateTime? completedAt,
}) {
  var ms = durationMs;
  if (ms == null && startedAt != null && completedAt != null) {
    final diff = completedAt.difference(startedAt).inMilliseconds;
    if (diff >= 0) ms = diff;
  }
  if (ms == null) return null;
  if (ms < 1000) return '${ms}ms';
  final secs = ms / 1000;
  if (secs < 60) return '${secs.toStringAsFixed(1)}s';
  final mins = ms ~/ 60000;
  final rem = (ms % 60000) ~/ 1000;
  return '${mins}m ${rem}s';
}

List<MessageModel> mergeMessagesById(
  List<MessageModel> existing,
  List<MessageModel> incoming,
) {
  final map = <String, MessageModel>{};
  for (final m in existing) {
    map[m.id] = m;
  }
  for (final m in incoming) {
    map[m.id] = m;
  }
  final merged = map.values.toList();
  merged.sort((a, b) {
    final seqCmp = a.seq.compareTo(b.seq);
    if (seqCmp != 0) return seqCmp;
    return a.createdAt.compareTo(b.createdAt);
  });
  return merged;
}


/// Resolves the effective leader bot ID for a room (§17.3).
String? getRoomLeaderBotId(RoomModel? room) => room?.effectiveLeaderBotId;

/// Formats a 0-based workflow step index into a 1-based display label (§17.6 #17).
String? formatStepLabel(int? stepIndex, String? stepTitle) {
  final hasIndex = stepIndex != null && stepIndex >= 0;
  final cleanTitle = stepTitle?.trim();
  final hasTitle = cleanTitle != null && cleanTitle.isNotEmpty;
  if (hasIndex && hasTitle) return 'Step ${stepIndex + 1} · $cleanTitle';
  if (hasIndex) return 'Step ${stepIndex + 1}';
  if (hasTitle) return cleanTitle;
  return null;
}

class ManagementToolMeta {
  const ManagementToolMeta({
    required this.label,
    required this.category,
    required this.isWrite,
    this.isDestructive = false,
  });

  final String label;
  final String category; // 'bot' | 'group' | 'workflow'
  final bool isWrite;
  final bool isDestructive;
}

const Map<String, ManagementToolMeta> kManagementToolMeta = {
  'list_bots': ManagementToolMeta(
    label: 'List Bots',
    category: 'bot',
    isWrite: false,
  ),
  'inspect_bot': ManagementToolMeta(
    label: 'Inspect Bot',
    category: 'bot',
    isWrite: false,
  ),
  'list_groups': ManagementToolMeta(
    label: 'List Groups',
    category: 'group',
    isWrite: false,
  ),
  'inspect_group': ManagementToolMeta(
    label: 'Inspect Group',
    category: 'group',
    isWrite: false,
  ),
  'list_workflows': ManagementToolMeta(
    label: 'List Workflows',
    category: 'workflow',
    isWrite: false,
  ),
  'create_bot': ManagementToolMeta(
    label: 'Create Bot',
    category: 'bot',
    isWrite: true,
  ),
  'update_bot': ManagementToolMeta(
    label: 'Update Bot',
    category: 'bot',
    isWrite: true,
  ),
  'delete_bot': ManagementToolMeta(
    label: 'Delete Bot',
    category: 'bot',
    isWrite: true,
    isDestructive: true,
  ),
  'create_group': ManagementToolMeta(
    label: 'Create Group',
    category: 'group',
    isWrite: true,
  ),
  'update_group': ManagementToolMeta(
    label: 'Update Group',
    category: 'group',
    isWrite: true,
  ),
  'add_group_member': ManagementToolMeta(
    label: 'Add Group Member',
    category: 'group',
    isWrite: true,
  ),
  'remove_group_member': ManagementToolMeta(
    label: 'Remove Group Member',
    category: 'group',
    isWrite: true,
  ),
  'set_group_leader': ManagementToolMeta(
    label: 'Set Group Leader',
    category: 'group',
    isWrite: true,
  ),
  'create_workflow': ManagementToolMeta(
    label: 'Create Workflow',
    category: 'workflow',
    isWrite: true,
  ),
  'update_workflow': ManagementToolMeta(
    label: 'Update Workflow',
    category: 'workflow',
    isWrite: true,
  ),
  'delete_workflow': ManagementToolMeta(
    label: 'Delete Workflow',
    category: 'workflow',
    isWrite: true,
    isDestructive: true,
  ),
};

bool isManagementTool(String name) => kManagementToolMeta.containsKey(name);

ManagementToolMeta? getManagementToolMeta(String name) =>
    kManagementToolMeta[name];

String? summarizeManagementAction(
  String name,
  Object? args, [
  Object? output,
]) {
  final argsObj = _tryParseJsonObject(args);
  final outObj = _tryParseJsonObject(output);

  String? str(Map<String, dynamic>? obj, List<String> keys) {
    if (obj == null) return null;
    for (final k in keys) {
      final v = obj[k];
      if (v is String && v.trim().isNotEmpty) return v.trim();
    }
    return null;
  }

  switch (name) {
    case 'create_bot':
    case 'update_bot':
    case 'delete_bot':
    case 'inspect_bot':
      final target = str(outObj, const ['name', 'bot_name']) ??
          str(argsObj, const ['name', 'bot', 'bot_name', 'bot_id']);
      return target != null ? 'Bot: $target' : null;
    case 'create_group':
    case 'update_group':
    case 'inspect_group':
      final title = str(outObj, const ['title', 'name']) ??
          str(argsObj, const ['title', 'group', 'room']);
      final members = argsObj?['members'];
      final membersCount = members is List ? members.length : null;
      if (title != null && membersCount != null) {
        return 'Group: $title ($membersCount members)';
      }
      return title != null ? 'Group: $title' : null;
    case 'add_group_member':
    case 'remove_group_member':
    case 'set_group_leader':
      final group = str(outObj, const ['title', 'group']) ??
          str(argsObj, const ['group', 'room']);
      final bot = str(outObj, const ['bot_name', 'leader_name']) ??
          str(argsObj, const ['bot', 'leader']);
      if (group != null && bot != null) return '$bot → $group';
      return bot ?? group;
    case 'create_workflow':
    case 'update_workflow':
    case 'delete_workflow':
      final wfName = str(outObj, const ['name', 'workflow_name']) ??
          str(argsObj, const ['name', 'workflow']);
      final argSteps = argsObj?['steps'];
      final outSteps = outObj?['steps'];
      final stepsCount = argSteps is List
          ? argSteps.length
          : (outSteps is List ? outSteps.length : null);
      if (wfName != null && stepsCount != null) {
        return 'Workflow: $wfName ($stepsCount ${stepsCount == 1 ? 'step' : 'steps'})';
      }
      return wfName != null ? 'Workflow: $wfName' : null;
    case 'list_workflows':
      final group = str(argsObj, const ['group', 'room']);
      return group != null ? 'Group: $group' : 'All groups';
    default:
      return null;
  }
}
