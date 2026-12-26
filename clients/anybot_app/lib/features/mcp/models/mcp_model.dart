class McpServerModel {
  const McpServerModel({
    required this.id,
    this.userId,
    required this.scope,
    required this.name,
    required this.transport,
    this.url,
    this.command,
    this.args = const [],
    this.hasHeaders = false,
    this.hasEnv = false,
    this.healthStatus = 'unknown',
    this.lastError,
    this.toolCount = 0,
    this.lastRefreshedAt,
    required this.createdAt,
    required this.updatedAt,
  });

  final String id;
  final String? userId;
  final String scope; // 'personal' | 'server'
  final String name;
  final String transport; // 'streamable-http' | 'sse' | 'stdio'
  final String? url;
  final String? command;
  final List<String> args;
  final bool hasHeaders;
  final bool hasEnv;
  final String healthStatus;
  final String? lastError;
  final int toolCount;
  final DateTime? lastRefreshedAt;
  final DateTime createdAt;
  final DateTime updatedAt;

  bool get isServerScope => scope == 'server';
  bool get isStdio => transport == 'stdio';

  factory McpServerModel.fromJson(Map<String, dynamic> json) {
    final rawArgs = json['args'];
    return McpServerModel(
      id: json['id']?.toString() ?? '',
      userId: json['user_id']?.toString(),
      scope: json['scope']?.toString() ?? 'personal',
      name: json['name']?.toString() ?? 'MCP Server',
      transport: json['transport']?.toString() ?? 'streamable-http',
      url: json['url']?.toString(),
      command: json['command']?.toString(),
      args: rawArgs is List
          ? rawArgs.map((e) => e.toString()).toList()
          : const [],
      hasHeaders: json['has_headers'] as bool? ?? false,
      hasEnv: json['has_env'] as bool? ?? false,
      healthStatus: json['health_status']?.toString() ?? 'unknown',
      lastError: json['last_error']?.toString(),
      toolCount: (json['tool_count'] as num?)?.toInt() ?? 0,
      lastRefreshedAt: json['last_refreshed_at'] != null
          ? DateTime.tryParse(json['last_refreshed_at'].toString())
          : null,
      createdAt:
          DateTime.tryParse(json['created_at']?.toString() ?? '') ?? DateTime.now(),
      updatedAt:
          DateTime.tryParse(json['updated_at']?.toString() ?? '') ?? DateTime.now(),
    );
  }
}

class McpToolModel {
  const McpToolModel({
    required this.name,
    required this.namespacedName,
    this.description,
    this.inputSchema,
  });

  final String name;
  final String namespacedName;
  final String? description;
  final Map<String, dynamic>? inputSchema;

  factory McpToolModel.fromJson(Map<String, dynamic> json) {
    return McpToolModel(
      name: json['name']?.toString() ?? '',
      namespacedName: json['namespaced_name']?.toString() ??
          json['name']?.toString() ??
          '',
      description: json['description']?.toString(),
      inputSchema: json['input_schema'] is Map
          ? Map<String, dynamic>.from(json['input_schema'] as Map)
          : null,
    );
  }
}
