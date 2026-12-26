import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:anybot_app/core/api/api_client.dart';
import 'package:anybot_app/core/api/endpoints.dart';
import 'package:anybot_app/core/auth/auth_models.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/core/connectivity/connectivity_provider.dart';
import 'package:anybot_app/core/router/app_router.dart';
import 'package:anybot_app/core/share/pending_share.dart';
import 'package:anybot_app/core/sse/sse_client.dart';
import 'package:anybot_app/core/sse/sse_event.dart';
import 'package:anybot_app/core/storage/prefs_store.dart';
import 'package:anybot_app/core/storage/secure_token_store.dart';
import 'package:anybot_app/core/utils/url_utils.dart';
import 'package:anybot_app/features/chat/models/message.dart';
import 'package:anybot_app/features/chat/state/chat_controller.dart';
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

ResponseBody _json(int status, Map<String, dynamic> body) =>
    ResponseBody.fromString(
      jsonEncode(body),
      status,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  group('QA M3 Edge Cases — URL normalization', () {
    test('strips default ports 80/443, double trailing slashes, /api/v1/, and uppercases host', () {
      expect(
        validateAndNormalizeServerUrl('  HTTP://Example.COM:80///  ').normalizedUrl,
        'http://example.com',
      );
      expect(
        validateAndNormalizeServerUrl('HTTPS://My.Host:443/sub/api/v1///').normalizedUrl,
        'https://my.host/sub',
      );
      expect(
        validateAndNormalizeServerUrl('http://[::1]:8080/api').normalizedUrl,
        'http://[::1]:8080',
      );
    });

    test('rejects invalid port 0 and 65536 and missing host', () {
      expect(validateAndNormalizeServerUrl('http://example.com:0').isValid, isFalse);
      expect(validateAndNormalizeServerUrl('http://example.com:65536').isValid, isFalse);
      expect(validateAndNormalizeServerUrl('http://').isValid, isFalse);
      expect(validateAndNormalizeServerUrl('ws://example.com:8080').isValid, isFalse);
    });
  });

  group('QA M3 Edge Cases — Auth interceptor & bootstrap', () {
    test('never attaches Cookie header and sends Bearer Authorization', () async {
      final store = MemoryTokenStore(accessToken: 'abc-access', refreshToken: 'abc-refresh');
      Map<String, dynamic>? seenHeaders;
      final dio = createAnyBotDio(
        baseUrl: 'https://anybot.local',
        tokenStore: store,
        adapter: _FnAdapter((options) async {
          seenHeaders = Map<String, dynamic>.from(options.headers);
          return _json(200, {'ok': true});
        }),
      );
      await dio.get<Map<String, dynamic>>(ApiEndpoints.authMe);
      expect(seenHeaders?['Authorization'], 'Bearer abc-access');
      expect(seenHeaders?.containsKey('Cookie'), isFalse);
      expect(seenHeaders?.containsKey('cookie'), isFalse);
    });

    test('BUG-M3-01 probe: AuthController.bootstrap preserves tokens when /auth/refresh returns 500', () async {
      SharedPreferences.setMockInitialValues({'anybot_server_url': 'http://127.0.0.1:9'});
      final prefs = await SharedPreferences.getInstance();
      final store = MemoryTokenStore(
        accessToken: 'expired-access',
        refreshToken: 'valid-refresh',
      );

      // Simulate Dio HTTP calls via a custom HttpClientAdapter? auth_state creates createAnyBotDio
      // directly inside bootstrap(). We verify the interceptor contract directly here:
      var expiredFired = 0;
      var networkErrFired = 0;
      final dio = createAnyBotDio(
        baseUrl: 'https://anybot.local',
        tokenStore: store,
        onSessionExpired: () => expiredFired++,
        onNetworkError: () => networkErrFired++,
        adapter: _FnAdapter((options) async {
          if (options.path == ApiEndpoints.authMe) {
            return _json(401, {'detail': 'Token expired'});
          }
          if (options.path == ApiEndpoints.authRefresh) {
            return _json(500, {'detail': 'Temporary outage'});
          }
          return _json(200, {});
        }),
      );

      // The interceptor preserves tokens and throws the ORIGINAL 401 DioException!
      int? thrownStatus;
      try {
        await dio.get<Map<String, dynamic>>(ApiEndpoints.authMe);
      } on DioException catch (e) {
        thrownStatus = e.response?.statusCode;
      }
      expect(thrownStatus, 401);
      expect(expiredFired, 0);
      expect(networkErrFired, 1);
      expect(await store.readRefreshToken(), 'valid-refresh');
      expect(store.clearCount, 0);
      // BUG-M3-01 fixed: the original 401 is still surfaced to raw Dio callers, but it is
      // tagged as a transient refresh failure so bootstrap() keeps tokens (see
      // m3_qa_fixes_test.dart for full bootstrap() coverage).
      expect(prefs.getString('anybot_server_url'), 'http://127.0.0.1:9');
    });

    test('BUG-M3-02 probe: replayDio after 401 refresh does NOT fire onAdminForbidden on 403', () async {
      final store = MemoryTokenStore(accessToken: 'expired', refreshToken: 'valid-ref');
      var adminForbiddenFired = false;
      final dio = createAnyBotDio(
        baseUrl: 'https://anybot.local',
        tokenStore: store,
        onAdminForbidden: () => adminForbiddenFired = true,
        adapter: _FnAdapter((options) async {
          if (options.path == ApiEndpoints.authRefresh) {
            return _json(200, {
              'access_token': 'fresh-access',
              'refresh_token': 'fresh-refresh',
              'token_type': 'bearer',
              'expires_in': 900,
            });
          }
          if (options.path == ApiEndpoints.adminUsers) {
            if (options.headers['Authorization'] == 'Bearer expired') {
              return _json(401, {'detail': 'expired'});
            }
            return _json(403, {'detail': 'admin required'});
          }
          return _json(200, {});
        }),
      );

      int? thrownStatus;
      try {
        await dio.get<List<dynamic>>(ApiEndpoints.adminUsers);
      } on DioException catch (e) {
        thrownStatus = e.response?.statusCode;
      }
      expect(thrownStatus, 403);
      // BUG-M3-02 fixed: the replayed 403 on /api/v1/admin/* fires onAdminForbidden.
      expect(adminForbiddenFired, isTrue);
    });
  });

  group('QA M3 Edge Cases — SSE parser & reducer', () {
    test('handles CRLF, keep-alive comments, multi-line data, notice, error, and unknown events', () async {
      const raw = ': keep-alive\r\n'
          '\r\n'
          'event: custom_future_event\r\n'
          'data: {"foo":"bar"}\r\n'
          '\r\n'
          'event: notice\r\n'
          'data: {"message":"Rate limited, retrying"}\r\n'
          '\r\n'
          'event: error\r\n'
          'data: {"message":"Provider timeout"}\r\n'
          '\r\n'
          'event: token\r\n'
          'data: {"message_id":"m1","delta":"hi"}\r\n'
          '\r\n';
      final events = await parseSseByteStream(
        Stream.fromIterable([utf8.encode(raw)]),
      ).toList();

      expect(events.length, 4);
      expect(events[0], isA<SseUnknownEvent>());
      expect(events[1], isA<SseNoticeEvent>());
      expect((events[1] as SseNoticeEvent).message, 'Rate limited, retrying');
      expect(events[2], isA<SseErrorEvent>());
      expect((events[2] as SseErrorEvent).message, 'Provider timeout');
      expect(events[3], isA<SseTokenEvent>());
      expect((events[3] as SseTokenEvent).delta, 'hi');
    });

    test('re-attach replaces existing message text & preserves tool lifecycle', () {
      final now = DateTime.now();
      final existing = [
        MessageModel(
          id: 'msg-42',
          conversationId: 'c1',
          userId: 'u1',
          role: 'assistant',
          content: 'Partial stale text',
          status: 'streaming',
          seq: 2,
          createdAt: now,
          updatedAt: now,
        ),
      ];
      var res = applySseEventToMessages(
        messages: existing,
        event: const SseMessageStartEvent(messageId: 'msg-42', conversationId: 'c1', seq: 2),
        conversationId: 'c1',
        userId: 'u1',
        currentPlaceholderId: null,
        isReattach: true,
      );
      expect(res.messages.single.content, '');

      res = applySseEventToMessages(
        messages: res.messages,
        event: const SseTokenEvent(messageId: 'msg-42', delta: 'Fresh reply'),
        conversationId: 'c1',
        userId: 'u1',
        currentPlaceholderId: null,
        isReattach: true,
      );
      expect(res.messages.single.content, 'Fresh reply');

      res = applySseEventToMessages(
        messages: res.messages,
        event: const SseUnknownEvent(eventType: 'ping', rawData: '{}'),
        conversationId: 'c1',
        userId: 'u1',
        currentPlaceholderId: null,
        isReattach: true,
      );
      expect(res.messages.single.content, 'Fresh reply');
    });

    test('applySseEventToMessages surfaces notice event via latestNotice', () {
      final res = applySseEventToMessages(
        messages: const [],
        event: const SseNoticeEvent(message: 'Fell back to secondary model'),
        conversationId: 'c1',
        userId: 'u1',
        currentPlaceholderId: null,
        isReattach: false,
      );
      expect(res.latestNotice, 'Fell back to secondary model');
    });
  });

  group('QA M3 Edge Cases — Router & Switch Server isolation', () {
    test('authenticated standard user cannot reach /admin, /login, /setup, or /register', () {
      final stdUser = UserModel(
        id: 'u1',
        email: 'u@example.com',
        username: 'std',
        role: 'user',
        timezone: 'UTC',
        isActive: true,
        mustChangePassword: false,
        createdAt: DateTime(2026),
        updatedAt: DateTime(2026),
      );
      final auth = AuthSessionState(
        phase: AuthPhase.authenticated,
        serverUrl: 'https://a.example.com',
        user: stdUser,
      );
      expect(computeAuthRedirect(auth: auth, location: '/admin'), '/chat');
      expect(computeAuthRedirect(auth: auth, location: '/admin/users'), '/chat');
      expect(computeAuthRedirect(auth: auth, location: '/login'), '/chat');
      expect(computeAuthRedirect(auth: auth, location: '/setup'), '/chat');
      expect(computeAuthRedirect(auth: auth, location: '/register'), '/chat');
      expect(computeAuthRedirect(auth: auth, location: '/bots'), isNull);
    });

    test('switchServer clears tokens, prefs URL, pending share, bumps epoch, keeps previousServerUrl', () async {
      SharedPreferences.setMockInitialValues({'anybot_server_url': 'https://old.example.com'});
      final prefs = await SharedPreferences.getInstance();
      final store = MemoryTokenStore(accessToken: 'tok-a', refreshToken: 'tok-r');
      final container = ProviderContainer(
        overrides: [
          prefsStoreProvider.overrideWithValue(PrefsStore(prefs)),
          secureTokenStoreProvider.overrideWithValue(store),
        ],
      );
      addTearDown(container.dispose);

      // Seed state
      container.read(pendingShareProvider.notifier).setPending(
            const PendingSharePayload(text: 'shared secret note'),
          );
      final epochBefore = container.read(sessionEpochProvider);
      await container.read(authControllerProvider.notifier).setConfiguredServer(
            serverUrl: 'https://old.example.com',
            setupStatus: const SetupStatus(needsSetup: false, allowRegistration: false),
          );
      await container.read(authControllerProvider.notifier).switchServer();

      final after = container.read(authControllerProvider);
      expect(after.phase, AuthPhase.noServer);
      expect(after.serverUrl, isNull);
      expect(after.previousServerUrl, 'https://old.example.com');
      expect(store.clearCount, greaterThanOrEqualTo(1));
      expect(await store.readAccessToken(), isNull);
      expect(await store.readRefreshToken(), isNull);
      expect(prefs.getString('anybot_server_url'), isNull);
      expect(container.read(pendingShareProvider), isNull);
      expect(container.read(sessionEpochProvider), greaterThan(epochBefore));
      expect(container.read(connectivityStateProvider), isA<ConnectionBannerState>());
    });
  });

  group('QA M3 Edge Cases — ApiEndpoints download URL', () {
    test('fileContent builds authenticated URL with optional download=true', () {
      expect(ApiEndpoints.fileContent('f-123'), '/api/v1/files/f-123/content');
      expect(
        ApiEndpoints.fileContent('f-123', download: true),
        '/api/v1/files/f-123/content?download=true',
      );
    });
  });
}
