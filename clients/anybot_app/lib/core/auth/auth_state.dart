import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../api/api_client.dart';
import '../api/api_error.dart';
import '../connectivity/connectivity_provider.dart';
import '../share/pending_share.dart';
import '../storage/prefs_store.dart';
import '../storage/secure_token_store.dart';
import 'auth_models.dart';
import 'auth_repository.dart';

enum AuthPhase {
  loading,
  noServer,
  unauthenticated,
  authenticated,
}

class AuthSessionState {
  const AuthSessionState({
    required this.phase,
    this.serverUrl,
    this.previousServerUrl,
    this.setupStatus,
    this.user,
    this.sessionExpiredMessage,
    this.adminNotice,
    this.bootError,
  });

  final AuthPhase phase;
  final String? serverUrl;
  final String? previousServerUrl;
  final SetupStatus? setupStatus;
  final UserModel? user;
  final String? sessionExpiredMessage;
  final String? adminNotice;
  final String? bootError;

  bool get needsSetup => setupStatus?.needsSetup ?? false;
  bool get allowRegistration => setupStatus?.allowRegistration ?? false;
  bool get mustChangePassword => user?.mustChangePassword ?? false;
  bool get isAdmin => user?.isAdmin ?? false;

  AuthSessionState copyWith({
    AuthPhase? phase,
    String? serverUrl,
    bool clearServerUrl = false,
    String? previousServerUrl,
    SetupStatus? setupStatus,
    bool clearSetupStatus = false,
    UserModel? user,
    bool clearUser = false,
    String? sessionExpiredMessage,
    bool clearSessionExpiredMessage = false,
    String? adminNotice,
    bool clearAdminNotice = false,
    String? bootError,
    bool clearBootError = false,
  }) {
    return AuthSessionState(
      phase: phase ?? this.phase,
      serverUrl: clearServerUrl ? null : (serverUrl ?? this.serverUrl),
      previousServerUrl: previousServerUrl ?? this.previousServerUrl,
      setupStatus: clearSetupStatus ? null : (setupStatus ?? this.setupStatus),
      user: clearUser ? null : (user ?? this.user),
      sessionExpiredMessage: clearSessionExpiredMessage
          ? null
          : (sessionExpiredMessage ?? this.sessionExpiredMessage),
      adminNotice: clearAdminNotice ? null : (adminNotice ?? this.adminNotice),
      bootError: clearBootError ? null : (bootError ?? this.bootError),
    );
  }
}

/// Provides the current configured Dio instance for the active server URL.
final apiDioProvider = Provider<Dio>((ref) {
  final serverUrl =
      ref.watch(authControllerProvider.select((s) => s.serverUrl));
  final tokenStore = ref.read(secureTokenStoreProvider);
  if (serverUrl == null || serverUrl.isEmpty) {
    throw StateError('No server URL configured.');
  }
  final dio = createAnyBotDio(
    baseUrl: serverUrl,
    tokenStore: tokenStore,
    onSessionExpired: () {
      ref.read(authControllerProvider.notifier).handleSessionExpired();
    },
    onNetworkError: () {
      ref.read(connectivityStateProvider.notifier).markOffline();
    },
    onAdminForbidden: () {
      ref.read(authControllerProvider.notifier).handleAdminForbidden();
    },
  );
  ref.onDispose(() => dio.close(force: false));
  return dio;
});

final authRepositoryProvider = Provider<AuthRepository>((ref) {
  return AuthRepository(ref.watch(apiDioProvider));
});

/// Incremented whenever the session resets (logout / switch server) so feature
/// providers (chat, bots, providers, etc.) wipe cleanly.
class SessionEpochController extends Notifier<int> {
  @override
  int build() => 0;

  void bump() => state = state + 1;
}

final sessionEpochProvider =
    NotifierProvider<SessionEpochController, int>(SessionEpochController.new);

class AuthController extends Notifier<AuthSessionState> {
  @override
  AuthSessionState build() {
    Future.microtask(bootstrap);
    return const AuthSessionState(phase: AuthPhase.loading);
  }

