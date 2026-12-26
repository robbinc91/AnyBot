class MemoryModel {
  const MemoryModel({
    required this.id,
    required this.userId,
    this.botId,
    required this.scope,
    required this.content,
    this.tags = const [],
    required this.source,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String userId;
  final String? botId;
  final String scope; // 'global' | 'bot'
  final String content;
  final List<String> tags;
  final String source; // 'tool' | 'manual'
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get isGlobal => scope == 'global';
  bool get isToolSource => source == 'tool';

  factory MemoryModel.fromJson(Map<String, dynamic> json) {
    final rawTags = json['tags'];
    return MemoryModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      botId: json['bot_id']?.toString(),
      scope: json['scope']?.toString() ?? 'global',
      content: json['content']?.toString() ?? '',
      tags: rawTags is List
          ? rawTags.map((e) => e.toString()).toList()
          : const [],
      source: json['source']?.toString() ?? 'manual',
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}
