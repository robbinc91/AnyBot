import 'package:dio/dio.dart';

import '../api/api_error.dart';
import '../api/endpoints.dart';
import 'auth_models.dart';

class AuthRepository {
  AuthRepository(this._dio);

  final Dio _dio;

  Future<SetupStatus> getSetupStatus() async {
    try {
      final res = await _dio.get<Map<String, dynamic>>(
        ApiEndpoints.authSetupStatus,
        options: Options(extra: const {'skipAuth': true, 'skipRefresh': true}),
      );
      return SetupStatus.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<TokenResponse> setupAdmin({
    required String email,
    required String username,
    required String password,
    String timezone = 'UTC',
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.authSetup,
        data: {
          'email': email.trim(),
          'username': username.trim(),
          'password': password,
          'timezone': timezone,
        },
        options: Options(extra: const {'skipAuth': true, 'skipRefresh': true}),
      );
      return TokenResponse.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<TokenResponse> register({
    required String email,
    required String username,
    required String password,
    String timezone = 'UTC',
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.authRegister,
        data: {
          'email': email.trim(),
          'username': username.trim(),
          'password': password,
          'timezone': timezone,
        },
        options: Options(extra: const {'skipAuth': true, 'skipRefresh': true}),
      );
      return TokenResponse.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<TokenResponse> login({
    required String login,
    required String password,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.authLogin,
        data: {
          'login': login.trim(),
          'password': password,
        },
        options: Options(extra: const {'skipAuth': true, 'skipRefresh': true}),
      );
      return TokenResponse.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<UserModel> getMe() async {
    try {
      final res = await _dio.get<Map<String, dynamic>>(ApiEndpoints.authMe);
      return UserModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<TokenResponse> changePassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.authChangePassword,
        data: {
          'current_password': currentPassword,
          'new_password': newPassword,
        },
        options: Options(extra: const {'skipRefresh': true}),
      );
      return TokenResponse.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> logout({String? refreshToken}) async {
    try {
      await _dio.post<dynamic>(
        ApiEndpoints.authLogout,
        data: refreshToken != null
            ? {'refresh_token': refreshToken}
            : <String, dynamic>{},
        options: Options(
          extra: const {'skipAuth': true, 'skipRefresh': true},
          receiveTimeout: const Duration(seconds: 5),
          sendTimeout: const Duration(seconds: 5),
        ),
      );
    } catch (_) {
      // Logout revocation is best-effort.
    }
  }
}
