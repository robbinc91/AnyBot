import 'file_record.dart';

class ToolCallItem {
  const ToolCallItem({
    required this.id,
    required this.name,
    this.arguments,
    required this.status,
    this.output,
    this.error,
    this.truncated = false,
    this.outputFileId,
    this.approvalId,
    this.expiresAt,
    this.durationMs,
    this.startedAt,
    this.finishedAt,
    this.botId,
    this.botName,
    this.delegationId,
    this.targetBotId,
    this.targetBotName,
    this.mode,
    this.delegationStatus,
  });

  final String id;
  final String name;
  final Object? arguments;
  final String status; // running | awaiting_approval | done | error | denied | expired
  final Object? output;
  final String? error;
  final bool truncated;
  final String? outputFileId;
  final String? approvalId;
  final String? expiresAt;
  final int? durationMs;
  final String? startedAt;
  final String? finishedAt;
  final String? botId;
  final String? botName;
  final String? delegationId;
  final String? targetBotId;
  final String? targetBotName;
  final String? mode;
  final String? delegationStatus;

  bool get isAwaitingApproval => status == 'awaiting_approval';
  bool get isRunning => status == 'running';
  bool get isDone => status == 'done';
  bool get isError => status == 'error';
  bool get isDenied => status == 'denied' || status == 'expired';
  bool get isDelegation => name == 'delegate_to_bot' || name == 'message_bot';

  ToolCallItem copyWith({
    String? name,
    Object? arguments,
    String? status,
    Object? output,
    String? error,
    bool? truncated,
    String? outputFileId,
    String? approvalId,
    String? expiresAt,
    int? durationMs,
    String? startedAt,
    String? finishedAt,
    String? botId,
    String? botName,
    String? delegationId,
    String? targetBotId,
    String? targetBotName,
    String? mode,
    String? delegationStatus,
  }) {
    return ToolCallItem(
      id: id,
      name: name ?? this.name,
      arguments: arguments ?? this.arguments,
      status: status ?? this.status,
      output: output ?? this.output,
      error: error ?? this.error,
      truncated: truncated ?? this.truncated,
      outputFileId: outputFileId ?? this.outputFileId,
      approvalId: approvalId ?? this.approvalId,
      expiresAt: expiresAt ?? this.expiresAt,
      durationMs: durationMs ?? this.durationMs,
      startedAt: startedAt ?? this.startedAt,
      finishedAt: finishedAt ?? this.finishedAt,
      botId: botId ?? this.botId,
      botName: botName ?? this.botName,
      delegationId: delegationId ?? this.delegationId,
      targetBotId: targetBotId ?? this.targetBotId,
      targetBotName: targetBotName ?? this.targetBotName,
      mode: mode ?? this.mode,
      delegationStatus: delegationStatus ?? this.delegationStatus,
    );
  }

  factory ToolCallItem.fromJson(Map<String, dynamic> json) {
    return ToolCallItem(
      id: (json['id'] ?? json['tool_call_id'] ?? '').toString(),
      name: json['name']?.toString() ?? 'tool',
      arguments: json['arguments'],
      status: json['status']?.toString() ?? 'done',
      output: json['output'],
      error: json['error']?.toString(),
      truncated: json['truncated'] as bool? ?? false,
      outputFileId: json['output_file_id']?.toString(),
      approvalId: json['approval_id']?.toString(),
      expiresAt: json['expires_at']?.toString(),
      durationMs: (json['duration_ms'] as num?)?.toInt(),
      startedAt: json['started_at']?.toString(),
      finishedAt: json['finished_at']?.toString(),
      botId: json['bot_id']?.toString(),
      botName: json['bot_name']?.toString(),
      delegationId: json['delegation_id']?.toString(),
      targetBotId: json['target_bot_id']?.toString(),
      targetBotName: json['target_bot_name']?.toString(),
      mode: json['mode']?.toString(),
      delegationStatus: json['delegation_status']?.toString(),
    );
  }
}

