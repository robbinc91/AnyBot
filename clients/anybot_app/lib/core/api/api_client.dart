import 'dart:async';

import 'package:dio/dio.dart';

import '../storage/secure_token_store.dart';
import '../utils/url_utils.dart';
import 'endpoints.dart';

enum _RefreshOutcome { refreshed, revoked, transientError }

class _RefreshResult {
  const _RefreshResult(this.outcome, [this.accessToken]);
  final _RefreshOutcome outcome;
  final String? accessToken;
}

/// Cookie-less Bearer auth interceptor with single-flight 401 refresh (§15.4 #6, #7).
/// - Attaches Authorization: Bearer `<access_token>` unless skipAuth is set.
/// - Excludes /auth/{login,register,setup,refresh,change-password} from refresh.
/// - Shares one in-flight POST /api/v1/auth/refresh call across concurrent 401s.
/// - Clears stored tokens ONLY when refresh returns 401 or 403.
/// - Never logs access or refresh tokens.
class AuthInterceptor extends Interceptor {
  AuthInterceptor({
    required this.tokenStore,
    required this.refreshDio,
    required this.replayDio,
    this.onSessionExpired,
    this.onNetworkError,
    this.onAdminForbidden,
  });

  final SecureTokenStore tokenStore;
  final Dio refreshDio;
  final Dio replayDio;
  final void Function()? onSessionExpired;
  final void Function()? onNetworkError;
  final void Function()? onAdminForbidden;

  Completer<_RefreshResult>? _refreshCompleter;

  @override
  Future<void> onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    final skipAuth = options.extra['skipAuth'] == true;
    if (!skipAuth && !options.headers.containsKey('Authorization')) {
      final token = await tokenStore.readAccessToken();
      if (token != null && token.isNotEmpty) {
        options.headers['Authorization'] = 'Bearer $token';
      }
    }
    handler.next(options);
  }

  @override
  Future<void> onError(
    DioException err,
    ErrorInterceptorHandler handler,
  ) async {
    final statusCode = err.response?.statusCode;
    final options = err.requestOptions;

    if (statusCode == null &&
        (err.type == DioExceptionType.connectionError ||
            err.type == DioExceptionType.connectionTimeout ||
            err.type == DioExceptionType.receiveTimeout ||
            err.type == DioExceptionType.sendTimeout)) {
      onNetworkError?.call();
      handler.next(err);
      return;
    }

    // Mid-session admin demotion signal (§15.4 #21).
    if (statusCode == 403 && options.path.startsWith(ApiEndpoints.adminPrefix)) {
      onAdminForbidden?.call();
      handler.next(err);
      return;
    }

    final shouldAttemptRefresh = statusCode == 401 &&
        options.extra['skipRefresh'] != true &&
        options.extra['_authRetried'] != true &&
        !isRefreshExcludedPath(options.path, ApiEndpoints.refreshExcludedPaths);

    if (!shouldAttemptRefresh) {
      handler.next(err);
      return;
    }

    final result = await _performSingleFlightRefresh();
    if (result.outcome == _RefreshOutcome.refreshed &&
        result.accessToken != null) {
      final retryOptions = options.copyWith(
        headers: {
          ...options.headers,
          'Authorization': 'Bearer ${result.accessToken}',
        },
        extra: {
          ...options.extra,
          '_authRetried': true,
        },
      );
      try {
        final response = await replayDio.fetch<dynamic>(retryOptions);
        handler.resolve(response);
        return;
      } on DioException catch (retryErr) {
        handler.next(retryErr);
        return;
      }
    }

    if (result.outcome == _RefreshOutcome.transientError) {
      onNetworkError?.call();
    }

    handler.next(err);
  }

  Future<_RefreshResult> _performSingleFlightRefresh() async {
    final existing = _refreshCompleter;
    if (existing != null) {
      return existing.future;
    }

    final completer = Completer<_RefreshResult>();
    _refreshCompleter = completer;

    try {
      final currentRefresh = await tokenStore.readRefreshToken();
      if (currentRefresh == null || currentRefresh.isEmpty) {
        await tokenStore.clearTokens();
        onSessionExpired?.call();
        const res = _RefreshResult(_RefreshOutcome.revoked);
        completer.complete(res);
        return res;
      }

      final response = await refreshDio.post<Map<String, dynamic>>(
        ApiEndpoints.authRefresh,
        data: {'refresh_token': currentRefresh},
        options: Options(
          contentType: Headers.jsonContentType,
          headers: const {'Accept': 'application/json'},
        ),
      );

      final data = response.data;
      final newAccess = data?['access_token']?.toString();
      final newRefresh = data?['refresh_token']?.toString();
      if (newAccess == null ||
          newAccess.isEmpty ||
          newRefresh == null ||
          newRefresh.isEmpty) {
        const res = _RefreshResult(_RefreshOutcome.transientError);
        completer.complete(res);
        return res;
      }

      await tokenStore.saveTokens(
        accessToken: newAccess,
        refreshToken: newRefresh,
      );
      final res = _RefreshResult(_RefreshOutcome.refreshed, newAccess);
      completer.complete(res);
      return res;
    } on DioException catch (refreshErr) {
      final code = refreshErr.response?.statusCode;
      if (code == 401 || code == 403) {
        // Clear stored tokens ONLY on 401/403 from refresh (§15.4 #6).
        await tokenStore.clearTokens();
        onSessionExpired?.call();
        const res = _RefreshResult(_RefreshOutcome.revoked);
        completer.complete(res);
        return res;
      }
      // Network error, timeout, or 5xx: preserve tokens!
      const res = _RefreshResult(_RefreshOutcome.transientError);
      completer.complete(res);
      return res;
    } catch (_) {
      const res = _RefreshResult(_RefreshOutcome.transientError);
      completer.complete(res);
      return res;
    } finally {
      _refreshCompleter = null;
    }
  }
}

/// Builds a configured Dio client for a specific server URL (no cookies).
Dio createAnyBotDio({
  required String baseUrl,
  required SecureTokenStore tokenStore,
  HttpClientAdapter? adapter,
  void Function()? onSessionExpired,
  void Function()? onNetworkError,
  void Function()? onAdminForbidden,
  Duration connectTimeout = const Duration(seconds: 15),
  Duration receiveTimeout = const Duration(seconds: 60),
}) {
  final options = BaseOptions(
    baseUrl: baseUrl,
    connectTimeout: connectTimeout,
    receiveTimeout: receiveTimeout,
    sendTimeout: const Duration(seconds: 30),
    headers: const {
      'Accept': 'application/json',
    },
  );

  final dio = Dio(options);
  final refreshDio = Dio(options.copyWith(
    receiveTimeout: const Duration(seconds: 20),
  ));
  final replayDio = Dio(options);

  if (adapter != null) {
    dio.httpClientAdapter = adapter;
    refreshDio.httpClientAdapter = adapter;
    replayDio.httpClientAdapter = adapter;
  }

  dio.interceptors.add(
    AuthInterceptor(
      tokenStore: tokenStore,
      refreshDio: refreshDio,
      replayDio: replayDio,
      onSessionExpired: onSessionExpired,
      onNetworkError: onNetworkError,
      onAdminForbidden: onAdminForbidden,
    ),
  );

  return dio;
}
