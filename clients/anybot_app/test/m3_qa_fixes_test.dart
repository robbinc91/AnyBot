import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:anybot_app/core/api/api_client.dart';
import 'package:anybot_app/core/api/api_error.dart';
import 'package:anybot_app/core/api/endpoints.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/core/connectivity/connectivity_provider.dart';
import 'package:anybot_app/core/storage/prefs_store.dart';
import 'package:anybot_app/core/storage/secure_token_store.dart';
import 'package:anybot_app/features/bots/data/bots_repository.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _FnAdapter implements HttpClientAdapter {
  _FnAdapter(this.handler);
  final Future<ResponseBody> Function(RequestOptions options) handler;

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) =>
      handler(options);

  @override
  void close({bool force = false}) {}
}

ResponseBody _json(int status, Object body) => ResponseBody.fromString(
      jsonEncode(body),
      status,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );

/// Minimal local HTTP server standing in for the AnyBot backend, so
/// AuthController.bootstrap() (which builds its own Dio) can be exercised.
class _FakeServer {
  _FakeServer(this.handler);
  final Future<void> Function(HttpRequest req) handler;
  late HttpServer _server;
  final List<String> hits = [];

  String get url => 'http://127.0.0.1:${_server.port}';

  Future<void> start() async {
    _server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    _server.listen((req) async {
      hits.add('${req.method} ${req.uri.path}');
      await handler(req);
    });
  }

  Future<void> stop() => _server.close(force: true);
}

Future<void> _reply(HttpRequest req, int status, Object body) async {
  req.response.statusCode = status;
  req.response.headers.contentType = ContentType.json;
  req.response.write(jsonEncode(body));
  await req.response.close();
}

