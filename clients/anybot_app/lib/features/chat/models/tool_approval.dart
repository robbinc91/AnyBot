class ToolApprovalModel {
  const ToolApprovalModel({
    required this.id,
    required this.userId,
    required this.conversationId,
    required this.messageId,
    required this.toolCallId,
    required this.toolName,
    required this.arguments,
    required this.status,
    required this.expiresAt,
    this.resolvedAt,
    required this.createdAt,
    this.botId,
    this.botName,
  });

  final String id;
  final String userId;
  final String conversationId;
  final String messageId;
  final String toolCallId;
  final String toolName;
  final Map<String, dynamic> arguments;
  final String status; // 'pending' | 'approved' | 'denied' | 'expired'
  final DateTime expiresAt;
  final DateTime? resolvedAt;
  final DateTime createdAt;
  final String? botId;
  final String? botName;

  bool get isPending => status == 'pending';

  factory ToolApprovalModel.fromJson(Map<String, dynamic> json) {
    return ToolApprovalModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      conversationId: json['conversation_id']?.toString() ?? '',
      messageId: json['message_id']?.toString() ?? '',
      toolCallId: json['tool_call_id']?.toString() ?? '',
      toolName: json['tool_name']?.toString() ?? '',
      arguments: json['arguments'] is Map
          ? Map<String, dynamic>.from(json['arguments'] as Map)
          : const {},
      status: json['status']?.toString() ?? 'pending',
      expiresAt:
          DateTime.tryParse(json['expires_at']?.toString() ?? '') ?? DateTime.now(),
      resolvedAt: json['resolved_at'] != null
          ? DateTime.tryParse(json['resolved_at'].toString())
          : null,
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      botId: json['bot_id']?.toString(),
      botName: json['bot_name']?.toString(),
    );
  }
}
