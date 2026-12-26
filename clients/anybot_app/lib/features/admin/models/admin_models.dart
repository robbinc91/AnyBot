const List<String> kWebSearchBackends = [
  'none',
  'searxng',
  'brave',
  'tavily',
  'serper',
];

class AdminSettingsModel {
  const AdminSettingsModel({
    this.allowRegistration = false,
    this.maxUploadBytes = 26214400,
    this.allowUserLocalProviders = false,
    this.defaultProviderId,
    this.defaultModelId,
    this.webSearchBackend = 'searxng',
    this.webSearchBaseUrl = '',
    this.webSearchApiKeyHint,
    this.webSearchApiKeyConfigured = false,
    this.sandboxCpuLimit = 1.0,
    this.sandboxMemoryMb = 512,
    this.sandboxTimeoutSeconds = 60,
    this.memoryInjectionBudget = 4000,
    this.approvalTimeoutSeconds = 300,
  });

  final bool allowRegistration;
  final int maxUploadBytes;
  final bool allowUserLocalProviders;
  final String? defaultProviderId;
  final String? defaultModelId;
  final String webSearchBackend;
  final String webSearchBaseUrl;
  final String? webSearchApiKeyHint;
  final bool webSearchApiKeyConfigured;
  final double sandboxCpuLimit;
  final int sandboxMemoryMb;
  final int sandboxTimeoutSeconds;
  final int memoryInjectionBudget;
  final int approvalTimeoutSeconds;

  factory AdminSettingsModel.fromJson(Map<String, dynamic> json) {
    return AdminSettingsModel(
      allowRegistration: json['allow_registration'] as bool? ?? false,
      maxUploadBytes: (json['max_upload_bytes'] as num?)?.toInt() ?? 26214400,
      allowUserLocalProviders:
          json['allow_user_local_providers'] as bool? ?? false,
      defaultProviderId: json['default_provider_id']?.toString(),
      defaultModelId: json['default_model_id']?.toString(),
      webSearchBackend: json['web_search_backend']?.toString() ?? 'searxng',
      webSearchBaseUrl: json['web_search_base_url']?.toString() ?? '',
      webSearchApiKeyHint: json['web_search_api_key_hint']?.toString(),
      webSearchApiKeyConfigured:
          json['web_search_api_key_configured'] as bool? ?? false,
      sandboxCpuLimit: (json['sandbox_cpu_limit'] as num?)?.toDouble() ?? 1.0,
      sandboxMemoryMb: (json['sandbox_memory_mb'] as num?)?.toInt() ?? 512,
      sandboxTimeoutSeconds:
          (json['sandbox_timeout_seconds'] as num?)?.toInt() ?? 60,
      memoryInjectionBudget:
          (json['memory_injection_budget'] as num?)?.toInt() ?? 4000,
      approvalTimeoutSeconds:
          (json['approval_timeout_seconds'] as num?)?.toInt() ?? 300,
    );
  }
}

class AdminHealthModel {
  const AdminHealthModel({
    required this.status,
    required this.db,
    required this.redis,
    required this.version,
    this.usersCount = 0,
    this.activeUsersCount = 0,
    this.providersCount = 0,
    this.botsCount = 0,
    this.conversationsCount = 0,
  });

  final String status; // 'ok' | 'degraded'
  final String db;
  final String redis;
  final String version;
  final int usersCount;
  final int activeUsersCount;
  final int providersCount;
  final int botsCount;
  final int conversationsCount;

  bool get isHealthy => status == 'ok';

  factory AdminHealthModel.fromJson(Map<String, dynamic> json) {
    return AdminHealthModel(
      status: json['status']?.toString() ?? 'unknown',
      db: json['db']?.toString() ?? 'unknown',
      redis: json['redis']?.toString() ?? 'unknown',
      version: json['version']?.toString() ?? 'unknown',
      usersCount: (json['users_count'] as num?)?.toInt() ?? 0,
      activeUsersCount: (json['active_users_count'] as num?)?.toInt() ?? 0,
      providersCount: (json['providers_count'] as num?)?.toInt() ?? 0,
      botsCount: (json['bots_count'] as num?)?.toInt() ?? 0,
      conversationsCount: (json['conversations_count'] as num?)?.toInt() ?? 0,
    );
  }
}