const _user = {
  'id': 'u1',
  'email': 'a@example.com',
  'username': 'admin',
  'role': 'admin',
  'timezone': 'UTC',
  'is_active': true,
  'must_change_password': false,
  'created_at': '2026-01-01T00:00:00Z',
  'updated_at': '2026-01-01T00:00:00Z',
};

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('BUG-M3-01 - bootstrap keeps tokens on transient refresh failure', () {
    late HttpOverrides? previousOverrides;

    setUp(() {
      // flutter_test installs an HttpOverrides that returns 400 for all
      // requests; allow real loopback sockets to the fake server.
      previousOverrides = HttpOverrides.current;
      HttpOverrides.global = null;
    });

    tearDown(() {
      HttpOverrides.global = previousOverrides;
    });

    Future<ProviderContainer> boot(
      _FakeServer server,
      MemoryTokenStore store,
    ) async {
      SharedPreferences.setMockInitialValues(
        {'anybot_server_url': server.url},
      );
      final prefs = await SharedPreferences.getInstance();
      final container = ProviderContainer(
        overrides: [
          prefsStoreProvider.overrideWithValue(PrefsStore(prefs)),
          secureTokenStoreProvider.overrideWithValue(store),
        ],
      );
      addTearDown(container.dispose);
      // Keep the provider alive while the scheduled bootstrap() runs.
      final sub = container.listen(authControllerProvider, (_, _) {});
      addTearDown(sub.close);
      for (var i = 0; i < 200; i++) {
        if (container.read(authControllerProvider).phase != AuthPhase.loading) {
          break;
        }
        await Future<void>.delayed(const Duration(milliseconds: 25));
      }
      return container;
    }

    _FakeServer serverWith({
      required int refreshStatus,
      bool refreshDropsConnection = false,
    }) {
      return _FakeServer((req) async {
        final path = req.uri.path;
        if (path == ApiEndpoints.authSetupStatus) {
          return _reply(req, 200, {
            'needs_setup': false,
            'allow_registration': false,
          });
        }
        if (path == ApiEndpoints.authMe) {
          final auth = req.headers.value('authorization');
          if (auth == 'Bearer fresh-access') {
            return _reply(req, 200, _user);
          }
          return _reply(req, 401, {'detail': 'Token expired'});
        }
        if (path == ApiEndpoints.authRefresh) {
          if (refreshDropsConnection) {
            final socket = await req.response.detachSocket(writeHeaders: false);
            socket.destroy();
            return;
          }
          if (refreshStatus == 200) {
            return _reply(req, 200, {
              'access_token': 'fresh-access',
              'refresh_token': 'fresh-refresh',
              'token_type': 'bearer',
              'expires_in': 900,
            });
          }
          return _reply(req, refreshStatus, {'detail': 'refresh failed'});
        }
        return _reply(req, 404, {'detail': 'not found'});
      });
    }

    test('refresh 500 keeps tokens and shows reconnect/offline state', () async {
      final server = serverWith(refreshStatus: 500);
      await server.start();
      addTearDown(server.stop);
      final store = MemoryTokenStore(
        accessToken: 'expired-access',
        refreshToken: 'valid-refresh',
      );
      final container = await boot(server, store);

      expect(server.hits, contains('POST ${ApiEndpoints.authRefresh}'));
      expect(store.clearCount, 0);
      expect(await store.readAccessToken(), 'expired-access');
      expect(await store.readRefreshToken(), 'valid-refresh');
      final state = container.read(authControllerProvider);
      expect(state.phase, AuthPhase.noServer);
      expect(state.bootError, isNotNull);
      expect(state.sessionExpiredMessage, isNull);
      expect(state.previousServerUrl, server.url);
      expect(
        container.read(connectivityStateProvider),
        ConnectionBannerState.offline,
      );
    });

    test('refresh network error keeps tokens and shows reconnect state',
        () async {
      final server = serverWith(refreshStatus: 0, refreshDropsConnection: true);
      await server.start();
      addTearDown(server.stop);
      final store = MemoryTokenStore(
        accessToken: 'expired-access',
        refreshToken: 'valid-refresh',
      );
      final container = await boot(server, store);

      expect(store.clearCount, 0);
      expect(await store.readRefreshToken(), 'valid-refresh');
      final state = container.read(authControllerProvider);
      expect(state.phase, AuthPhase.noServer);
      expect(state.sessionExpiredMessage, isNull);
      expect(state.bootError, isNotNull);
    });

    for (final status in [401, 403]) {
      test('refresh $status clears tokens and returns to sign-in',
          () async {
        final server = serverWith(refreshStatus: status);
        await server.start();
        addTearDown(server.stop);
        final store = MemoryTokenStore(
          accessToken: 'expired-access',
          refreshToken: 'revoked-refresh',
        );
        final container = await boot(server, store);

        expect(store.clearCount, greaterThanOrEqualTo(1));
        expect(await store.readAccessToken(), isNull);
        expect(await store.readRefreshToken(), isNull);
        final state = container.read(authControllerProvider);
        expect(state.phase, AuthPhase.unauthenticated);
        expect(state.sessionExpiredMessage, isNotNull);
      });
    }

    test('401 on /auth/me with no refresh token logs out cleanly', () async {
      final server = serverWith(refreshStatus: 200);
      await server.start();
      addTearDown(server.stop);
      final store = MemoryTokenStore(accessToken: 'expired-access');
      final container = await boot(server, store);

      expect(
        server.hits,
        isNot(contains('POST ${ApiEndpoints.authRefresh}')),
      );
      expect(await store.readAccessToken(), isNull);
      final state = container.read(authControllerProvider);
      expect(state.phase, AuthPhase.unauthenticated);
    });

    test('successful refresh restores the session', () async {
      final server = serverWith(refreshStatus: 200);
      await server.start();
      addTearDown(server.stop);
      final store = MemoryTokenStore(
        accessToken: 'expired-access',
        refreshToken: 'valid-refresh',
      );
      final container = await boot(server, store);

      expect(store.clearCount, 0);
      expect(await store.readRefreshToken(), 'fresh-refresh');
      expect(
        container.read(authControllerProvider).phase,
        AuthPhase.authenticated,
      );
    });

    test('interceptor tags transient refresh failure; revoked is not tagged',
        () async {
      for (final refreshStatus in [500, 401]) {
        final store = MemoryTokenStore(
          accessToken: 'expired',
          refreshToken: 'refresh',
        );
        final dio = createAnyBotDio(
          baseUrl: 'https://anybot.local',
          tokenStore: store,
          adapter: _FnAdapter((o) async => o.path == ApiEndpoints.authRefresh
              ? _json(refreshStatus, {'detail': 'x'})
              : _json(401, {'detail': 'expired'})),
        );
        ApiException? caught;
        try {
          await dio.get<dynamic>(ApiEndpoints.authMe);
        } on DioException catch (e) {
          caught = ApiException.fromDioException(e);
        }
        expect(caught, isNotNull);
        expect(caught!.isUnauthorized, isTrue);
        expect(caught.isTransientRefreshError, refreshStatus == 500);
      }
    });
  });

  group('BUG-M3-02 - admin 403 on replay after refresh', () {
    test('401 -> refresh -> replayed 403 on /admin fires onAdminForbidden',
        () async {
      final store =
          MemoryTokenStore(accessToken: 'expired', refreshToken: 'valid-ref');
      var fired = 0;
      final dio = createAnyBotDio(
        baseUrl: 'https://anybot.local',
        tokenStore: store,
        onAdminForbidden: () => fired++,
        adapter: _FnAdapter((o) async {
          if (o.path == ApiEndpoints.authRefresh) {
            return _json(200, {
              'access_token': 'fresh-access',
              'refresh_token': 'fresh-refresh',
            });
          }
          if (o.path == ApiEndpoints.adminUsers) {
            return o.headers['Authorization'] == 'Bearer expired'
                ? _json(401, {'detail': 'expired'})
                : _json(403, {'detail': 'admin required'});
          }
          return _json(200, {});
        }),
      );
      await expectLater(
        dio.get<dynamic>(ApiEndpoints.adminUsers),
        throwsA(isA<DioException>()
            .having((e) => e.response?.statusCode, 'status', 403)),
      );
      expect(fired, 1);
    });

    test('replayed 403 on a non-admin path does not fire onAdminForbidden',
        () async {
      final store =
          MemoryTokenStore(accessToken: 'expired', refreshToken: 'valid-ref');
      var fired = 0;
      final dio = createAnyBotDio(
        baseUrl: 'https://anybot.local',
        tokenStore: store,
        onAdminForbidden: () => fired++,
        adapter: _FnAdapter((o) async {
          if (o.path == ApiEndpoints.authRefresh) {
            return _json(200, {
              'access_token': 'fresh-access',
              'refresh_token': 'fresh-refresh',
            });
          }
          return o.headers['Authorization'] == 'Bearer expired'
              ? _json(401, {'detail': 'expired'})
              : _json(403, {'detail': 'forbidden'});
        }),
      );
      await expectLater(
        dio.get<dynamic>(ApiEndpoints.bots),
        throwsA(isA<DioException>()),
      );
      expect(fired, 0);
    });
  });

  group('BUG-M3-03 - partial bot PATCH body', () {
    late List<Map<String, dynamic>> bodies;
    late BotsRepository repo;

    setUp(() {
      bodies = [];
      final dio = Dio(BaseOptions(baseUrl: 'https://anybot.local'));
      dio.httpClientAdapter = _FnAdapter((o) async {
        bodies.add(Map<String, dynamic>.from(o.data as Map));
        return _json(200, {
          'id': 'b1',
          'name': 'Renamed',
          'system_prompt': '',
          'temperature': 0.7,
          'execution_policy': 'safe_reads_auto',
          'created_at': '2026-01-01T00:00:00Z',
          'updated_at': '2026-01-01T00:00:00Z',
        });
      });
      repo = BotsRepository(dio);
    });

    test('rename only sends just the name', () async {
      await repo.updateBot('b1', name: 'Renamed');
      expect(bodies.single, {'name': 'Renamed'});
      expect(bodies.single.containsKey('description'), isFalse);
      expect(bodies.single.containsKey('provider_id'), isFalse);
      expect(bodies.single.containsKey('model_id'), isFalse);
    });

    test('clear flags explicitly send null', () async {
      await repo.updateBot(
        'b1',
        clearDescription: true,
        clearProviderId: true,
        clearModelId: true,
      );
      expect(bodies.single, {
        'description': null,
        'provider_id': null,
        'model_id': null,
      });
    });

    test('provided values are sent as-is', () async {
      await repo.updateBot(
        'b1',
        description: 'New',
        providerId: 'p1',
        modelId: 'm1',
      );
      expect(bodies.single, {
        'description': 'New',
        'provider_id': 'p1',
        'model_id': 'm1',
      });
    });
  });
}