class MessageModel {
  const MessageModel({
    required this.id,
    required this.conversationId,
    required this.userId,
    required this.role,
    required this.content,
    required this.status,
    this.toolCalls = const [],
    this.providerId,
    this.modelId,
    this.senderBotId,
    this.senderBotName,
    this.teamRole,
    this.workflowId,
    this.workflowStepIndex,
    this.workflowStepTitle,
    this.usage,
    this.error,
    this.notice,
    required this.seq,
    this.files = const [],
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String conversationId;
  final String userId;
  final String role; // 'user' | 'assistant' | 'system' | 'tool'
  final String content;
  final String status; // pending | streaming | complete | stopped | error | awaiting_approval
  final List<ToolCallItem> toolCalls;
  final String? providerId;
  final String? modelId;
  final String? senderBotId;
  final String? senderBotName;
  final String? teamRole; // leader_plan | member | final_answer
  final String? workflowId;
  final int? workflowStepIndex; // 0-based
  final String? workflowStepTitle;
  final Map<String, dynamic>? usage;
  final String? error;
  final String? notice;
  final int seq;
  final List<FileRecordModel> files;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get isUser => role == 'user';
  bool get isFinalAnswer => !isUser && teamRole == 'final_answer';
  bool get isLeaderPlan => !isUser && teamRole == 'leader_plan';
  bool get isMemberContribution => !isUser && teamRole == 'member';
  bool get isAssistant => role == 'assistant';
  bool get isStreaming =>
      status == 'pending' || status == 'streaming' || status == 'awaiting_approval';

  MessageModel copyWith({
    String? id,
    String? content,
    String? status,
    List<ToolCallItem>? toolCalls,
    String? providerId,
    String? modelId,
    String? senderBotId,
    String? senderBotName,
    String? teamRole,
    String? workflowId,
    int? workflowStepIndex,
    String? workflowStepTitle,
    Map<String, dynamic>? usage,
    String? error,
    bool clearError = false,
    String? notice,
    int? seq,
    List<FileRecordModel>? files,
    DateTime? updatedAt,
  }) {
    return MessageModel(
      id: id ?? this.id,
      conversationId: conversationId,
      userId: userId,
      role: role,
      content: content ?? this.content,
      status: status ?? this.status,
      toolCalls: toolCalls ?? this.toolCalls,
      providerId: providerId ?? this.providerId,
      modelId: modelId ?? this.modelId,
      senderBotId: senderBotId ?? this.senderBotId,
      senderBotName: senderBotName ?? this.senderBotName,
      teamRole: teamRole ?? this.teamRole,
      workflowId: workflowId ?? this.workflowId,
      workflowStepIndex: workflowStepIndex ?? this.workflowStepIndex,
      workflowStepTitle: workflowStepTitle ?? this.workflowStepTitle,
      usage: usage ?? this.usage,
      error: clearError ? null : (error ?? this.error),
      notice: notice ?? this.notice,
      seq: seq ?? this.seq,
      files: files ?? this.files,
      createdAt: createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
    );
  }

  factory MessageModel.fromJson(Map<String, dynamic> json) {
    final rawTools = json['tool_calls'];
    final rawFiles = json['files'];
    return MessageModel(
      id: json['id']?.toString() ?? '',
      conversationId: json['conversation_id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      role: json['role']?.toString() ?? 'assistant',
      content: json['content']?.toString() ?? '',
      status: json['status']?.toString() ?? 'complete',
      toolCalls: rawTools is List
          ? rawTools
              .whereType<Map>()
              .map((m) => ToolCallItem.fromJson(Map<String, dynamic>.from(m)))
              .toList()
          : const [],
      providerId: json['provider_id']?.toString(),
      modelId: json['model_id']?.toString(),
      senderBotId: json['sender_bot_id']?.toString() ?? json['bot_id']?.toString(),
      senderBotName:
          json['sender_bot_name']?.toString() ?? json['bot_name']?.toString(),
      teamRole: json['team_role']?.toString(),
      workflowId: json['workflow_id']?.toString(),
      workflowStepIndex: (json['workflow_step_index'] as num?)?.toInt(),
      workflowStepTitle: json['workflow_step_title']?.toString(),
      usage: json['usage'] is Map
          ? Map<String, dynamic>.from(json['usage'] as Map)
          : null,
      error: json['error']?.toString(),
      notice: json['notice']?.toString(),
      seq: (json['seq'] as num?)?.toInt() ?? 0,
      files: rawFiles is List
          ? rawFiles
              .whereType<Map>()
              .map((m) => FileRecordModel.fromJson(Map<String, dynamic>.from(m)))
              .toList()
          : const [],
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}
