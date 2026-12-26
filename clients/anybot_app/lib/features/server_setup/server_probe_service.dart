import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/api/endpoints.dart';
import '../../core/auth/auth_models.dart';
import '../../core/utils/url_utils.dart';

enum ServerProbeStatus {
  healthy,
  degraded,
  invalidUrl,
  notAnyBot,
  protocolMismatch,
  tlsError,
  unreachable,
  timeout,
}

class HealthInfo {
  const HealthInfo({
    required this.status,
    required this.version,
    this.db,
    this.redis,
  });

  final String status;
  final String version;
  final String? db;
  final String? redis;

  static HealthInfo? tryParse(Object? data) {
    if (data is! Map) return null;
    final status = data['status'];
    final version = data['version'];
    if (status is! String || status.trim().isEmpty) return null;
    if (version is! String || version.trim().isEmpty) return null;
    return HealthInfo(
      status: status.trim(),
      version: version.trim(),
      db: data['db']?.toString(),
      redis: data['redis']?.toString(),
    );
  }
}

class ServerProbeResult {
  const ServerProbeResult({
    required this.status,
    this.normalizedUrl,
    this.health,
    this.setupStatus,
    this.message,
  });

  final ServerProbeStatus status;
  final String? normalizedUrl;
  final HealthInfo? health;
  final SetupStatus? setupStatus;
  final String? message;

  bool get canProceed =>
      status == ServerProbeStatus.healthy &&
      normalizedUrl != null &&
      setupStatus != null;
}

/// Validates URL, probes GET /api/v1/health, and fetches GET /api/v1/auth/setup-status
/// per §15.4 #1–#5.
class ServerProbeService {
  ServerProbeService({HttpClientAdapter? adapter}) : this._internal(adapter);
  ServerProbeService._internal(this._adapter);

  final HttpClientAdapter? _adapter;

  Future<ServerProbeResult> probe(
    String rawUrl, {
    Duration timeout = const Duration(seconds: 10),
  }) async {
    final validation = validateAndNormalizeServerUrl(rawUrl);
    if (!validation.isValid) {
      return ServerProbeResult(
        status: ServerProbeStatus.invalidUrl,
        message: validation.error,
      );
    }
    final normalized = validation.normalizedUrl!;

    final dio = Dio(
      BaseOptions(
        baseUrl: normalized,
        connectTimeout: timeout,
        receiveTimeout: timeout,
        sendTimeout: timeout,
        headers: const {'Accept': 'application/json'},
        validateStatus: (code) => code != null && code < 600,
      ),
    );
    if (_adapter != null) {
      dio.httpClientAdapter = _adapter;
    }

    try {
      final healthRes = await dio.get<dynamic>(ApiEndpoints.health);
      final statusCode = healthRes.statusCode ?? 0;
      final health = HealthInfo.tryParse(healthRes.data);

      // §15.4 #1: 503 with valid AnyBot health JSON = reachable-but-degraded; block proceeding.
      if (statusCode == 503 && health != null) {
        final parts = <String>[];
        if (health.db != null && health.db != 'ok') parts.add('database');
        if (health.redis != null && health.redis != 'ok') parts.add('redis');
        final detail = parts.isNotEmpty ? ' (${parts.join(', ')} unavailable)' : '';
        return ServerProbeResult(
          status: ServerProbeStatus.degraded,
          normalizedUrl: normalized,
          health: health,
          message:
              'Server v${health.version} is reachable but degraded$detail. Try again once healthy.',
        );
      }

      // §15.4 #5: Must return 200 with JSON containing string fields status and version.
      if (statusCode != 200 || health == null) {
        return ServerProbeResult(
          status: ServerProbeStatus.notAnyBot,
          normalizedUrl: normalized,
          message:
              'Not an AnyBot server (GET /api/v1/health did not return valid status and version).',
        );
      }

      if (health.status.toLowerCase() != 'ok') {
        return ServerProbeResult(
          status: ServerProbeStatus.degraded,
          normalizedUrl: normalized,
          health: health,
          message:
              'Server v${health.version} reported status "${health.status}". Wait until status is ok.',
        );
      }

      final setupRes = await dio.get<dynamic>(ApiEndpoints.authSetupStatus);
      if (setupRes.statusCode != 200 || setupRes.data is! Map) {
        return ServerProbeResult(
          status: ServerProbeStatus.notAnyBot,
          normalizedUrl: normalized,
          message:
              'Not an AnyBot server (GET /api/v1/auth/setup-status returned HTTP ${setupRes.statusCode}).',
        );
      }

      final setupStatus = SetupStatus.fromJson(
        Map<String, dynamic>.from(setupRes.data as Map),
      );

      return ServerProbeResult(
        status: ServerProbeStatus.healthy,
        normalizedUrl: normalized,
        health: health,
        setupStatus: setupStatus,
        message: 'Connected to AnyBot v${health.version}.',
      );
    } on DioException catch (e) {
      return _classifyDioError(e, normalized);
    } on HandshakeException catch (e) {
      return _classifyHandshakeText(e.message, normalized);
    } on TlsException catch (e) {
      return _classifyHandshakeText(e.message, normalized);
    } on SocketException catch (_) {
      return ServerProbeResult(
        status: ServerProbeStatus.unreachable,
        normalizedUrl: normalized,
        message:
            'Unable to reach $normalized. Verify the host, port, and network connection.',
      );
    } catch (e) {
      return ServerProbeResult(
        status: ServerProbeStatus.unreachable,
        normalizedUrl: normalized,
        message: 'Could not connect to $normalized: ${e.toString()}',
      );
    } finally {
      dio.close(force: false);
    }
  }

