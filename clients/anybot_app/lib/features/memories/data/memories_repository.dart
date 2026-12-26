import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_error.dart';
import '../../../core/api/endpoints.dart';
import '../../../core/auth/auth_state.dart';
import '../models/memory_model.dart';

class MemoriesRepository {
  MemoriesRepository(this._dio);

  final Dio _dio;

  Future<List<MemoryModel>> listMemories({
    String? scope,
    String? botId,
    String? query,
    int limit = 100,
  }) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.memories,
        queryParameters: {
          'limit': limit,
          if (scope != null && scope != 'all') 'scope': scope,
          if (botId != null && botId.isNotEmpty) 'bot_id': botId,
          if (query != null && query.trim().isNotEmpty) 'q': query.trim(),
        },
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => MemoryModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<MemoryModel> createMemory({
    required String content,
    required String scope,
    String? botId,
    List<String> tags = const [],
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.memories,
        data: {
          'content': content,
          'scope': scope,
          'bot_id': scope == 'bot' ? botId : null,
          'tags': tags,
        },
      );
      return MemoryModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<MemoryModel> updateMemory(
    String memoryId, {
    String? content,
    String? scope,
    String? botId,
    List<String>? tags,
  }) async {
    try {
      final data = <String, dynamic>{
        'content': ?content,
        'scope': ?scope,
        if (scope != null) 'bot_id': scope == 'bot' ? botId : null,
        'tags': ?tags,
      };
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.memory(memoryId),
        data: data,
      );
      return MemoryModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> deleteMemory(String memoryId) async {
    try {
      await _dio.delete<void>(ApiEndpoints.memory(memoryId));
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

final memoriesRepositoryProvider = Provider<MemoriesRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return MemoriesRepository(ref.watch(apiDioProvider));
});
