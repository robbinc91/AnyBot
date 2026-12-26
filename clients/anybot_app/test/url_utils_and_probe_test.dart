import 'dart:convert';
import 'dart:typed_data';

import 'package:anybot_app/core/utils/url_utils.dart';
import 'package:anybot_app/features/server_setup/server_probe_service.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

class _FakeAdapter implements HttpClientAdapter {
  _FakeAdapter(this.handler);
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

ResponseBody _jsonBody(Map<String, dynamic> map, int statusCode) {
  return ResponseBody.fromString(
    jsonEncode(map),
    statusCode,
    headers: {
      Headers.contentTypeHeader: ['application/json'],
    },
  );
}

void main() {
  group('validateAndNormalizeServerUrl', () {
    test('normalizes whitespace, case, trailing slashes, and /api/v1 suffix', () {
      expect(
        validateAndNormalizeServerUrl('  HTTPS://AnyBot.Example.COM/  ').normalizedUrl,
        'https://anybot.example.com',
      );
      expect(
        validateAndNormalizeServerUrl('https://example.com:443/api/v1/').normalizedUrl,
        'https://example.com',
      );
      expect(
        validateAndNormalizeServerUrl('http://192.168.1.25:8080/api/').normalizedUrl,
        'http://192.168.1.25:8080',
      );
      expect(
        validateAndNormalizeServerUrl('http://host.local:80/').normalizedUrl,
        'http://host.local',
      );
      expect(
        validateAndNormalizeServerUrl('https://example.com/subpath/api/v1').normalizedUrl,
        'https://example.com/subpath',
      );
    });

    test('preserves non-default ports and non-API sub-paths', () {
      expect(
        validateAndNormalizeServerUrl('http://100.64.0.10:9090/anybot/').normalizedUrl,
        'http://100.64.0.10:9090/anybot',
      );
    });

    test('rejects missing scheme, unsupported scheme, query, fragment, creds', () {
      expect(validateAndNormalizeServerUrl('').isValid, isFalse);
      final noScheme = validateAndNormalizeServerUrl('192.168.1.10:8080');
      expect(noScheme.isValid, isFalse);
      expect(noScheme.error, contains('http://'));
      expect(noScheme.error, contains('https://'));

      expect(validateAndNormalizeServerUrl('ftp://example.com').isValid, isFalse);
      expect(validateAndNormalizeServerUrl('https://example.com?foo=1').isValid, isFalse);
      expect(validateAndNormalizeServerUrl('https://example.com#frag').isValid, isFalse);
      expect(validateAndNormalizeServerUrl('https://user:pass@example.com').isValid, isFalse);
    });
  });

  group('ServerProbeService', () {
    test('returns healthy and setupStatus on 200 valid AnyBot response', () async {
      final service = ServerProbeService(
        adapter: _FakeAdapter((opts) async {
          if (opts.path.endsWith('/health')) {
            return _jsonBody(
              {'status': 'ok', 'db': 'ok', 'redis': 'ok', 'version': '0.2.0'},
              200,
            );
          }
          if (opts.path.endsWith('/auth/setup-status')) {
            return _jsonBody(
              {'needs_setup': true, 'allow_registration': false},
              200,
            );
          }
          return _jsonBody({'detail': 'not found'}, 404);
        }),
      );

      final result = await service.probe('http://192.168.1.10:8080/api/v1/');
      expect(result.status, ServerProbeStatus.healthy);
      expect(result.canProceed, isTrue);
      expect(result.normalizedUrl, 'http://192.168.1.10:8080');
      expect(result.health?.version, '0.2.0');
      expect(result.setupStatus?.needsSetup, isTrue);
    });

    test('blocks proceeding on 503 degraded valid AnyBot health response', () async {
      final service = ServerProbeService(
        adapter: _FakeAdapter((opts) async => _jsonBody(
              {'status': 'degraded', 'db': 'ok', 'redis': 'error', 'version': '0.2.0'},
              503,
            )),
      );

      final result = await service.probe('http://192.168.1.10:8080');
      expect(result.status, ServerProbeStatus.degraded);
      expect(result.canProceed, isFalse);
      expect(result.message, contains('degraded'));
      expect(result.message, contains('redis'));
    });

    test('rejects non-AnyBot JSON missing status/version', () async {
      final service = ServerProbeService(
        adapter: _FakeAdapter((opts) async => _jsonBody({'hello': 'world'}, 200)),
      );

      final result = await service.probe('https://other.example.com');
      expect(result.status, ServerProbeStatus.notAnyBot);
      expect(result.canProceed, isFalse);
    });

    test('distinguishes protocol mismatch and suggests http://', () async {
      final service = ServerProbeService(
        adapter: _FakeAdapter((opts) async {
          throw DioException(
            requestOptions: opts,
            type: DioExceptionType.unknown,
            error: 'HandshakeException: WRONG_VERSION_NUMBER',
          );
        }),
      );

      final result = await service.probe('https://192.168.1.10:8080');
      expect(result.status, ServerProbeStatus.protocolMismatch);
      expect(result.message, contains('http://192.168.1.10:8080'));
    });

    test('distinguishes TLS certificate error', () async {
      final service = ServerProbeService(
        adapter: _FakeAdapter((opts) async {
          throw DioException(
            requestOptions: opts,
            type: DioExceptionType.badCertificate,
            message: 'CERTIFICATE_VERIFY_FAILED',
          );
        }),
      );

      final result = await service.probe('https://selfsigned.local');
      expect(result.status, ServerProbeStatus.tlsError);
    });

    test('classifies unreachable and timeout errors distinctly', () async {
      final unreachableSvc = ServerProbeService(
        adapter: _FakeAdapter((opts) async {
          throw DioException(
            requestOptions: opts,
            type: DioExceptionType.connectionError,
          );
        }),
      );
      expect(
        (await unreachableSvc.probe('http://10.0.0.99:8080')).status,
        ServerProbeStatus.unreachable,
      );

      final timeoutSvc = ServerProbeService(
        adapter: _FakeAdapter((opts) async {
          throw DioException(
            requestOptions: opts,
            type: DioExceptionType.connectionTimeout,
          );
        }),
      );
      expect(
        (await timeoutSvc.probe('http://10.0.0.99:8080')).status,
        ServerProbeStatus.timeout,
      );
    });
  });
}
