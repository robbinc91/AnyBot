class RoutineModel {
  const RoutineModel({
    required this.id,
    required this.userId,
    required this.botId,
    required this.name,
    required this.prompt,
    required this.scheduleType,
    required this.scheduleExpr,
    required this.timezone,
    required this.deliveryMode,
    this.conversationId,
    this.isPaused = false,
    this.nextRunAt,
    this.lastRunAt,
    this.lastStatus,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String userId;
  final String botId;
  final String name;
  final String prompt;
  final String scheduleType; // 'cron' | 'interval' | 'once'
  final String scheduleExpr;
  final String timezone;
  final String deliveryMode; // 'dedicated' | 'existing'
  final String? conversationId;
  final bool isPaused;
  final DateTime? nextRunAt;
  final DateTime? lastRunAt;
  final String? lastStatus;
  final DateTime createdAt;
  final DateTime updatedAt;

  factory RoutineModel.fromJson(Map<String, dynamic> json) {
    return RoutineModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      botId: json['bot_id']?.toString() ?? '',
      name: json['name']?.toString() ?? 'Routine',
      prompt: json['prompt']?.toString() ?? '',
      scheduleType: json['schedule_type']?.toString() ?? 'cron',
      scheduleExpr: json['schedule_expr']?.toString() ?? '',
      timezone: json['timezone']?.toString() ?? 'UTC',
      deliveryMode: json['delivery_mode']?.toString() ?? 'dedicated',
      conversationId: json['conversation_id']?.toString(),
      isPaused: json['is_paused'] as bool? ?? false,
      nextRunAt: json['next_run_at'] != null
          ? DateTime.tryParse(json['next_run_at'].toString())
          : null,
      lastRunAt: json['last_run_at'] != null
          ? DateTime.tryParse(json['last_run_at'].toString())
          : null,
      lastStatus: json['last_status']?.toString(),
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}

class RoutineRunModel {
  const RoutineRunModel({
    required this.id,
    required this.routineId,
    this.conversationId,
    this.messageId,
    required this.status,
    required this.startedAt,
    this.finishedAt,
    this.durationMs,
    this.outputSummary,
    this.errorMessage,
  });

  final String id;
  final String routineId;
  final String? conversationId;
  final String? messageId;
  final String status; // 'running' | 'success' | 'failed' | 'skipped'
  final DateTime startedAt;
  final DateTime? finishedAt;
  final int? durationMs;
  final String? outputSummary;
  final String? errorMessage;

  factory RoutineRunModel.fromJson(Map<String, dynamic> json) {
    return RoutineRunModel(
      id: json['id']?.toString() ?? '',
      routineId: json['routine_id']?.toString() ?? '',
      conversationId: json['conversation_id']?.toString(),
      messageId: json['message_id']?.toString(),
      status: json['status']?.toString() ?? 'running',
      startedAt:
          DateTime.tryParse(json['started_at']?.toString() ?? '') ?? DateTime.now(),
      finishedAt: json['finished_at'] != null
          ? DateTime.tryParse(json['finished_at'].toString())
          : null,
      durationMs: (json['duration_ms'] as num?)?.toInt(),
      outputSummary: json['output_summary']?.toString(),
      errorMessage: json['error_message']?.toString(),
    );
  }
}
