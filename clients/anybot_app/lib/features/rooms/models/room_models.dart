// Data models for Milestone 4 Multi-Bot Collaboration (§16.1–16.4).

/// 'sync' | 'async'
typedef DelegationMode = String;

/// 'queued' | 'running' | 'completed' | 'failed' | 'timed_out' | 'cancelled'
typedef DelegationStatus = String;

/// 'round_robin' | 'coordinator'
typedef RoomRoutingMode = String;

/// 'completed' | 'stopped' | 'partial_error' | 'failed'
typedef RoomRunEndStatus = String;

class DelegationRecordModel {
  const DelegationRecordModel({
    required this.id,
    this.userId,
    this.parentConversationId,
    this.parentMessageId,
    this.callerBotId,
    this.callerBotName,
    this.targetBotId,
    this.targetBotName,
    this.targetConversationId,
    this.depth = 1,
    this.mode = 'sync',
    this.task = '',
    this.context,
    this.status = 'running',
    this.responseText,
    this.error,
    this.durationMs,
    required this.createdAt,
    this.completedAt,
  });

  final String id;
  final String? userId;
  final String? parentConversationId;
  final String? parentMessageId;
  final String? callerBotId;
  final String? callerBotName;
  final String? targetBotId;
  final String? targetBotName;
  final String? targetConversationId;
  final int depth;
  final DelegationMode mode;
  final String task;
  final String? context;
  final DelegationStatus status;
  final String? responseText;
  final String? error;
  final int? durationMs;
  final DateTime createdAt;
  final DateTime? completedAt;

  DelegationRecordModel copyWith({
    String? callerBotId,
    String? callerBotName,
    String? targetBotId,
    String? targetBotName,
    String? targetConversationId,
    String? mode,
    String? status,
    String? responseText,
    String? error,
    int? durationMs,
    DateTime? completedAt,
  }) {
    return DelegationRecordModel(
      id: id,
      userId: userId,
      parentConversationId: parentConversationId,
      parentMessageId: parentMessageId,
      callerBotId: callerBotId ?? this.callerBotId,
      callerBotName: callerBotName ?? this.callerBotName,
      targetBotId: targetBotId ?? this.targetBotId,
      targetBotName: targetBotName ?? this.targetBotName,
      targetConversationId: targetConversationId ?? this.targetConversationId,
      depth: depth,
      mode: mode ?? this.mode,
      task: task,
      context: context,
      status: status ?? this.status,
      responseText: responseText ?? this.responseText,
      error: error ?? this.error,
      durationMs: durationMs ?? this.durationMs,
      createdAt: createdAt,
      completedAt: completedAt ?? this.completedAt,
    );
  }

  factory DelegationRecordModel.fromJson(Map<String, dynamic> json) {
    return DelegationRecordModel(
      id: json['id']?.toString() ?? json['delegation_id']?.toString() ?? '',
      userId: json['user_id']?.toString(),
      parentConversationId: json['parent_conversation_id']?.toString(),
      parentMessageId: json['parent_message_id']?.toString(),
      callerBotId: json['caller_bot_id']?.toString(),
      callerBotName: json['caller_bot_name']?.toString(),
      targetBotId: json['target_bot_id']?.toString(),
      targetBotName: json['target_bot_name']?.toString(),
      targetConversationId: json['target_conversation_id']?.toString(),
      depth: (json['depth'] as num?)?.toInt() ?? 1,
      mode: json['mode']?.toString() == 'async' ? 'async' : 'sync',
      task: json['task']?.toString() ?? '',
      context: json['context']?.toString(),
      status: json['status']?.toString() ?? 'running',
      responseText: json['response_text']?.toString(),
      error: json['error']?.toString(),
      durationMs: (json['duration_ms'] as num?)?.toInt(),
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ??
              DateTime.now(),
      completedAt: json['completed_at'] != null
          ? DateTime.tryParse(json['completed_at'].toString())
          : null,
    );
  }
}

class RoomParticipantModel {
  const RoomParticipantModel({
    this.id,
    required this.botId,
    required this.position,
    this.name,
    this.botName,
    this.avatarIcon,
    this.description,
    this.createdAt,
  });

  final String? id;
  final String botId;
  final int position;
  final String? name;
  final String? botName;
  final String? avatarIcon;
  final String? description;
  final DateTime? createdAt;

  String get displayName =>
      (botName != null && botName!.trim().isNotEmpty)
          ? botName!
          : (name != null && name!.trim().isNotEmpty ? name! : 'Bot');

  factory RoomParticipantModel.fromJson(Map<String, dynamic> json) {
    return RoomParticipantModel(
      id: json['id']?.toString(),
      botId: json['bot_id']?.toString() ?? '',
      position: (json['position'] as num?)?.toInt() ?? 0,
      name: json['name']?.toString(),
      botName: json['bot_name']?.toString(),
      avatarIcon: json['avatar_icon']?.toString(),
      description: json['description']?.toString(),
      createdAt: json['created_at'] != null
          ? DateTime.tryParse(json['created_at'].toString())
          : null,
    );
  }
}

