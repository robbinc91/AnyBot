import 'dart:convert';

/// Parsed Server-Sent Event frame from AnyBot's streaming chat and room APIs.
/// Unknown event types are preserved as [SseUnknownEvent] and safely ignored (§15.4 #10).
sealed class SseEvent {
  const SseEvent({this.id, this.seq});
  final String? id;
  final int? seq;

  static int? _parseSeq(Map<String, dynamic> map, String? id) {
    final fromMap = (map['seq'] as num?)?.toInt();
    if (fromMap != null) return fromMap;
    if (id != null && id.isNotEmpty) {
      return int.tryParse(id);
    }
    return null;
  }

  static SseEvent parse({
    required String eventType,
    required String data,
    String? id,
  }) {
    Map<String, dynamic> map = const {};
    if (data.trim().isNotEmpty) {
      try {
        final decoded = jsonDecode(data);
        if (decoded is Map) {
          map = Map<String, dynamic>.from(decoded);
        }
      } catch (_) {
        map = {'message': data};
      }
    }

    final seq = _parseSeq(map, id);

    switch (eventType) {
      case 'turn_start':
        return SseTurnStartEvent(
          id: id,
          seq: seq,
          botId: map['bot_id']?.toString() ?? '',
          botName: map['bot_name']?.toString() ?? 'Bot',
          avatarIcon: map['avatar_icon']?.toString(),
          turnIndex: (map['turn_index'] as num?)?.toInt() ?? 1,
          maxTurns: (map['max_turns'] as num?)?.toInt() ?? 5,
          teamRole: map['team_role']?.toString(),
          workflowId: map['workflow_id']?.toString(),
          workflowStepIndex: (map['workflow_step_index'] as num?)?.toInt(),
          workflowStepTitle: map['workflow_step_title']?.toString(),
        );
      case 'message_start':
        return SseMessageStartEvent(
          id: id,
          seq: seq,
          conversationId: map['conversation_id']?.toString() ?? '',
          messageId: map['message_id']?.toString() ?? '',
          userMessageId: map['user_message_id']?.toString(),
          modelId: map['model_id']?.toString(),
          providerId: map['provider_id']?.toString(),
          createdAt: map['created_at']?.toString(),
          notice: map['notice']?.toString(),
          botId: map['bot_id']?.toString() ?? map['sender_bot_id']?.toString(),
          botName:
              map['bot_name']?.toString() ?? map['sender_bot_name']?.toString(),
          avatarIcon: map['avatar_icon']?.toString(),
          teamRole: map['team_role']?.toString(),
          workflowId: map['workflow_id']?.toString(),
          workflowStepIndex: (map['workflow_step_index'] as num?)?.toInt(),
          workflowStepTitle: map['workflow_step_title']?.toString(),
        );
      case 'token':
        return SseTokenEvent(
          id: id,
          seq: seq,
          messageId: map['message_id']?.toString() ?? '',
          delta: map['delta']?.toString() ?? '',
          botId: map['bot_id']?.toString() ?? map['sender_bot_id']?.toString(),
          botName:
              map['bot_name']?.toString() ?? map['sender_bot_name']?.toString(),
        );
      case 'tool_call_start':
        return SseToolCallStartEvent(
          id: id,
          seq: seq,
          messageId: map['message_id']?.toString() ?? '',
          toolCallId: map['tool_call_id']?.toString() ?? '',
          name: map['name']?.toString() ?? '',
          arguments: map['arguments'],
          startedAt: map['started_at']?.toString(),
          botId: map['bot_id']?.toString() ?? map['sender_bot_id']?.toString(),
          botName:
              map['bot_name']?.toString() ?? map['sender_bot_name']?.toString(),
          delegationId: map['delegation_id']?.toString(),
          targetBotId: map['target_bot_id']?.toString(),
          targetBotName: map['target_bot_name']?.toString(),
          mode: map['mode']?.toString(),
        );
      case 'tool_approval_required':
        return SseToolApprovalRequiredEvent(
          id: id,
          seq: seq,
          messageId: map['message_id']?.toString() ?? '',
          toolCallId: map['tool_call_id']?.toString() ?? '',
          approvalId: map['approval_id']?.toString() ?? '',
          name: map['name']?.toString() ?? '',
          arguments: map['arguments'],
          expiresAt: map['expires_at']?.toString(),
          botId: map['bot_id']?.toString() ?? map['sender_bot_id']?.toString(),
          botName:
              map['bot_name']?.toString() ?? map['sender_bot_name']?.toString(),
        );
      case 'tool_call_result':
        return SseToolCallResultEvent(
          id: id,
          seq: seq,
          messageId: map['message_id']?.toString() ?? '',
          toolCallId: map['tool_call_id']?.toString() ?? '',
          name: map['name']?.toString() ?? '',
          status: map['status']?.toString() ?? 'done',
          output: map['output'],
          error: map['error']?.toString(),
          truncated: map['truncated'] as bool? ?? false,
          outputFileId: map['output_file_id']?.toString(),
          durationMs: (map['duration_ms'] as num?)?.toInt(),
          finishedAt: map['finished_at']?.toString(),
          botId: map['bot_id']?.toString() ?? map['sender_bot_id']?.toString(),
          botName:
              map['bot_name']?.toString() ?? map['sender_bot_name']?.toString(),
          delegationId: map['delegation_id']?.toString(),
          targetBotId: map['target_bot_id']?.toString(),
          targetBotName: map['target_bot_name']?.toString(),
          mode: map['mode']?.toString(),
          delegationStatus: map['delegation_status']?.toString(),
        );
      case 'delegation_update':
        return SseDelegationUpdateEvent(
          id: id,
          seq: seq,
          delegationId: map['delegation_id']?.toString() ?? '',
          messageId: map['message_id']?.toString(),
          toolCallId: map['tool_call_id']?.toString(),
          callerBotId: map['caller_bot_id']?.toString(),
          targetBotId: map['target_bot_id']?.toString(),
          targetBotName: map['target_bot_name']?.toString(),
          targetConversationId: map['target_conversation_id']?.toString(),
          mode: map['mode']?.toString(),
          status: map['status']?.toString() ?? 'running',
          responseText: map['response_text']?.toString(),
          error: map['error']?.toString(),
          durationMs: (map['duration_ms'] as num?)?.toInt(),
        );
      case 'message_end':
        return SseMessageEndEvent(
          id: id,
          seq: seq,
          messageId: map['message_id']?.toString() ?? '',
          finishReason: map['finish_reason']?.toString() ?? 'stop',
          usage: map['usage'] is Map
              ? Map<String, dynamic>.from(map['usage'] as Map)
              : null,
          notice: map['notice']?.toString(),
          botId: map['bot_id']?.toString() ?? map['sender_bot_id']?.toString(),
          botName:
              map['bot_name']?.toString() ?? map['sender_bot_name']?.toString(),
          teamRole: map['team_role']?.toString(),
          workflowId: map['workflow_id']?.toString(),
          workflowStepIndex: (map['workflow_step_index'] as num?)?.toInt(),
          workflowStepTitle: map['workflow_step_title']?.toString(),
        );
      case 'workflow_start':
        return SseWorkflowStartEvent(
          id: id,
          seq: seq,
          workflowId: map['workflow_id']?.toString() ?? '',
          workflowName: map['workflow_name']?.toString() ?? 'Workflow',
          totalSteps: (map['total_steps'] as num?)?.toInt() ?? 0,
        );
      case 'workflow_step_start':
        return SseWorkflowStepStartEvent(
          id: id,
          seq: seq,
          workflowId: map['workflow_id']?.toString() ?? '',
          stepIndex: (map['step_index'] as num?)?.toInt() ?? 0,
          stepTitle: map['step_title']?.toString() ?? '',
          mode: map['mode']?.toString() == 'parallel'
              ? 'parallel'
              : 'sequential',
          botIds: map['bot_ids'] is List
              ? (map['bot_ids'] as List).map((e) => e.toString()).toList()
              : const [],
        );
      case 'workflow_step_end':
        return SseWorkflowStepEndEvent(
          id: id,
          seq: seq,
          workflowId: map['workflow_id']?.toString() ?? '',
          stepIndex: (map['step_index'] as num?)?.toInt() ?? 0,
          status: map['status']?.toString() ?? 'completed',
        );
      case 'team_role_update':
        return SseTeamRoleUpdateEvent(
          id: id,
          seq: seq,
          messageId: map['message_id']?.toString() ?? '',
          teamRole: map['team_role']?.toString() ?? 'final_answer',
        );
      case 'workspace_changed':
        return SseWorkspaceChangedEvent(
          id: id,
          seq: seq,
          entity: map['entity']?.toString() ?? 'bot',
          action: map['action']?.toString() ?? 'updated',
          targetId: map['id']?.toString() ?? '',
        );
      case 'room_run_end':
        return SseRoomRunEndEvent(
          id: id,
          seq: seq,
          roomId: map['room_id']?.toString() ?? '',
          turnsExecuted: (map['turns_executed'] as num?)?.toInt() ?? 0,
          stopped: map['stopped'] as bool? ?? false,
          status: map['status']?.toString() ?? 'completed',
        );
      case 'error':
        return SseErrorEvent(
          id: id,
          seq: seq,
          messageId: map['message_id']?.toString(),
          code: map['code']?.toString(),
          message: map['message']?.toString() ?? 'Stream error occurred.',
          botId: map['bot_id']?.toString() ?? map['sender_bot_id']?.toString(),
          botName:
              map['bot_name']?.toString() ?? map['sender_bot_name']?.toString(),
        );
      case 'notice':
        return SseNoticeEvent(
          id: id,
          seq: seq,
          messageId: map['message_id']?.toString(),
          message: map['message']?.toString() ?? '',
          botId: map['bot_id']?.toString() ?? map['sender_bot_id']?.toString(),
          botName:
              map['bot_name']?.toString() ?? map['sender_bot_name']?.toString(),
        );
      default:
        return SseUnknownEvent(
          id: id,
          seq: seq,
          eventType: eventType,
          rawData: data,
        );
    }
  }
}

