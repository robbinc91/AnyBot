import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_error.dart';
import '../../../core/api/endpoints.dart';
import '../../../core/auth/auth_state.dart';
import '../../chat/models/bot.dart';

class BotsRepository {
  BotsRepository(this._dio);

  final Dio _dio;

  Future<List<BotModel>> listBots() async {
    try {
      final res = await _dio.get<List<dynamic>>(ApiEndpoints.bots);
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => BotModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<BotModel> createBot({
    required String name,
    String? description,
    String? avatarIcon,
    required String systemPrompt,
    String? providerId,
    String? modelId,
    double temperature = 0.7,
    required EnabledToolsModel enabledTools,
    required String executionPolicy,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.bots,
        data: {
          'name': name,
          if (description != null && description.trim().isNotEmpty)
            'description': description.trim(),
          if (avatarIcon != null && avatarIcon.trim().isNotEmpty)
            'avatar_icon': avatarIcon.trim(),
          'system_prompt': systemPrompt,
          'provider_id': providerId,
          'model_id': modelId,
          'temperature': temperature,
          'enabled_tools': {
            'memory': enabledTools.memory,
            'shell': enabledTools.shell,
            'web_search': enabledTools.webSearch,
            'mcp_server_ids': enabledTools.mcpServerIds,
          },
          'execution_policy': executionPolicy,
        },
      );
      return BotModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<BotModel> updateBot(
    String botId, {
    String? name,
    String? description,
    String? avatarIcon,
    String? systemPrompt,
    String? providerId,
    String? modelId,
    double? temperature,
    EnabledToolsModel? enabledTools,
    String? executionPolicy,
    bool clearDescription = false,
    bool clearProviderId = false,
    bool clearModelId = false,
  }) async {
    try {
      // Partial PATCH: only send fields that were explicitly provided. Omitted
      // nullable fields must NOT be sent as null, or the backend clears them
      // (BUG-M3-03). Use the clear* flags to explicitly reset a field to null.
      final data = <String, dynamic>{
        'name': ?name,
        if (description != null)
          'description': description
        else if (clearDescription)
          'description': null,
        'avatar_icon': ?avatarIcon,
        'system_prompt': ?systemPrompt,
        if (providerId != null)
          'provider_id': providerId
        else if (clearProviderId)
          'provider_id': null,
        if (modelId != null)
          'model_id': modelId
        else if (clearModelId)
          'model_id': null,
        'temperature': ?temperature,
        if (enabledTools != null)
          'enabled_tools': {
            'memory': enabledTools.memory,
            'shell': enabledTools.shell,
            'web_search': enabledTools.webSearch,
            'mcp_server_ids': enabledTools.mcpServerIds,
          },
        'execution_policy': ?executionPolicy,
      };
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.bot(botId),
        data: data,
      );
      return BotModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<BotModel> duplicateBot(String botId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.botDuplicate(botId),
      );
      return BotModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> deleteBot(
    String botId, {
    String conversations = 'archive', // 'archive' | 'delete'
  }) async {
    try {
      await _dio.delete<void>(
        ApiEndpoints.bot(botId),
        queryParameters: {'conversations': conversations},
      );
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

final botsRepositoryProvider = Provider<BotsRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return BotsRepository(ref.watch(apiDioProvider));
});