class RoomModel {
  const RoomModel({
    required this.id,
    required this.userId,
    required this.title,
    this.kind = 'room',
    this.roomInstructions,
    this.routingMode = 'leader',
    this.leaderBotId,
    this.coordinatorBotId,
    this.maxBotTurns = 5,
    this.workflowMaxTurns = 20,
    this.defaultWorkflowId,
    this.participants = const [],
    this.isArchived = false,
    this.lastMessageAt,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String userId;
  final String title;
  final String kind;
  final String? roomInstructions;
  final RoomRoutingMode routingMode;
  final String? leaderBotId;
  final String? coordinatorBotId;
  final int maxBotTurns;
  final int workflowMaxTurns;
  final String? defaultWorkflowId;
  final List<RoomParticipantModel> participants;
  final bool isArchived;
  final DateTime? lastMessageAt;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get hasEnoughParticipants => participants.length >= 2;

  /// Effective leader bot ID (§17.3): leader_bot_id -> coordinator_bot_id -> lowest-position participant.
  String? get effectiveLeaderBotId {
    if (leaderBotId != null && leaderBotId!.isNotEmpty) return leaderBotId;
    if (coordinatorBotId != null && coordinatorBotId!.isNotEmpty) {
      return coordinatorBotId;
    }
    if (participants.isEmpty) return null;
    final sorted = List<RoomParticipantModel>.from(participants)
      ..sort((a, b) => a.position.compareTo(b.position));
    return sorted.first.botId;
  }

  RoomModel copyWith({
    String? title,
    String? roomInstructions,
    bool clearInstructions = false,
    RoomRoutingMode? routingMode,
    String? leaderBotId,
    bool clearLeader = false,
    String? coordinatorBotId,
    bool clearCoordinator = false,
    int? maxBotTurns,
    int? workflowMaxTurns,
    String? defaultWorkflowId,
    bool clearDefaultWorkflow = false,
    List<RoomParticipantModel>? participants,
    bool? isArchived,
    DateTime? lastMessageAt,
    DateTime? updatedAt,
  }) {
    return RoomModel(
      id: id,
      userId: userId,
      title: title ?? this.title,
      kind: kind,
      roomInstructions: clearInstructions
          ? null
          : (roomInstructions ?? this.roomInstructions),
      routingMode: routingMode ?? this.routingMode,
      leaderBotId: clearLeader ? null : (leaderBotId ?? this.leaderBotId),
      coordinatorBotId: clearCoordinator
          ? null
          : (coordinatorBotId ?? this.coordinatorBotId),
      maxBotTurns: maxBotTurns ?? this.maxBotTurns,
      workflowMaxTurns: workflowMaxTurns ?? this.workflowMaxTurns,
      defaultWorkflowId: clearDefaultWorkflow
          ? null
          : (defaultWorkflowId ?? this.defaultWorkflowId),
      participants: participants ?? this.participants,
      isArchived: isArchived ?? this.isArchived,
      lastMessageAt: lastMessageAt ?? this.lastMessageAt,
      createdAt: createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
    );
  }

  factory RoomModel.fromJson(Map<String, dynamic> json) {
    final rawParticipants = json['participants'];
    final list = rawParticipants is List
        ? rawParticipants
            .whereType<Map>()
            .map((m) =>
                RoomParticipantModel.fromJson(Map<String, dynamic>.from(m)))
            .toList()
        : <RoomParticipantModel>[];
    list.sort((a, b) => a.position.compareTo(b.position));

    return RoomModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      title: json['title']?.toString() ?? 'Room',
      kind: json['kind']?.toString() ?? 'room',
      roomInstructions: json['room_instructions']?.toString(),
      routingMode: switch (json['routing_mode']?.toString()) {
        'coordinator' => 'coordinator',
        'round_robin' => 'round_robin',
        _ => 'leader',
      },
      leaderBotId: json['leader_bot_id']?.toString(),
      coordinatorBotId: json['coordinator_bot_id']?.toString(),
      maxBotTurns: (json['max_bot_turns'] as num?)?.toInt() ?? 5,
      workflowMaxTurns: (json['workflow_max_turns'] as num?)?.toInt() ?? 20,
      defaultWorkflowId: json['default_workflow_id']?.toString(),
      participants: list,
      isArchived: json['is_archived'] as bool? ?? false,
      lastMessageAt: json['last_message_at'] != null
          ? DateTime.tryParse(json['last_message_at'].toString())
          : null,
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ??
              DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ??
              DateTime.now(),
    );
  }
}

/// Response from POST /api/v1/rooms/{room_id}/stop (§16.4 #9).
/// [activeMessageId] is nullable when stopping between turns or with no active run.
class StopRoomResponseModel {
  const StopRoomResponseModel({
    required this.stopped,
    required this.roomId,
    this.activeMessageId,
  });

  final bool stopped;
  final String roomId;
  final String? activeMessageId;

