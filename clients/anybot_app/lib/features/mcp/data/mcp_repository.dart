import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_error.dart';
import '../../../core/api/endpoints.dart';
import '../../../core/auth/auth_state.dart';
import '../models/mcp_model.dart';

class McpRepository {
  McpRepository(this._dio);

  final Dio _dio;

  Future<List<McpServerModel>> listServers() async {
    try {
      final res = await _dio.get<List<dynamic>>(ApiEndpoints.mcpServers);
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => McpServerModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<McpServerModel> createServer({
    required String name,
    required String transport,
    String scope = 'personal',
    String? url,
    String? command,
    List<String> args = const [],
    Map<String, String>? headers,
    Map<String, String>? env,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.mcpServers,
        data: {
          'name': name,
          'transport': transport,
          'scope': scope,
          if (transport != 'stdio' && url != null && url.trim().isNotEmpty)
            'url': url.trim(),
          if (transport == 'stdio' &&
              command != null &&
              command.trim().isNotEmpty)
            'command': command.trim(),
          if (transport == 'stdio') 'args': args,
          if (headers != null && headers.isNotEmpty) 'headers': headers,
          if (env != null && env.isNotEmpty) 'env': env,
        },
      );
      return McpServerModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  /// Omits empty headers/env maps on PATCH so existing encrypted secrets stay intact.
  Future<McpServerModel> updateServer(
    String serverId, {
    String? name,
    String? transport,
    String? scope,
    String? url,
    String? command,
    List<String>? args,
    Map<String, String>? headers,
    Map<String, String>? env,
  }) async {
    try {
      final data = <String, dynamic>{
        'name': ?name,
        'transport': ?transport,
        'scope': ?scope,
        if (transport != 'stdio' && url != null) 'url': url.trim(),
        if (transport == 'stdio' && command != null) 'command': command.trim(),
        if (transport == 'stdio' && args != null) 'args': args,
        if (headers != null && headers.isNotEmpty) 'headers': headers,
        if (env != null && env.isNotEmpty) 'env': env,
      };
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.mcpServer(serverId),
        data: data,
      );
      return McpServerModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> deleteServer(String serverId) async {
    try {
      await _dio.delete<void>(ApiEndpoints.mcpServer(serverId));
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<McpServerModel> refreshServer(String serverId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.mcpServerRefresh(serverId),
      );
      return McpServerModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<McpToolModel>> listTools(String serverId) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.mcpServerTools(serverId),
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => McpToolModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

final mcpRepositoryProvider = Provider<McpRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return McpRepository(ref.watch(apiDioProvider));
});
