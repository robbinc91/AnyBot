class ConversationModel {
  const ConversationModel({
    required this.id,
    required this.userId,
    this.botId,
    required this.title,
    this.providerIdOverride,
    this.modelIdOverride,
    this.isArchived = false,
    this.kind = 'chat',
    this.lastMessageAt,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String userId;
  final String? botId;
  final String title;
  final String? providerIdOverride;
  final String? modelIdOverride;
  final bool isArchived;
  final String kind;
  final DateTime? lastMessageAt;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get hasOverride =>
      (providerIdOverride != null && providerIdOverride!.isNotEmpty) ||
      (modelIdOverride != null && modelIdOverride!.isNotEmpty);

  ConversationModel copyWith({
    String? title,
    String? providerIdOverride,
    bool clearProviderOverride = false,
    String? modelIdOverride,
    bool clearModelOverride = false,
    bool? isArchived,
    DateTime? lastMessageAt,
    DateTime? updatedAt,
  }) {
    return ConversationModel(
      id: id,
      userId: userId,
      botId: botId,
      title: title ?? this.title,
      providerIdOverride: clearProviderOverride
          ? null
          : (providerIdOverride ?? this.providerIdOverride),
      modelIdOverride:
          clearModelOverride ? null : (modelIdOverride ?? this.modelIdOverride),
      isArchived: isArchived ?? this.isArchived,
      kind: kind,
      lastMessageAt: lastMessageAt ?? this.lastMessageAt,
      createdAt: createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
    );
  }

  factory ConversationModel.fromJson(Map<String, dynamic> json) {
    return ConversationModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      botId: json['bot_id']?.toString(),
      title: json['title']?.toString() ?? 'New conversation',
      providerIdOverride: json['provider_id_override']?.toString(),
      modelIdOverride: json['model_id_override']?.toString(),
      isArchived: json['is_archived'] as bool? ?? false,
      kind: json['kind']?.toString() ?? 'chat',
      lastMessageAt: json['last_message_at'] != null
          ? DateTime.tryParse(json['last_message_at'].toString())
          : null,
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}
