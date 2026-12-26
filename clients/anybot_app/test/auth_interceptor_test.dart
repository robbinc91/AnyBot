import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:anybot_app/core/api/api_client.dart';
import 'package:anybot_app/core/api/endpoints.dart';
import 'package:anybot_app/core/storage/secure_token_store.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

class _RoutingAdapter implements HttpClientAdapter {
  _RoutingAdapter(this.handler);
  final Future<ResponseBody> Function(RequestOptions options) handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) =>
      handler(options);
}

ResponseBody _json(Object body, int status) => ResponseBody.fromString(
      jsonEncode(body),
      status,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );

void main() {
  test('concurrent 401s share a single-flight JSON-body refresh and replay', () async {
    final store = MemoryTokenStore(
      accessToken: 'expired-access',
      refreshToken: 'old-refresh',
    );
    int refreshCalls = 0;
    String? sentRefreshBody;
    bool expiredCalled = false;

    final adapter = _RoutingAdapter((opts) async {
      if (opts.path == ApiEndpoints.authRefresh) {
        refreshCalls++;
        sentRefreshBody = jsonEncode(opts.data);
        await Future<void>.delayed(const Duration(milliseconds: 25));
        return _json({
          'access_token': 'fresh-access',
          'refresh_token': 'rotated-refresh',
          'token_type': 'bearer',
          'expires_in': 900,
          'user': {},
        }, 200);
      }

      if (opts.headers['Authorization'] == 'Bearer expired-access') {
        return _json({'detail': 'expired'}, 401);
      }
      if (opts.headers['Authorization'] == 'Bearer fresh-access') {
        return _json({'path': opts.path, 'ok': true}, 200);
      }
      return _json({'detail': 'unauthorized'}, 401);
    });

    final dio = createAnyBotDio(
      baseUrl: 'https://anybot.test',
      tokenStore: store,
      adapter: adapter,
      onSessionExpired: () => expiredCalled = true,
    );

    final results = await Future.wait([
      dio.get<Map<String, dynamic>>('/api/v1/bots'),
      dio.get<Map<String, dynamic>>('/api/v1/conversations'),
      dio.get<Map<String, dynamic>>('/api/v1/approvals'),
    ]);

    expect(refreshCalls, 1);
    expect(sentRefreshBody, contains('old-refresh'));
    expect(store.accessToken, 'fresh-access');
    expect(store.refreshToken, 'rotated-refresh');
    expect(expiredCalled, isFalse);
    for (final r in results) {
      expect(r.statusCode, 200);
      expect(r.data?['ok'], isTrue);
    }
  });

  test('auth-excluded paths do not trigger refresh on 401', () async {
    final store = MemoryTokenStore(
      accessToken: 'a',
      refreshToken: 'r',
    );
    int refreshCalls = 0;

    final adapter = _RoutingAdapter((opts) async {
      if (opts.path == ApiEndpoints.authRefresh && opts.extra['directTest'] != true) {
        refreshCalls++;
      }
      return _json({'detail': 'Invalid credentials'}, 401);
    });

    final dio = createAnyBotDio(
      baseUrl: 'https://anybot.test',
      tokenStore: store,
      adapter: adapter,
    );

    for (final path in ApiEndpoints.refreshExcludedPaths) {
      await expectLater(
        () => dio.post<dynamic>(path, data: {'x': 1}, options: Options(extra: const {'directTest': true})),
        throwsA(isA<DioException>()),
      );
    }
    expect(refreshCalls, 0);
    expect(store.accessToken, 'a');
    expect(store.clearCount, 0);
  });

  test('clears tokens and triggers session expired on 401/403 from refresh', () async {
    for (final status in [401, 403]) {
      final store = MemoryTokenStore(
        accessToken: 'expired',
        refreshToken: 'revoked',
      );
      bool expired = false;

      final dio = createAnyBotDio(
        baseUrl: 'https://anybot.test',
        tokenStore: store,
        adapter: _RoutingAdapter((opts) async {
          if (opts.path == ApiEndpoints.authRefresh) {
            return _json({'detail': 'revoked'}, status);
          }
          return _json({'detail': 'expired'}, 401);
        }),
        onSessionExpired: () => expired = true,
      );

      await expectLater(
        () => dio.get<dynamic>('/api/v1/bots'),
        throwsA(isA<DioException>()),
      );

      expect(store.accessToken, isNull);
      expect(store.refreshToken, isNull);
      expect(store.clearCount, 1);
      expect(expired, isTrue);
    }
  });

  test('preserves tokens on transient network error and 500 from refresh', () async {
    final store = MemoryTokenStore(
      accessToken: 'expired',
      refreshToken: 'still-valid',
    );
    int networkErrors = 0;
    bool expired = false;

    final dioNet = createAnyBotDio(
      baseUrl: 'https://anybot.test',
      tokenStore: store,
      adapter: _RoutingAdapter((opts) async {
        if (opts.path == ApiEndpoints.authRefresh) {
          throw DioException(
            requestOptions: opts,
            type: DioExceptionType.connectionError,
          );
        }
        return _json({'detail': 'expired'}, 401);
      }),
      onNetworkError: () => networkErrors++,
      onSessionExpired: () => expired = true,
    );

    await expectLater(
      () => dioNet.get<dynamic>('/api/v1/bots'),
      throwsA(isA<DioException>()),
    );
    expect(store.accessToken, 'expired');
    expect(store.refreshToken, 'still-valid');
    expect(store.clearCount, 0);
    expect(expired, isFalse);
    expect(networkErrors, greaterThanOrEqualTo(1));

    final dio500 = createAnyBotDio(
      baseUrl: 'https://anybot.test',
      tokenStore: store,
      adapter: _RoutingAdapter((opts) async {
        if (opts.path == ApiEndpoints.authRefresh) {
          return _json({'detail': 'server error'}, 500);
        }
        return _json({'detail': 'expired'}, 401);
      }),
      onSessionExpired: () => expired = true,
    );

    await expectLater(
      () => dio500.get<dynamic>('/api/v1/bots'),
      throwsA(isA<DioException>()),
    );
    expect(store.accessToken, 'expired');
    expect(store.refreshToken, 'still-valid');
    expect(expired, isFalse);
  });

  test('invokes onAdminForbidden on 403 from /api/v1/admin/*', () async {
    final store = MemoryTokenStore(accessToken: 'ok', refreshToken: 'ok');
    bool demoted = false;

    final dio = createAnyBotDio(
      baseUrl: 'https://anybot.test',
      tokenStore: store,
      adapter: _RoutingAdapter((opts) async => _json({'detail': 'Forbidden'}, 403)),
      onAdminForbidden: () => demoted = true,
    );

    await expectLater(
      () => dio.get<dynamic>('/api/v1/admin/users'),
      throwsA(isA<DioException>()),
    );
    expect(demoted, isTrue);
  });
}
