class EnabledToolsModel {
  const EnabledToolsModel({
    this.memory = false,
    this.shell = false,
    this.webSearch = false,
    this.mcpServerIds = const [],
    this.delegation = false,
    this.delegationAllowedBotIds = const [],
  });

  final bool memory;
  final bool shell;
  final bool webSearch;
  final List<String> mcpServerIds;
  final bool delegation;
  final List<String> delegationAllowedBotIds;

  EnabledToolsModel copyWith({
    bool? memory,
    bool? shell,
    bool? webSearch,
    List<String>? mcpServerIds,
    bool? delegation,
    List<String>? delegationAllowedBotIds,
  }) {
    return EnabledToolsModel(
      memory: memory ?? this.memory,
      shell: shell ?? this.shell,
      webSearch: webSearch ?? this.webSearch,
      mcpServerIds: mcpServerIds ?? this.mcpServerIds,
      delegation: delegation ?? this.delegation,
      delegationAllowedBotIds:
          delegationAllowedBotIds ?? this.delegationAllowedBotIds,
    );
  }

  Map<String, dynamic> toJson() => {
        'memory': memory,
        'shell': shell,
        'web_search': webSearch,
        'mcp_server_ids': mcpServerIds,
        'delegation': delegation,
        'delegation_allowed_bot_ids': delegationAllowedBotIds,
      };

  factory EnabledToolsModel.fromJson(Map<String, dynamic> json) {
    final ids = json['mcp_server_ids'];
    final allowedBots = json['delegation_allowed_bot_ids'];
    return EnabledToolsModel(
      memory: json['memory'] as bool? ?? false,
      shell: json['shell'] as bool? ?? false,
      webSearch: json['web_search'] as bool? ?? false,
      mcpServerIds:
          ids is List ? ids.map((e) => e.toString()).toList() : const [],
      delegation: json['delegation'] as bool? ?? false,
      delegationAllowedBotIds: allowedBots is List
          ? allowedBots.map((e) => e.toString()).toList()
          : const [],
    );
  }
}

class BotModel {
  const BotModel({
    required this.id,
    required this.userId,
    required this.name,
    this.description,
    this.avatarIcon,
    required this.systemPrompt,
    this.providerId,
    this.modelId,
    this.temperature = 0.7,
    this.enabledTools = const EnabledToolsModel(),
    this.executionPolicy = 'safe_reads_auto',
    this.isDefault = false,
  });

  final String id;
  final String userId;
  final String name;
  final String? description;
  final String? avatarIcon;
  final String systemPrompt;
  final String? providerId;
  final String? modelId;
  final double temperature;
  final EnabledToolsModel enabledTools;
  final String executionPolicy;
  final bool isDefault;

  factory BotModel.fromJson(Map<String, dynamic> json) {
    return BotModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString() ?? '',
      name: json['name']?.toString() ?? 'Bot',
      description: json['description']?.toString(),
      avatarIcon: json['avatar_icon']?.toString(),
      systemPrompt: json['system_prompt']?.toString() ?? '',
      providerId: json['provider_id']?.toString(),
      modelId: json['model_id']?.toString(),
      temperature: (json['temperature'] as num?)?.toDouble() ?? 0.7,
      enabledTools: json['enabled_tools'] is Map
          ? EnabledToolsModel.fromJson(
              Map<String, dynamic>.from(json['enabled_tools'] as Map),
            )
          : const EnabledToolsModel(),
      executionPolicy: json['execution_policy']?.toString() ?? 'safe_reads_auto',
      isDefault: json['is_default'] as bool? ?? false,
    );
  }
}
