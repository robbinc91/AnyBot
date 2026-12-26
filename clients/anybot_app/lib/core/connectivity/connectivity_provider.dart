import 'dart:async';

import 'package:connectivity_plus/connectivity_plus.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

enum ConnectionBannerState {
  online,
  offline,
  reconnecting,
  recovered,
}

class ConnectivityController extends Notifier<ConnectionBannerState> {
  StreamSubscription<List<ConnectivityResult>>? _sub;
  Timer? _recoverTimer;

  @override
  ConnectionBannerState build() {
    ref.onDispose(() {
      _sub?.cancel();
      _recoverTimer?.cancel();
    });
    _listen();
    return ConnectionBannerState.online;
  }

  void _listen() {
    try {
      final connectivity = Connectivity();
      _sub = connectivity.onConnectivityChanged.listen((results) {
        final hasNet = results.any((r) => r != ConnectivityResult.none);
        if (!hasNet) {
          _recoverTimer?.cancel();
          state = ConnectionBannerState.offline;
        } else if (state == ConnectionBannerState.offline ||
            state == ConnectionBannerState.reconnecting) {
          markRecovered();
        }
      });
    } catch (_) {
      // Plugin may be unimplemented in widget tests.
    }
  }

  void markOffline() {
    _recoverTimer?.cancel();
    state = ConnectionBannerState.offline;
  }

  void markReconnecting() {
    _recoverTimer?.cancel();
    state = ConnectionBannerState.reconnecting;
  }

  void markRecovered() {
    _recoverTimer?.cancel();
    if (state == ConnectionBannerState.online) return;
    state = ConnectionBannerState.recovered;
    _recoverTimer = Timer(const Duration(seconds: 3), () {
      state = ConnectionBannerState.online;
    });
  }

  void markOnline() {
    _recoverTimer?.cancel();
    state = ConnectionBannerState.online;
  }
}

final connectivityStateProvider =
    NotifierProvider<ConnectivityController, ConnectionBannerState>(
  ConnectivityController.new,
);