  factory StopRoomResponseModel.fromJson(Map<String, dynamic> json) {
    return StopRoomResponseModel(
      stopped: json['stopped'] as bool? ?? true,
      roomId: json['room_id']?.toString() ?? '',
      activeMessageId: json['active_message_id']?.toString(),
    );
  }
}

class ActiveTurnInfo {
  const ActiveTurnInfo({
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

typedef WorkflowStepMode = String; // 'sequential' | 'parallel'

class WorkflowStepModel {
  const WorkflowStepModel({
    required this.id,
    required this.title,
    required this.botIds,
    this.instructions = '',
    this.mode = 'sequential',
  });

  final String id;
  final String title;
  final List<String> botIds;
  final String instructions;
  final WorkflowStepMode mode;

  WorkflowStepModel copyWith({
    String? id,
    String? title,
    List<String>? botIds,
    String? instructions,
    WorkflowStepMode? mode,
  }) {
    return WorkflowStepModel(
      id: id ?? this.id,
      title: title ?? this.title,
      botIds: botIds ?? this.botIds,
      instructions: instructions ?? this.instructions,
      mode: mode ?? this.mode,
    );
  }

  Map<String, dynamic> toJson() => {
        'id': id,
        'title': title,
        'bot_ids': botIds,
        'instructions': instructions,
        'mode': mode,
      };

  factory WorkflowStepModel.fromJson(Map<String, dynamic> json) {
    final rawBots = json['bot_ids'];
    return WorkflowStepModel(
      id: json['id']?.toString() ?? '',
      title: json['title']?.toString() ?? '',
      botIds: rawBots is List
          ? rawBots.map((e) => e.toString()).toList()
          : const [],
      instructions: json['instructions']?.toString() ?? '',
      mode: json['mode']?.toString() == 'parallel' ? 'parallel' : 'sequential',
    );
  }
}

class WorkflowModel {
  const WorkflowModel({
    required this.id,
    required this.userId,
    required this.roomId,
    required this.name,
    this.description = '',
    this.rules = '',
    this.isDefault = false,
    this.steps = const [],
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String userId;
  final String roomId;
  final String name;
  final String description;
  final String rules;
  final bool isDefault;
  final List<WorkflowStepModel> steps;
  final DateTime createdAt;
  final DateTime updatedAt;

  WorkflowModel copyWith({
    String? name,
    String? description,
    String? rules,
    bool? isDefault,
    List<WorkflowStepModel>? steps,
    DateTime? updatedAt,
  }) {
    return WorkflowModel(
      id: id,
      userId: userId,
      roomId: roomId,
      name: name ?? this.name,
      description: description ?? this.description,
      rules: rules ?? this.rules,
      isDefault: isDefault ?? this.isDefault,
      steps: steps ?? this.steps,
      createdAt: createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
    );
  }

  factory WorkflowModel.fromJson(Map<String, dynamic> json) {
    final rawSteps = json['steps'];
    return WorkflowModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      roomId: json['room_id']?.toString() ?? '',
      name: json['name']?.toString() ?? 'Workflow',
      description: json['description']?.toString() ?? '',
      rules: json['rules']?.toString() ?? '',
      isDefault: json['is_default'] as bool? ?? false,
      steps: rawSteps is List
          ? rawSteps
              .whereType<Map>()
              .map((m) =>
                  WorkflowStepModel.fromJson(Map<String, dynamic>.from(m)))
              .toList()
          : const [],
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ??
              DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ??
              DateTime.now(),
    );
  }
}

class ActiveWorkflowStepState {
  const ActiveWorkflowStepState({
    required this.stepIndex,
    required this.stepTitle,
    required this.mode,
    required this.botIds,
    required this.status,
  });

  final int stepIndex; // 0-based
  final String stepTitle;
  final WorkflowStepMode mode;
  final List<String> botIds;
  final String status; // running | completed | skipped | failed | stopped

  ActiveWorkflowStepState copyWith({
    String? stepTitle,
    WorkflowStepMode? mode,
    List<String>? botIds,
    String? status,
  }) {
    return ActiveWorkflowStepState(
      stepIndex: stepIndex,
      stepTitle: stepTitle ?? this.stepTitle,
      mode: mode ?? this.mode,
      botIds: botIds ?? this.botIds,
      status: status ?? this.status,
    );
  }
}

class ActiveWorkflowState {
  const ActiveWorkflowState({
    required this.workflowId,
    required this.workflowName,
    required this.totalSteps,
    this.steps = const [],
    this.finished = false,
  });

  final String workflowId;
  final String workflowName;
  final int totalSteps;
  final List<ActiveWorkflowStepState> steps;
  final bool finished;

  ActiveWorkflowState copyWith({
    String? workflowName,
    int? totalSteps,
    List<ActiveWorkflowStepState>? steps,
    bool? finished,
  }) {
    return ActiveWorkflowState(
      workflowId: workflowId,
      workflowName: workflowName ?? this.workflowName,
      totalSteps: totalSteps ?? this.totalSteps,
      steps: steps ?? this.steps,
      finished: finished ?? this.finished,
    );
  }
}