  Future<void> bootstrap() async {
    final prefs = ref.read(prefsStoreProvider);
    final savedUrl = prefs.getServerUrl();
    if (savedUrl == null) {
      state = const AuthSessionState(phase: AuthPhase.noServer);
      return;
    }

    state = AuthSessionState(phase: AuthPhase.loading, serverUrl: savedUrl);
    final tokenStore = ref.read(secureTokenStoreProvider);
    final dio = createAnyBotDio(
      baseUrl: savedUrl,
      tokenStore: tokenStore,
      onSessionExpired: handleSessionExpired,
      onNetworkError: () {
        ref.read(connectivityStateProvider.notifier).markOffline();
      },
      onAdminForbidden: handleAdminForbidden,
    );

    try {
      final repo = AuthRepository(dio);
      final setupStatus = await repo.getSetupStatus();
      final accessToken = await tokenStore.readAccessToken();
      final refreshToken = await tokenStore.readRefreshToken();

      if (accessToken == null && refreshToken == null) {
        state = AuthSessionState(
          phase: AuthPhase.unauthenticated,
          serverUrl: savedUrl,
          setupStatus: setupStatus,
        );
        return;
      }

      try {
        final user = await repo.getMe();
        state = AuthSessionState(
          phase: AuthPhase.authenticated,
          serverUrl: savedUrl,
          setupStatus: setupStatus,
          user: user,
        );
      } on ApiException catch (e) {
        if (e.isUnauthorized && e.isTransientRefreshError) {
          // Refresh failed transiently (network/timeout/5xx): tokens are kept
          // (§15.4 #6). Surface the reconnect/offline state instead of /login.
          ref.read(connectivityStateProvider.notifier).markOffline();
          state = AuthSessionState(
            phase: AuthPhase.noServer,
            previousServerUrl: savedUrl,
            setupStatus: setupStatus,
            bootError:
                'Could not reach the server to restore your session. Your sign-in is saved. Retry when the server is reachable.',
          );
        } else if (e.isUnauthorized) {
          await tokenStore.clearTokens();
          state = AuthSessionState(
            phase: AuthPhase.unauthenticated,
            serverUrl: savedUrl,
            setupStatus: setupStatus,
            sessionExpiredMessage: 'Your session expired. Please sign in again.',
          );
        } else {
          // Transient network/5xx error: keep tokens intact (§15.4 #6)!
          ref.read(connectivityStateProvider.notifier).markOffline();
          state = AuthSessionState(
            phase: AuthPhase.unauthenticated,
            serverUrl: savedUrl,
            setupStatus: setupStatus,
            bootError: e.message,
          );
        }
      }
    } on ApiException catch (e) {
      // Server unreachable at startup — allow retry or switch server without deleting tokens.
      ref.read(connectivityStateProvider.notifier).markOffline();
      state = AuthSessionState(
        phase: AuthPhase.noServer,
        previousServerUrl: savedUrl,
        bootError: e.message,
      );
    } finally {
      dio.close(force: false);
    }
  }

  /// Called after ServerSetupScreen gets a healthy 200 /api/v1/health + setup-status.
  Future<void> setConfiguredServer({
    required String serverUrl,
    required SetupStatus setupStatus,
  }) async {
    await ref.read(prefsStoreProvider).setServerUrl(serverUrl);
    ref.read(connectivityStateProvider.notifier).markOnline();
    state = AuthSessionState(
      phase: AuthPhase.unauthenticated,
      serverUrl: serverUrl,
      previousServerUrl: serverUrl,
      setupStatus: setupStatus,
    );
  }

  Future<void> applyTokenResponse(TokenResponse tokenResponse) async {
    await ref.read(secureTokenStoreProvider).saveTokens(
          accessToken: tokenResponse.accessToken,
          refreshToken: tokenResponse.refreshToken,
        );
    ref.read(connectivityStateProvider.notifier).markOnline();
    state = state.copyWith(
      phase: AuthPhase.authenticated,
      user: tokenResponse.user,
      setupStatus: SetupStatus(
        needsSetup: false,
        allowRegistration: state.allowRegistration,
      ),
      clearSessionExpiredMessage: true,
      clearBootError: true,
    );
  }

