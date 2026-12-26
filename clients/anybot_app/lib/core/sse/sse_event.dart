import 'dart:convert';

/// Parsed Server-Sent Event frame from AnyBot's streaming chat API.
/// Unknown event types are preserved as [SseUnknownEvent] and safely ignored (§15.4 #10).
sealed class SseEvent {
  const SseEvent({this.id});
  final String? id;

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

    switch (eventType) {
      case 'message_start':
        return SseMessageStartEvent(
          id: id,
          conversationId: map['conversation_id']?.toString() ?? '',
          messageId: map['message_id']?.toString() ?? '',
          userMessageId: map['user_message_id']?.toString(),
          modelId: map['model_id']?.toString(),
          providerId: map['provider_id']?.toString(),
          createdAt: map['created_at']?.toString(),
          notice: map['notice']?.toString(),
          seq: (map['seq'] as num?)?.toInt(),
        );
      case 'token':
        return SseTokenEvent(
          id: id,
          messageId: map['message_id']?.toString() ?? '',
          delta: map['delta']?.toString() ?? '',
        );
      case 'tool_call_start':
        return SseToolCallStartEvent(
          id: id,
          messageId: map['message_id']?.toString() ?? '',
          toolCallId: map['tool_call_id']?.toString() ?? '',
          name: map['name']?.toString() ?? '',
          arguments: map['arguments'],
          startedAt: map['started_at']?.toString(),
        );
      case 'tool_approval_required':
        return SseToolApprovalRequiredEvent(
          id: id,
          messageId: map['message_id']?.toString() ?? '',
          toolCallId: map['tool_call_id']?.toString() ?? '',
          approvalId: map['approval_id']?.toString() ?? '',
          name: map['name']?.toString() ?? '',
          arguments: map['arguments'],
          expiresAt: map['expires_at']?.toString(),
        );
      case 'tool_call_result':
        return SseToolCallResultEvent(
          id: id,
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
        );
      case 'message_end':
        return SseMessageEndEvent(
          id: id,
          messageId: map['message_id']?.toString() ?? '',
          finishReason: map['finish_reason']?.toString() ?? 'stop',
          usage: map['usage'] is Map
              ? Map<String, dynamic>.from(map['usage'] as Map)
              : null,
          notice: map['notice']?.toString(),
        );
      case 'error':
        return SseErrorEvent(
          id: id,
          messageId: map['message_id']?.toString(),
          code: map['code']?.toString(),
          message: map['message']?.toString() ?? 'Stream error occurred.',
        );
      case 'notice':
        return SseNoticeEvent(
          id: id,
          messageId: map['message_id']?.toString(),
          message: map['message']?.toString() ?? '',
        );
      default:
        return SseUnknownEvent(id: id, eventType: eventType, rawData: data);
    }
  }
}

class SseMessageStartEvent extends SseEvent {
  const SseMessageStartEvent({
    super.id,
    required this.conversationId,
    required this.messageId,
    this.userMessageId,
    this.modelId,
    this.providerId,
    this.createdAt,
    this.notice,
    this.seq,
  });

  final String conversationId;
  final String messageId;
  final String? userMessageId;
  final String? modelId;
  final String? providerId;
  final String? createdAt;
  final String? notice;
  final int? seq;
}

class SseTokenEvent extends SseEvent {
  const SseTokenEvent({
    super.id,
    required this.messageId,
    required this.delta,
  });

  final String messageId;
  final String delta;
}

class SseToolCallStartEvent extends SseEvent {
  const SseToolCallStartEvent({
    super.id,
    required this.messageId,
    required this.toolCallId,
    required this.name,
    required this.arguments,
    this.startedAt,
  });

  final String messageId;
  final String toolCallId;
  final String name;
  final Object? arguments;
  final String? startedAt;
}

class SseToolApprovalRequiredEvent extends SseEvent {
  const SseToolApprovalRequiredEvent({
    super.id,
    required this.messageId,
    required this.toolCallId,
    required this.approvalId,
    required this.name,
    required this.arguments,
    this.expiresAt,
  });

  final String messageId;
  final String toolCallId;
  final String approvalId;
  final String name;
  final Object? arguments;
  final String? expiresAt;
}

class SseToolCallResultEvent extends SseEvent {
  const SseToolCallResultEvent({
    super.id,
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
}

class SseMessageEndEvent extends SseEvent {
  const SseMessageEndEvent({
    super.id,
    required this.messageId,
    required this.finishReason,
    this.usage,
    this.notice,
  });

  final String messageId;
  final String finishReason;
  final Map<String, dynamic>? usage;
  final String? notice;
}

class SseErrorEvent extends SseEvent {
  const SseErrorEvent({
    super.id,
    this.messageId,
    this.code,
    required this.message,
  });

  final String? messageId;
  final String? code;
  final String message;
}

class SseNoticeEvent extends SseEvent {
  const SseNoticeEvent({
    super.id,
    this.messageId,
    required this.message,
  });

  final String? messageId;
  final String message;
}

class SseUnknownEvent extends SseEvent {
  const SseUnknownEvent({
    super.id,
    required this.eventType,
    required this.rawData,
  });

  final String eventType;
  final String rawData;
}
