import '../../chat/models/provider_info.dart';

const List<String> kProviderTypes = [
  'openai',
  'anthropic',
  'xai',
  'ollama',
  'openai-compatible',
];

class ProviderModel {
  const ProviderModel({
    required this.id,
    this.ownerUserId,
    required this.scope,
    required this.name,
    required this.type,
    this.baseUrl,
    this.hasApiKey = false,
    this.apiKeyHint,
    this.extraConfig = const {},
    this.isEnabled = true,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String? ownerUserId;
  final String scope; // 'personal' | 'server'
  final String name;
  final String type;
  final String? baseUrl;
  final bool hasApiKey;
  final String? apiKeyHint;
  final Map<String, dynamic> extraConfig;
  final bool isEnabled;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get isServerScope => scope == 'server';

  factory ProviderModel.fromJson(Map<String, dynamic> json) {
    return ProviderModel(
      id: json['id']?.toString() ?? '',
      ownerUserId: json['owner_user_id']?.toString(),
      scope: json['scope']?.toString() ?? 'personal',
      name: json['name']?.toString() ?? 'Provider',
      type: json['type']?.toString() ?? 'openai',
      baseUrl: json['base_url']?.toString(),
      hasApiKey: json['has_api_key'] as bool? ?? false,
      apiKeyHint: json['api_key_hint']?.toString(),
      extraConfig: json['extra_config'] is Map
          ? Map<String, dynamic>.from(json['extra_config'] as Map)
          : const {},
      isEnabled: json['is_enabled'] as bool? ?? true,
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}

class TestConnectionResult {
  const TestConnectionResult({
    required this.ok,
    this.models = const [],
    this.latencyMs,
    this.error,
    this.errorCode,
  });

  final bool ok;
  final List<ModelInfo> models;
  final int? latencyMs;
  final String? error;
  final String? errorCode;

  factory TestConnectionResult.fromJson(Map<String, dynamic> json) {
    final rawModels = json['models'];
    return TestConnectionResult(
      ok: json['ok'] as bool? ?? false,
      models: rawModels is List
          ? rawModels
              .whereType<Map>()
              .map((m) => ModelInfo.fromJson(Map<String, dynamic>.from(m)))
              .toList()
          : const [],
      latencyMs: (json['latency_ms'] as num?)?.toInt(),
      error: json['error']?.toString(),
      errorCode: json['error_code']?.toString(),
    );
  }
}
