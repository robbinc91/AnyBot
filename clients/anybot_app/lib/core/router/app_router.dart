import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../features/auth/change_password_screen.dart';
import '../../features/auth/login_screen.dart';
import '../../features/auth/register_screen.dart';
import '../../features/auth/setup_admin_screen.dart';
import '../../features/chat/chat_screen.dart';
import '../../features/placeholders/feature_stub_screen.dart';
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
        builder: (_, _) => const ChatScreen(),
      ),
      GoRoute(
        path: '/settings',
        builder: (_, _) => const SettingsScreen(),
      ),
      GoRoute(
        path: '/settings/change-password',
        builder: (_, _) => const ChangePasswordScreen(forced: false),
      ),
      // M3-FE-2 management routes
      GoRoute(
        path: '/bots',
        builder: (_, _) => const FeatureStubScreen(
          title: 'Bots',
          icon: Icons.smart_toy_outlined,
          description: 'Create and customize bots, system prompts, and enabled tools.',
        ),
      ),
      GoRoute(
        path: '/providers',
        builder: (_, _) => const FeatureStubScreen(
          title: 'LLM Providers',
          icon: Icons.hub_outlined,
          description: 'Configure OpenAI, Anthropic, xAI, Ollama, and OpenAI-compatible endpoints.',
        ),
      ),
      GoRoute(
        path: '/memories',
        builder: (_, _) => const FeatureStubScreen(
          title: 'Memories',
          icon: Icons.psychology_outlined,
          description: 'Browse, search, edit, and clear persistent memories.',
        ),
      ),
      GoRoute(
        path: '/routines',
        builder: (_, _) => const FeatureStubScreen(
          title: 'Routines',
          icon: Icons.schedule_outlined,
          description: 'Manage scheduled prompts and view execution history.',
        ),
      ),
      GoRoute(
        path: '/mcp',
        builder: (_, _) => const FeatureStubScreen(
          title: 'MCP Servers',
          icon: Icons.extension_outlined,
          description: 'Connect and manage Model Context Protocol tool servers.',
        ),
      ),
      GoRoute(
        path: '/admin',
        builder: (_, _) => const FeatureStubScreen(
          title: 'Admin',
          icon: Icons.admin_panel_settings_outlined,
          description: 'Manage users, server settings, and system health.',
        ),
      ),
    ],
  );
});
