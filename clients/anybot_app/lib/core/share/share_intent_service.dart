import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'pending_share.dart';

/// Listens to Android ACTION_SEND / ACTION_SEND_MULTIPLE share payloads
/// bridged by MainActivity.kt via MethodChannel.
class ShareIntentService {
  ShareIntentService(this._ref);

  static const _channel = MethodChannel('com.anybot.anybot_app/share');
  final Ref _ref;
  bool _initialized = false;

  Future<void> init() async {
    if (_initialized) return;
    _initialized = true;
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) {
      return;
    }
    _channel.setMethodCallHandler(_handleCall);
    try {
      final initial =
          await _channel.invokeMethod<Map<Object?, Object?>>('getInitialShare');
      if (initial != null) {
        _ingest(initial);
      }
    } on PlatformException {
      // Host platform channel unavailable (e.g. unit tests).
    } on MissingPluginException {
      // Ignore when running outside Android embedding.
    }
  }

  Future<void> _handleCall(MethodCall call) async {
    if (call.method == 'onShareReceived' && call.arguments is Map) {
      _ingest(call.arguments as Map<Object?, Object?>);
    }
  }

  void _ingest(Map<Object?, Object?> map) {
    final payload = PendingSharePayload.fromMap(map);
    if (!payload.isEmpty) {
      _ref.read(pendingShareProvider.notifier).setPending(payload);
    }
  }
}

final shareIntentServiceProvider = Provider<ShareIntentService>(
  (ref) => ShareIntentService(ref),
);
