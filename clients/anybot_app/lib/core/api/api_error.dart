import 'package:dio/dio.dart';

import 'api_client.dart';

/// Structured error returned by the AnyBot backend or transport layer.
class ApiException implements Exception {
  const ApiException({
    required this.message,
    this.statusCode,
    this.code,
    this.isNetworkError = false,
    this.isTransientRefreshError = false,
  });

  final String message;
  final int? statusCode;
  final String? code;
  final bool isNetworkError;

  /// True when the request got 401 but the token refresh failed transiently
  /// (network/timeout/5xx), so stored tokens were preserved (§15.4 #6).
  final bool isTransientRefreshError;

  bool get isUnauthorized => statusCode == 401;
  bool get isForbidden => statusCode == 403;
  bool get isNotFound => statusCode == 404;
  bool get isConflict => statusCode == 409;

  factory ApiException.fromDioException(DioException err) {
    final transientRefresh =
        err.requestOptions.extra[refreshTransientErrorKey] == true;
    final res = err.response;
    if (res != null) {
      final data = res.data;
      String message = 'Request failed (${res.statusCode ?? 'error'}).';
      String? code;
      if (data is Map) {
        final detail = data['detail'];
        final msg = data['message'];
        final errField = data['error'];
        code = data['code']?.toString();
        if (detail is String && detail.isNotEmpty) {
          message = detail;
        } else if (detail is List && detail.isNotEmpty) {
          final first = detail.first;
          if (first is Map && first['msg'] != null) {
            message = first['msg'].toString();
          } else {
            message = first.toString();
          }
        } else if (msg is String && msg.isNotEmpty) {
          message = msg;
        } else if (errField is String && errField.isNotEmpty) {
          message = errField;
        }
      } else if (data is String && data.trim().isNotEmpty && data.length < 300) {
        message = data.trim();
      }
      return ApiException(
        message: message,
        statusCode: res.statusCode,
        code: code,
        isTransientRefreshError: transientRefresh,
      );
    }

    switch (err.type) {
      case DioExceptionType.connectionTimeout:
      case DioExceptionType.sendTimeout:
      case DioExceptionType.receiveTimeout:
        return const ApiException(
          message: 'Connection timed out. Check your server URL and network.',
          code: 'timeout',
          isNetworkError: true,
        );
      case DioExceptionType.connectionError:
        return const ApiException(
          message: 'Unable to reach server. Check your network connection.',
          code: 'connection_error',
          isNetworkError: true,
        );
      case DioExceptionType.badCertificate:
        return const ApiException(
          message: 'TLS certificate verification failed.',
          code: 'bad_certificate',
          isNetworkError: true,
        );
      case DioExceptionType.cancel:
        return const ApiException(
          message: 'Request cancelled.',
          code: 'cancelled',
        );
      default:
        return ApiException(
          message: err.message ?? 'Network error occurred.',
          code: 'network_error',
          isNetworkError: true,
        );
    }
  }

  @override
  String toString() =>
      'ApiException(status: $statusCode, code: $code, message: $message)';
}