class SseTurnStartEvent extends SseEvent {
  const SseTurnStartEvent({
    super.id,
    super.seq,
    required this.botId,
    required this.botName,
    this.avatarIcon,
    required this.turnIndex,
    required this.maxTurns,
    this.teamRole,
    this.workflowId,
    this.workflowStepIndex,
    this.workflowStepTitle,
  });

  final String botId;
  final String botName;
  final String? avatarIcon;
  final int turnIndex;
  final int maxTurns;
  final String? teamRole;
  final String? workflowId;
  final int? workflowStepIndex;
  final String? workflowStepTitle;
}

class SseMessageStartEvent extends SseEvent {
  const SseMessageStartEvent({
    super.id,
    super.seq,
    required this.conversationId,
    required this.messageId,
    this.userMessageId,
    this.modelId,
    this.providerId,
    this.createdAt,
    this.notice,
    this.botId,
    this.botName,
    this.avatarIcon,
    this.teamRole,
    this.workflowId,
    this.workflowStepIndex,
    this.workflowStepTitle,
  });

  final String conversationId;
  final String messageId;
  final String? userMessageId;
  final String? modelId;
  final String? providerId;
  final String? createdAt;
  final String? notice;
  final String? botId;
  final String? botName;
  final String? avatarIcon;
  final String? teamRole;
  final String? workflowId;
  final int? workflowStepIndex;
  final String? workflowStepTitle;
}