  ServerProbeResult _classifyDioError(DioException e, String normalizedUrl) {
    if (e.type == DioExceptionType.connectionTimeout ||
        e.type == DioExceptionType.receiveTimeout ||
        e.type == DioExceptionType.sendTimeout) {
      return ServerProbeResult(
        status: ServerProbeStatus.timeout,
        normalizedUrl: normalizedUrl,
        message:
            'Connection to $normalizedUrl timed out. Check that the server is running and reachable.',
      );
    }

    final raw = '${e.error ?? ''} ${e.message ?? ''}'.toLowerCase();
    if (e.type == DioExceptionType.badCertificate ||
        e.error is HandshakeException ||
        e.error is TlsException ||
        raw.contains('ssl') ||
        raw.contains('tls') ||
        raw.contains('certificate') ||
        raw.contains('handshake')) {
      return _classifyHandshakeText(raw, normalizedUrl);
    }

    return ServerProbeResult(
      status: ServerProbeStatus.unreachable,
      normalizedUrl: normalizedUrl,
      message:
          'Unable to reach $normalizedUrl. Verify the URL, port, and LAN/Tailscale connection.',
    );
  }

  ServerProbeResult _classifyHandshakeText(String raw, String normalizedUrl) {
    final lower = raw.toLowerCase();
    final isProtocolMismatch = lower.contains('wrong_version_number') ||
        lower.contains('wrong version number') ||
        lower.contains('rx_record_too_long') ||
        lower.contains('record too long') ||
        lower.contains('packet length too long') ||
        lower.contains('unknown protocol') ||
        lower.contains('unexpected message') ||
        lower.contains('not a tls');

    if (isProtocolMismatch && normalizedUrl.startsWith('https://')) {
      final httpSuggestion = normalizedUrl.replaceFirst('https://', 'http://');
      return ServerProbeResult(
        status: ServerProbeStatus.protocolMismatch,
        normalizedUrl: normalizedUrl,
        message:
            'TLS protocol mismatch — this server may speak plain HTTP. Try $httpSuggestion instead.',
      );
    }
    if (isProtocolMismatch) {
      return ServerProbeResult(
        status: ServerProbeStatus.protocolMismatch,
        normalizedUrl: normalizedUrl,
        message:
            'Protocol mismatch connecting to $normalizedUrl. Verify whether the server uses http:// or https://.',
      );
    }

    return ServerProbeResult(
      status: ServerProbeStatus.tlsError,
      normalizedUrl: normalizedUrl,
      message:
          'TLS certificate error verifying $normalizedUrl. Ensure the server presents a trusted certificate.',
    );
  }
}

final serverProbeServiceProvider = Provider<ServerProbeService>(
  (ref) => ServerProbeService(),
);
