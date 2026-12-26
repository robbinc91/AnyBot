class FileRecordModel {
  const FileRecordModel({
    required this.id,
    required this.userId,
    this.conversationId,
    this.messageId,
    this.botId,
    required this.originalName,
    this.sanitizedName,
    required this.mimeType,
    required this.sizeBytes,
    required this.kind,
    required this.source,
    this.extractedText,
    this.sha256,
    required this.createdAt,
  });

  final String id;
  final String userId;
  final String? conversationId;
  final String? messageId;
  final String? botId;
  final String originalName;
  final String? sanitizedName;
  final String mimeType;
  final int sizeBytes;
  final String kind; // 'image' | 'document' | 'generated'
  final String source; // 'upload' | 'tool'
  final String? extractedText;
  final String? sha256;
  final DateTime createdAt;

  bool get isImage =>
      kind == 'image' ||
      mimeType.startsWith('image/png') ||
      mimeType.startsWith('image/jpeg') ||
      mimeType.startsWith('image/webp');

  String get displayName =>
      (sanitizedName != null && sanitizedName!.isNotEmpty)
          ? sanitizedName!
          : originalName;

  factory FileRecordModel.fromJson(Map<String, dynamic> json) {
    return FileRecordModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      conversationId: json['conversation_id']?.toString(),
      messageId: json['message_id']?.toString(),
      botId: json['bot_id']?.toString(),
      originalName: json['original_name']?.toString() ?? 'file',
      sanitizedName: json['sanitized_name']?.toString(),
      mimeType: json['mime_type']?.toString() ?? 'application/octet-stream',
      sizeBytes: (json['size_bytes'] as num?)?.toInt() ?? 0,
      kind: json['kind']?.toString() ?? 'document',
      source: json['source']?.toString() ?? 'upload',
      extractedText: json['extracted_text']?.toString(),
      sha256: json['sha256']?.toString(),
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}
