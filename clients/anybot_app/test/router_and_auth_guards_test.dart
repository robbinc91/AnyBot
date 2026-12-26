import 'package:anybot_app/core/auth/auth_models.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/core/router/app_router.dart';
import 'package:anybot_app/core/share/pending_share.dart';
import 'package:anybot_app/core/storage/prefs_store.dart';
import 'package:anybot_app/core/storage/secure_token_store.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

UserModel _user({
  String role = 'user',
  bool mustChangePassword = false,
}) =>
    UserModel(
      id: 'u-1',
      email: 'a@b.com',
      username: 'alice',
      role: role,
      isActive: true,
      mustChangePassword: mustChangePassword,
      timezone: 'UTC',
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  group('computeAuthRedirect', () {
    test('loading and noServer force /loading and /server', () {
      expect(
        computeAuthRedirect(
          auth: const AuthSessionState(phase: AuthPhase.loading),
          location: '/chat',
        ),
        '/loading',
      );
      expect(
        computeAuthRedirect(
          auth: const AuthSessionState(phase: AuthPhase.noServer),
          location: '/chat',
        ),
        '/server',
      );
      expect(
        computeAuthRedirect(
          auth: const AuthSessionState(phase: AuthPhase.noServer),
          location: '/server',
        ),
        isNull,
      );
    });

    test('unauthenticated routes to /setup when needsSetup, else /login (and /register when enabled)', () {
      expect(
        computeAuthRedirect(
          auth: const AuthSessionState(
            phase: AuthPhase.unauthenticated,
            setupStatus: SetupStatus(needsSetup: true, allowRegistration: false),
          ),
          location: '/login',
        ),
        '/setup',
      );
      expect(
        computeAuthRedirect(
          auth: const AuthSessionState(
            phase: AuthPhase.unauthenticated,
            setupStatus: SetupStatus(needsSetup: false, allowRegistration: false),
          ),
          location: '/register',
        ),
        '/login',
      );
      expect(
        computeAuthRedirect(
          auth: const AuthSessionState(
            phase: AuthPhase.unauthenticated,
            setupStatus: SetupStatus(needsSetup: false, allowRegistration: true),
          ),
          location: '/register',
        ),
        isNull,
      );
    });

    test('authenticated with mustChangePassword blocks all routes until changed', () {
      final auth = AuthSessionState(
        phase: AuthPhase.authenticated,
        user: _user(mustChangePassword: true),
      );
      expect(computeAuthRedirect(auth: auth, location: '/chat'), '/change-password');
      expect(computeAuthRedirect(auth: auth, location: '/settings'), '/change-password');
      expect(computeAuthRedirect(auth: auth, location: '/change-password'), isNull);
    });

    test('admin route guard restricts non-admin and permits admin', () {
      final regularUser = AuthSessionState(
        phase: AuthPhase.authenticated,
        user: _user(role: 'user'),
      );
      final adminUser = AuthSessionState(
        phase: AuthPhase.authenticated,
        user: _user(role: 'admin'),
      );
      expect(computeAuthRedirect(auth: regularUser, location: '/admin'), '/chat');
      expect(computeAuthRedirect(auth: adminUser, location: '/admin'), isNull);
      expect(computeAuthRedirect(auth: adminUser, location: '/login'), '/chat');
    });
  });

  test('pendingShareProvider survives login/password-change and clears on switchServer', () async {
    SharedPreferences.setMockInitialValues({'anybot_server_url': 'https://old.anybot.test'});
    final prefs = await SharedPreferences.getInstance();
    final tokenStore = MemoryTokenStore(accessToken: 'tok', refreshToken: 'ref');

    final container = ProviderContainer(
      overrides: [
        prefsStoreProvider.overrideWithValue(PrefsStore(prefs)),
        secureTokenStoreProvider.overrideWithValue(tokenStore),
      ],
    );
    addTearDown(container.dispose);

    // Incoming Android ACTION_SEND text while logged out
    container.read(pendingShareProvider.notifier).setPending(
          const PendingSharePayload(text: 'Shared snippet from another app'),
        );

    final authCtrl = container.read(authControllerProvider.notifier);
    // Simulate login with must_change_password = true
    await authCtrl.applyTokenResponse(
      TokenResponse(
        accessToken: 'a1',
        refreshToken: 'r1',
        tokenType: 'bearer',
        expiresIn: 900,
        user: _user(mustChangePassword: true),
      ),
    );
    expect(container.read(pendingShareProvider)?.text, 'Shared snippet from another app');

    // Simulate forced password change completion
    await authCtrl.applyTokenResponse(
      TokenResponse(
        accessToken: 'a2',
        refreshToken: 'r2',
        tokenType: 'bearer',
        expiresIn: 900,
        user: _user(mustChangePassword: false),
      ),
    );
    expect(container.read(pendingShareProvider)?.text, 'Shared snippet from another app');

    final epochBefore = container.read(sessionEpochProvider);
    await authCtrl.switchServer();

    expect(container.read(pendingShareProvider), isNull);
    expect(tokenStore.accessToken, isNull);
    expect(tokenStore.refreshToken, isNull);
    expect(prefs.getString('anybot_server_url'), isNull);
    expect(container.read(authControllerProvider).phase, AuthPhase.noServer);
    expect(container.read(sessionEpochProvider), epochBefore + 1);
  });
}
