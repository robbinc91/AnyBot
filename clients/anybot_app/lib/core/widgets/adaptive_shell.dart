import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../features/chat/state/chat_controller.dart';
import '../auth/auth_state.dart';
import 'quick_switch_dialog.dart';

class NewChatIntent extends Intent {
  const NewChatIntent();
}

class QuickSwitchIntent extends Intent {
  const QuickSwitchIntent();
}

class EscapeIntent extends Intent {
  const EscapeIntent();
}

class _NavDestinationSpec {
  const _NavDestinationSpec({
    required this.route,
    required this.label,
    required this.icon,
    required this.selectedIcon,
  });

  final String route;
  final String label;
  final IconData icon;
  final IconData selectedIcon;
}

List<_NavDestinationSpec> _buildDestinations({required bool isAdmin}) => [
      const _NavDestinationSpec(
        route: '/chat',
        label: 'Chat',
        icon: Icons.chat_bubble_outline,
        selectedIcon: Icons.chat_bubble,
      ),
      const _NavDestinationSpec(
        route: '/rooms',
        label: 'Rooms',
        icon: Icons.groups_outlined,
        selectedIcon: Icons.groups,
      ),
      const _NavDestinationSpec(
        route: '/bots',
        label: 'Bots',
        icon: Icons.smart_toy_outlined,
        selectedIcon: Icons.smart_toy,
      ),
      const _NavDestinationSpec(
        route: '/providers',
        label: 'Providers',
        icon: Icons.hub_outlined,
        selectedIcon: Icons.hub,
      ),
      const _NavDestinationSpec(
        route: '/memories',
        label: 'Memories',
        icon: Icons.psychology_outlined,
        selectedIcon: Icons.psychology,
      ),
      const _NavDestinationSpec(
        route: '/routines',
        label: 'Routines',
        icon: Icons.schedule_outlined,
        selectedIcon: Icons.schedule,
      ),
      const _NavDestinationSpec(
        route: '/mcp',
        label: 'MCP',
        icon: Icons.extension_outlined,
        selectedIcon: Icons.extension,
      ),
      if (isAdmin)
        const _NavDestinationSpec(
          route: '/admin',
          label: 'Admin',
          icon: Icons.admin_panel_settings_outlined,
          selectedIcon: Icons.admin_panel_settings,
        ),
      const _NavDestinationSpec(
        route: '/settings',
        label: 'Settings',
        icon: Icons.settings_outlined,
        selectedIcon: Icons.settings,
      ),
    ];

/// Persistent left NavigationRail shown at >=840dp desktop viewports (AC-12.13).
class DesktopNavRail extends ConsumerWidget {
  const DesktopNavRail({super.key, required this.currentRoute});

  final String currentRoute;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final isAdmin = ref.watch(authControllerProvider.select((s) => s.isAdmin));
    final destinations = _buildDestinations(isAdmin: isAdmin);
    final selectedIdx = destinations.indexWhere(
      (d) => currentRoute == d.route || currentRoute.startsWith('${d.route}/'),
    );

    return Container(
      key: const Key('desktop_navigation_rail'),
      decoration: BoxDecoration(
        border: Border(
          right: BorderSide(
            color: Theme.of(context).colorScheme.outlineVariant,
          ),
        ),
      ),
      child: NavigationRail(
        selectedIndex: selectedIdx >= 0 ? selectedIdx : 0,
        labelType: NavigationRailLabelType.all,
        leading: Padding(
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: FloatingActionButton.small(
            heroTag: 'rail_new_chat',
            tooltip: 'New chat (Ctrl+N)',
            onPressed: () {
              ref.read(chatControllerProvider.notifier).createNewConversation();
              if (currentRoute != '/chat') {
                context.go('/chat');
              }
            },
            child: const Icon(Icons.add),
          ),
        ),
        destinations: [
          for (final d in destinations)
            NavigationRailDestination(
              icon: Icon(d.icon),
              selectedIcon: Icon(d.selectedIcon),
              label: Text(d.label),
            ),
        ],
        onDestinationSelected: (idx) {
          final target = destinations[idx].route;
          if (target != currentRoute) {
            GoRouter.maybeOf(context)?.go(target);
          }
        },
      ),
    );
  }
}

/// Shared keyboard shortcuts wrapper (Ctrl/Cmd+N, Ctrl/Cmd+K, Esc) for AC-12.13.
class AppShortcutsScope extends ConsumerWidget {
  const AppShortcutsScope({
    super.key,
    required this.child,
    this.onEscape,
  });