class SseTokenEvent extends SseEvent {
  const SseTokenEvent({
    super.id,
    super.seq,
    required this.messageId,
    required this.delta,
    this.botId,
    this.botName,
  });

  final String messageId;
  final String delta;
  final String? botId;
  final String? botName;
}

class SseToolCallStartEvent extends SseEvent {
  const SseToolCallStartEvent({
    super.id,
    super.seq,
    required this.messageId,
    required this.toolCallId,
    required this.name,
    required this.arguments,
    this.startedAt,
    this.botId,
    this.botName,
    this.delegationId,
    this.targetBotId,
    this.targetBotName,
    this.mode,
  });

  final String messageId;
  final String toolCallId;
  final String name;
  final Object? arguments;
  final String? startedAt;
  final String? botId;
  final String? botName;
  final String? delegationId;
  final String? targetBotId;
  final String? targetBotName;
  final String? mode;
}

class SseToolApprovalRequiredEvent extends SseEvent {
  const SseToolApprovalRequiredEvent({
    super.id,
    super.seq,
    required this.messageId,
    required this.toolCallId,
    required this.approvalId,
    required this.name,
    required this.arguments,
    this.expiresAt,
    this.botId,
    this.botName,
  });

  final String messageId;
  final String toolCallId;
  final String approvalId;
  final String name;
  final Object? arguments;
  final String? expiresAt;
  final String? botId;
  final String? botName;
}

class SseToolCallResultEvent extends SseEvent {
  const SseToolCallResultEvent({
    super.id,
    super.seq,
    required this.messageId,
    required this.toolCallId,
    required this.name,
    required this.status,
    this.output,
    this.error,
    this.truncated = false,
    this.outputFileId,
    this.durationMs,
    this.finishedAt,
    this.botId,
    this.botName,
    this.delegationId,
    this.targetBotId,
    this.targetBotName,
    this.mode,
    this.delegationStatus,
  });

