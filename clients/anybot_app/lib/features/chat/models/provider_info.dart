class ProviderSummary {
  const ProviderSummary({
    required this.id,
    required this.scope,
    required this.name,
    required this.type,
    this.baseUrl,
    this.hasApiKey = false,
    this.apiKeyHint,
    this.isEnabled = true,
  });

  final String id;
  final String scope;
  final String name;
  final String type;
  final String? baseUrl;
  final bool hasApiKey;
  final String? apiKeyHint;
  final bool isEnabled;

  factory ProviderSummary.fromJson(Map<String, dynamic> json) {
    return ProviderSummary(
      id: json['id']?.toString() ?? '',
      scope: json['scope']?.toString() ?? 'personal',
      name: json['name']?.toString() ?? 'Provider',
      type: json['type']?.toString() ?? 'openai',
      baseUrl: json['base_url']?.toString(),
      hasApiKey: json['has_api_key'] as bool? ?? false,
      apiKeyHint: json['api_key_hint']?.toString(),
      isEnabled: json['is_enabled'] as bool? ?? true,
    );
  }
}

class ModelInfo {
  const ModelInfo({
    required this.id,
    required this.name,
    this.supportsVision = false,
  });

  final String id;
  final String name;
  final bool supportsVision;

  factory ModelInfo.fromJson(Map<String, dynamic> json) {
    final id = json['id']?.toString() ?? '';
    return ModelInfo(
      id: id,
      name: json['name']?.toString() ?? id,
      supportsVision: json['supports_vision'] as bool? ?? false,
    );
  }
}
