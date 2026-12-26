import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../features/admin/admin_screen.dart';
import '../../features/auth/change_password_screen.dart';
import '../../features/auth/login_screen.dart';
import '../../features/auth/register_screen.dart';
import '../../features/auth/setup_admin_screen.dart';
import '../../features/bots/bots_screen.dart';
import '../../features/chat/chat_screen.dart';
import '../../features/mcp/mcp_screen.dart';
import '../../features/memories/memories_screen.dart';
import '../../features/providers/providers_screen.dart';
import '../../features/rooms/rooms_screen.dart';
import '../../features/routines/routines_screen.dart';
import '../../features/server_setup/server_setup_screen.dart';
import '../../features/settings/settings_screen.dart';
import '../auth/auth_state.dart';

/// Pure redirect logic extracted for direct unit testing.
String? computeAuthRedirect({
  required AuthSessionState auth,
  required String location,
}) {
  switch (auth.phase) {
    case AuthPhase.loading:
      return location == '/loading' ? null : '/loading';

    case AuthPhase.noServer:
      return location == '/server' ? null : '/server';

    case AuthPhase.unauthenticated:
      if (auth.needsSetup) {
        return location == '/setup' ? null : '/setup';
      }
      if (location == '/register' && auth.allowRegistration) {
        return null;
      }
      return location == '/login' ? null : '/login';

    case AuthPhase.authenticated:
      if (auth.mustChangePassword) {
        return location == '/change-password' ? null : '/change-password';
      }
      if (location == '/loading' ||
          location == '/server' ||
          location == '/login' ||
          location == '/setup' ||
          location == '/register' ||
          location == '/change-password') {
        return '/chat';
      }
      if (location.startsWith('/admin') && !auth.isAdmin) {
        return '/chat';
      }
      return null;
  }
}

final appRouterProvider = Provider<GoRouter>((ref) {
  final refreshNotifier = ValueNotifier<int>(0);
  ref.listen<AuthSessionState>(authControllerProvider, (_, _) {
    refreshNotifier.value++;
  });
  ref.onDispose(refreshNotifier.dispose);

  return GoRouter(
    initialLocation: '/loading',
    refreshListenable: refreshNotifier,
    redirect: (context, state) {
      final auth = ref.read(authControllerProvider);
      return computeAuthRedirect(auth: auth, location: state.matchedLocation);
    },
    routes: [
      GoRoute(
        path: '/loading',
        builder: (_, _) => const Scaffold(
          body: Center(child: CircularProgressIndicator()),
        ),
      ),
      GoRoute(
        path: '/server',
        builder: (_, _) => const ServerSetupScreen(),
      ),
      GoRoute(
        path: '/setup',
        builder: (_, _) => const SetupAdminScreen(),
      ),
      GoRoute(
        path: '/login',
        builder: (_, _) => const LoginScreen(),
      ),
      GoRoute(
        path: '/register',
        builder: (_, _) => const RegisterScreen(),
      ),
      GoRoute(
        path: '/change-password',
        builder: (_, _) => const ChangePasswordScreen(forced: true),
      ),
      GoRoute(
        path: '/chat',
        builder: (_, state) => ChatScreen(
          initialConversationId: state.uri.queryParameters['conversationId'],
        ),
      ),
      GoRoute(
        path: '/settings',
        builder: (_, _) => const SettingsScreen(),
      ),
      GoRoute(
        path: '/settings/change-password',
        builder: (_, _) => const ChangePasswordScreen(forced: false),
      ),
      GoRoute(
        path: '/rooms',
        builder: (_, _) => const RoomsScreen(),
      ),
      GoRoute(
        path: '/rooms/:roomId',
        builder: (_, state) => RoomsScreen(
          initialRoomId: state.pathParameters['roomId'],
        ),
      ),
      GoRoute(
        path: '/bots',
        builder: (_, _) => const BotsScreen(),
      ),
      GoRoute(
        path: '/providers',
        builder: (_, _) => const ProvidersScreen(),
      ),
      GoRoute(
        path: '/memories',
        builder: (_, _) => const MemoriesScreen(),
      ),
      GoRoute(
        path: '/routines',
        builder: (_, _) => const RoutinesScreen(),
      ),
      GoRoute(
        path: '/mcp',
        builder: (_, _) => const McpScreen(),
      ),
      GoRoute(
        path: '/admin',
        builder: (_, _) => const AdminScreen(),
      ),
    ],
  );
});