  final String messageId;
  final String toolCallId;
  final String name;
  final String status;
  final Object? output;
  final String? error;
  final bool truncated;
  final String? outputFileId;
  final int? durationMs;
  final String? finishedAt;
  final String? botId;
  final String? botName;
  final String? delegationId;
  final String? targetBotId;
  final String? targetBotName;
  final String? mode;
  final String? delegationStatus;
}

class SseDelegationUpdateEvent extends SseEvent {
  const SseDelegationUpdateEvent({
    super.id,
    super.seq,
    required this.delegationId,
    this.messageId,
    this.toolCallId,
    this.callerBotId,
    this.targetBotId,
    this.targetBotName,
    this.targetConversationId,
    this.mode,
    required this.status,
    this.responseText,
    this.error,
    this.durationMs,
  });

  final String delegationId;
  final String? messageId;
  final String? toolCallId;
  final String? callerBotId;
  final String? targetBotId;
  final String? targetBotName;
  final String? targetConversationId;
  final String? mode;
  final String status;
  final String? responseText;
  final String? error;
  final int? durationMs;
}

class SseMessageEndEvent extends SseEvent {
  const SseMessageEndEvent({
    super.id,
    super.seq,
    required this.messageId,
    required this.finishReason,
    this.usage,
    this.notice,
    this.botId,
    this.botName,
    this.teamRole,
    this.workflowId,
    this.workflowStepIndex,
    this.workflowStepTitle,
  });

  final String messageId;
  final String finishReason;
  final Map<String, dynamic>? usage;
  final String? notice;
  final String? botId;
  final String? botName;
  final String? teamRole;
  final String? workflowId;
  final int? workflowStepIndex;
  final String? workflowStepTitle;
}

class SseWorkflowStartEvent extends SseEvent {
  const SseWorkflowStartEvent({
    super.id,
    super.seq,
    required this.workflowId,
    required this.workflowName,
    required this.totalSteps,
  });

  final String workflowId;
  final String workflowName;
  final int totalSteps;
}

class SseWorkflowStepStartEvent extends SseEvent {
  const SseWorkflowStepStartEvent({
    super.id,
    super.seq,
    required this.workflowId,
    required this.stepIndex,
    required this.stepTitle,
    required this.mode,
    required this.botIds,
  });

  final String workflowId;
  final int stepIndex;
  final String stepTitle;
  final String mode; // sequential | parallel
  final List<String> botIds;
}

class SseWorkflowStepEndEvent extends SseEvent {
  const SseWorkflowStepEndEvent({
    super.id,
    super.seq,
    required this.workflowId,
    required this.stepIndex,
    required this.status,
  });

  final String workflowId;
  final int stepIndex;
  final String status; // completed | skipped | failed | stopped
}

class SseTeamRoleUpdateEvent extends SseEvent {
  const SseTeamRoleUpdateEvent({
    super.id,
    super.seq,
    required this.messageId,
    required this.teamRole,
  });

  final String messageId;
  final String teamRole;
}

class SseWorkspaceChangedEvent extends SseEvent {
  const SseWorkspaceChangedEvent({
    super.id,
    super.seq,
    required this.entity,
    required this.action,
    required this.targetId,
  });

  final String entity; // bot | room | workflow
  final String action; // created | updated | deleted
  final String targetId;
}

class SseRoomRunEndEvent extends SseEvent {
  const SseRoomRunEndEvent({
    super.id,
    super.seq,
    required this.roomId,
    required this.turnsExecuted,
    required this.stopped,
    required this.status,
  });

  final String roomId;
  final int turnsExecuted;
  final bool stopped;
  /// 'completed' | 'stopped' | 'partial_error' | 'failed'
  final String status;
}

class SseErrorEvent extends SseEvent {
  const SseErrorEvent({
    super.id,
    super.seq,
    this.messageId,
    this.code,
    required this.message,
    this.botId,
    this.botName,
  });

  final String? messageId;
  final String? code;
  final String message;
  final String? botId;
  final String? botName;
}

class SseNoticeEvent extends SseEvent {
  const SseNoticeEvent({
    super.id,
    super.seq,
    this.messageId,
    required this.message,
    this.botId,
    this.botName,
  });

  final String? messageId;
  final String message;
  final String? botId;
  final String? botName;
}

class SseUnknownEvent extends SseEvent {
  const SseUnknownEvent({
    super.id,
    super.seq,
    required this.eventType,
    required this.rawData,
  });

  final String eventType;
  final String rawData;
}