  final Widget child;
  final VoidCallback? onEscape;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Shortcuts(
      shortcuts: const <ShortcutActivator, Intent>{
        SingleActivator(LogicalKeyboardKey.keyN, control: true):
            NewChatIntent(),
        SingleActivator(LogicalKeyboardKey.keyN, meta: true): NewChatIntent(),
        SingleActivator(LogicalKeyboardKey.keyK, control: true):
            QuickSwitchIntent(),
        SingleActivator(LogicalKeyboardKey.keyK, meta: true):
            QuickSwitchIntent(),
        SingleActivator(LogicalKeyboardKey.escape): EscapeIntent(),
      },
      child: Actions(
        actions: <Type, Action<Intent>>{
          NewChatIntent: CallbackAction<NewChatIntent>(
            onInvoke: (_) {
              ref.read(chatControllerProvider.notifier).createNewConversation();
              if (context.mounted) {
                final router = GoRouter.maybeOf(context);
                if (router != null) {
                  final loc = router.routeInformationProvider.value.uri.path;
                  if (loc != '/chat') router.go('/chat');
                }
              }
              return null;
            },
          ),
          QuickSwitchIntent: CallbackAction<QuickSwitchIntent>(
            onInvoke: (_) {
              if (context.mounted) {
                showQuickSwitchDialog(context);
              }
              return null;
            },
          ),
          EscapeIntent: CallbackAction<EscapeIntent>(
            onInvoke: (_) {
              if (onEscape != null) {
                onEscape!();
              } else if (Navigator.of(context).canPop()) {
                Navigator.of(context).pop();
              }
              return null;
            },
          ),
        },
        child: Focus(
          autofocus: true,
          child: child,
        ),
      ),
    );
  }
}

/// Adaptive Scaffold wrapper for management screens (/bots, /providers, /memories,
/// /routines, /mcp, /admin, /settings). Uses persistent NavigationRail at >=840dp
/// and NavigationDrawer at <840dp.
class ManagementScaffold extends ConsumerWidget {
  const ManagementScaffold({
    super.key,
    required this.currentRoute,
    required this.title,
    required this.body,
    this.actions,
    this.floatingActionButton,
    this.bottom,
  });

  final String currentRoute;
  final String title;
  final Widget body;
  final List<Widget>? actions;
  final Widget? floatingActionButton;
  final PreferredSizeWidget? bottom;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final isWide = MediaQuery.sizeOf(context).width >= 840;
    final isAdmin = ref.watch(authControllerProvider.select((s) => s.isAdmin));
    final destinations = _buildDestinations(isAdmin: isAdmin);

    final scaffold = Scaffold(
      appBar: AppBar(
        title: Text(title),
        bottom: bottom,
        actions: [
          ...?actions,
          if (isWide)
            IconButton(
              tooltip: 'Quick switch (Ctrl+K)',
              onPressed: () => showQuickSwitchDialog(context),
              icon: const Icon(Icons.search),
            ),
        ],
      ),
      drawer: isWide
          ? null
          : Drawer(
              child: SafeArea(
                child: Column(
                  children: [
                    Padding(
                      padding: const EdgeInsets.fromLTRB(16, 16, 16, 8),
                      child: Row(
                        children: [
                          Icon(
                            Icons.auto_awesome,
                            color: Theme.of(context).colorScheme.primary,
                          ),
                          const SizedBox(width: 8),
                          Text(
                            'AnyBot',
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                        ],
                      ),
                    ),
                    const Divider(height: 1),
                    Expanded(
                      child: ListView(
                        padding: const EdgeInsets.symmetric(vertical: 4),
                        children: [
                          for (final d in destinations)
                            ListTile(
                              selected: currentRoute == d.route,
                              leading: Icon(
                                currentRoute == d.route
                                    ? d.selectedIcon
                                    : d.icon,
                              ),
                              title: Text(d.label),
                              onTap: () {
                                Navigator.of(context).pop();
                                if (currentRoute != d.route) {
                                  context.go(d.route);
                                }
                              },
                            ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
      floatingActionButton: floatingActionButton,
      body: isWide
          ? Row(
              children: [
                DesktopNavRail(currentRoute: currentRoute),
                Expanded(child: body),
              ],
            )
          : body,
    );

    return AppShortcutsScope(child: scaffold);
  }
}