  Future<void> refreshSetupStatus() async {
    final serverUrl = state.serverUrl;
    if (serverUrl == null) return;
    try {
      final status = await ref.read(authRepositoryProvider).getSetupStatus();
      state = state.copyWith(setupStatus: status);
    } catch (_) {
      // Best-effort refresh.
    }
  }

  Future<void> refreshMe() async {
    if (state.phase != AuthPhase.authenticated) return;
    try {
      final user = await ref.read(authRepositoryProvider).getMe();
      state = state.copyWith(user: user);
    } catch (_) {
      // Best-effort refresh.
    }
  }

  void handleSessionExpired() {
    if (state.phase == AuthPhase.noServer) return;
    ref.read(pendingShareProvider.notifier).clear();
    ref.read(sessionEpochProvider.notifier).bump();
    state = state.copyWith(
      phase: AuthPhase.unauthenticated,
      clearUser: true,
      sessionExpiredMessage: 'Your session expired. Please sign in again.',
    );
  }

  Future<void> handleAdminForbidden() async {
    if (state.phase != AuthPhase.authenticated) return;
    UserModel? refreshed;
    try {
      refreshed = await ref.read(authRepositoryProvider).getMe();
    } catch (_) {
      // Server explicitly returned 403 on /api/v1/admin/* — demote locally
      // so the router redirects away from /admin cleanly (§15.4 #21).
      refreshed = state.user?.copyWith(role: 'user');
    }
    state = state.copyWith(
      user: refreshed ?? state.user?.copyWith(role: 'user'),
      adminNotice: 'You no longer have administrator access.',
    );
  }

  void clearAdminNotice() {
    state = state.copyWith(clearAdminNotice: true);
  }

  void clearSessionExpiredMessage() {
    state = state.copyWith(clearSessionExpiredMessage: true);
  }

  /// Logs out of the current server (best-effort revoke), clears tokens,
  /// pending share, and resets feature providers. Keeps server URL.
  Future<void> logout() async {
    final serverUrl = state.serverUrl;
    final tokenStore = ref.read(secureTokenStoreProvider);
    final refreshToken = await tokenStore.readRefreshToken();

    if (serverUrl != null && refreshToken != null) {
      final dio = createAnyBotDio(baseUrl: serverUrl, tokenStore: tokenStore);
      try {
        await AuthRepository(dio).logout(refreshToken: refreshToken);
      } finally {
        dio.close(force: false);
      }
    }

    await tokenStore.clearTokens();
    ref.read(pendingShareProvider.notifier).clear();
    ref.read(sessionEpochProvider.notifier).bump();

    SetupStatus? setupStatus = state.setupStatus;
    if (serverUrl != null) {
      final dio = createAnyBotDio(baseUrl: serverUrl, tokenStore: tokenStore);
      try {
        setupStatus = await AuthRepository(dio).getSetupStatus();
      } catch (_) {
        // Keep previous setupStatus if unreachable.
      } finally {
        dio.close(force: false);
      }
    }

    state = AuthSessionState(
      phase: AuthPhase.unauthenticated,
      serverUrl: serverUrl,
      previousServerUrl: serverUrl,
      setupStatus: setupStatus,
    );
  }

  /// Switch Server (§15.4 #8): best-effort logout on old server, wipe tokens,
  /// clear pending share and cached providers, navigate to /server with old URL pre-filled.
  Future<void> switchServer() async {
    final oldUrl = state.serverUrl ?? state.previousServerUrl;
    final tokenStore = ref.read(secureTokenStoreProvider);
    final refreshToken = await tokenStore.readRefreshToken();

    if (oldUrl != null && refreshToken != null) {
      final dio = createAnyBotDio(baseUrl: oldUrl, tokenStore: tokenStore);
      try {
        await AuthRepository(dio).logout(refreshToken: refreshToken);
      } finally {
        dio.close(force: false);
      }
    }

    await tokenStore.clearTokens();
    await ref.read(prefsStoreProvider).clearServerUrl();
    ref.read(pendingShareProvider.notifier).clear();
    ref.read(sessionEpochProvider.notifier).bump();

    state = AuthSessionState(
      phase: AuthPhase.noServer,
      previousServerUrl: oldUrl,
    );
  }
}

final authControllerProvider =
    NotifierProvider<AuthController, AuthSessionState>(AuthController.new);
