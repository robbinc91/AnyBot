import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_error.dart';
import '../../../core/api/endpoints.dart';
import '../../../core/auth/auth_models.dart';
import '../../../core/auth/auth_state.dart';
import '../models/admin_models.dart';

class AdminRepository {
  AdminRepository(this._dio);

  final Dio _dio;

  Future<List<UserModel>> listUsers() async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.adminUsers,
        queryParameters: {'limit': 200},
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => UserModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<UserModel> createUser({
    required String email,
    required String username,
    required String password,
    String role = 'user',
    String timezone = 'UTC',
    bool mustChangePassword = false,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.adminUsers,
        data: {
          'email': email.trim(),
          'username': username.trim(),
          'password': password,
          'role': role,
          'timezone': timezone.trim().isEmpty ? 'UTC' : timezone.trim(),
          'must_change_password': mustChangePassword,
        },
      );
      return UserModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<UserModel> updateUser(
    String userId, {
    bool? isActive,
    String? role,
    String? timezone,
  }) async {
    try {
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.adminUser(userId),
        data: {
          'is_active': ?isActive,
          'role': ?role,
          'timezone': ?timezone,
        },
      );
      return UserModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<UserModel> resetPassword(String userId, String newPassword) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.adminUserResetPassword(userId),
        data: {'new_password': newPassword},
      );
      return UserModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<AdminSettingsModel> getSettings() async {
    try {
      final res =
          await _dio.get<Map<String, dynamic>>(ApiEndpoints.adminSettings);
      return AdminSettingsModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<AdminSettingsModel> updateSettings(Map<String, dynamic> patch) async {
    try {
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.adminSettings,
        data: patch,
      );
      return AdminSettingsModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<AdminHealthModel> getHealth() async {
    try {
      final res =
          await _dio.get<Map<String, dynamic>>(ApiEndpoints.adminHealth);
      return AdminHealthModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

final adminRepositoryProvider = Provider<AdminRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return AdminRepository(ref.watch(apiDioProvider));
});
