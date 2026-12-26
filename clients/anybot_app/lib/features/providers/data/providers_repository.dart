import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_error.dart';
import '../../../core/api/endpoints.dart';
import '../../../core/auth/auth_state.dart';
import '../../chat/models/provider_info.dart';
import '../models/provider_models.dart';

class ProvidersRepository {
  ProvidersRepository(this._dio);

  final Dio _dio;

  Future<List<ProviderModel>> listProviders() async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.providers,
        queryParameters: {'limit': 200},
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => ProviderModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<ProviderModel> createProvider({
    required String name,
    required String type,
    String? baseUrl,
    String? apiKey,
    String scope = 'personal',
    bool isEnabled = true,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.providers,
        data: {
          'name': name,
          'type': type,
          if (baseUrl != null && baseUrl.trim().isNotEmpty)
            'base_url': baseUrl.trim(),
          if (apiKey != null && apiKey.trim().isNotEmpty)
            'api_key': apiKey.trim(),
          'scope': scope,
          'is_enabled': isEnabled,
        },
      );
      return ProviderModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  /// Omits blank api_key on PATCH so the existing encrypted key is preserved.
  Future<ProviderModel> updateProvider(
    String providerId, {
    String? name,
    String? baseUrl,
    String? apiKey,
    bool? isEnabled,
  }) async {
    try {
      final data = <String, dynamic>{
        'name': ?name,
        if (baseUrl != null)
          'base_url': baseUrl.trim().isEmpty ? null : baseUrl.trim(),
        if (apiKey != null && apiKey.trim().isNotEmpty)
          'api_key': apiKey.trim(),
        'is_enabled': ?isEnabled,
      };
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.provider(providerId),
        data: data,
      );
      return ProviderModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> deleteProvider(String providerId) async {
    try {
      await _dio.delete<void>(ApiEndpoints.provider(providerId));
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<TestConnectionResult> testSavedProvider(String providerId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.providerTest(providerId),
      );
      return TestConnectionResult.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<TestConnectionResult> testUnsavedProvider({
    required String type,
    String? baseUrl,
    String? apiKey,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.providerTestUnsaved,
        data: {
          'type': type,
          if (baseUrl != null && baseUrl.trim().isNotEmpty)
            'base_url': baseUrl.trim(),
          if (apiKey != null && apiKey.trim().isNotEmpty)
            'api_key': apiKey.trim(),
        },
      );
      return TestConnectionResult.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<ModelInfo>> listModels(String providerId) async {
    try {
      final res =
          await _dio.get<List<dynamic>>(ApiEndpoints.providerModels(providerId));
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => ModelInfo.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

final providersRepositoryProvider = Provider<ProvidersRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return ProvidersRepository(ref.watch(apiDioProvider));
});
