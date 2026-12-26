import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../features/chat/state/chat_controller.dart';
import '../auth/auth_state.dart';

class _QuickItem {
  const _QuickItem({
    required this.label,
    required this.subtitle,
    required this.icon,
    required this.group,
    required this.onSelect,
  });

  final String label;
  final String subtitle;
  final IconData icon;
  final String group;
  final void Function(BuildContext context) onSelect;
}

/// Quick Switch / Search modal triggered by Ctrl+K / Cmd+K (AC-12.13).
Future<void> showQuickSwitchDialog(BuildContext context) {
  return showDialog<void>(
    context: context,
    builder: (_) => const QuickSwitchDialog(),
  );
}

class QuickSwitchDialog extends ConsumerStatefulWidget {
  const QuickSwitchDialog({super.key});

  @override
  ConsumerState<QuickSwitchDialog> createState() => _QuickSwitchDialogState();
}

class _QuickSwitchDialogState extends ConsumerState<QuickSwitchDialog> {
  final _queryCtrl = TextEditingController();
  String _query = '';

  @override
  void dispose() {
    _queryCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final chat = ref.watch(chatControllerProvider);
    final auth = ref.watch(authControllerProvider);
    final q = _query.trim().toLowerCase();

    final items = <_QuickItem>[
      _QuickItem(
        label: 'Chat',
        subtitle: 'Streaming conversations',
        icon: Icons.chat_bubble_outline,
        group: 'Navigation',
        onSelect: (ctx) => ctx.go('/chat'),
      ),
      _QuickItem(
        label: 'Rooms',
        subtitle: 'Multi-bot group chat rooms',
        icon: Icons.groups_outlined,
        group: 'Navigation',
        onSelect: (ctx) => ctx.go('/rooms'),
      ),
      _QuickItem(
        label: 'Bots',
        subtitle: 'Custom bots, prompts, and tools',
        icon: Icons.smart_toy_outlined,
        group: 'Navigation',
        onSelect: (ctx) => ctx.go('/bots'),
      ),
      _QuickItem(
        label: 'Providers',
        subtitle: 'LLM endpoints & API keys',
        icon: Icons.hub_outlined,
        group: 'Navigation',
        onSelect: (ctx) => ctx.go('/providers'),
      ),
      _QuickItem(
        label: 'Memories',
        subtitle: 'Persistent global & bot memories',
        icon: Icons.psychology_outlined,
        group: 'Navigation',
        onSelect: (ctx) => ctx.go('/memories'),
      ),
      _QuickItem(
        label: 'Routines',
        subtitle: 'Scheduled prompts & run history',
        icon: Icons.schedule_outlined,
        group: 'Navigation',
        onSelect: (ctx) => ctx.go('/routines'),
      ),
      _QuickItem(
        label: 'MCP Servers',
        subtitle: 'Model Context Protocol tools',
        icon: Icons.extension_outlined,
        group: 'Navigation',
        onSelect: (ctx) => ctx.go('/mcp'),
      ),
      if (auth.isAdmin)
        _QuickItem(
          label: 'Admin',
          subtitle: 'Users, server settings & health',
          icon: Icons.admin_panel_settings_outlined,
          group: 'Navigation',
          onSelect: (ctx) => ctx.go('/admin'),
        ),
      _QuickItem(
        label: 'Settings',
        subtitle: 'Theme, password & server',
        icon: Icons.settings_outlined,
        group: 'Navigation',
        onSelect: (ctx) => ctx.go('/settings'),
      ),
      for (final bot in chat.bots)
        _QuickItem(
          label: bot.name,
          subtitle: bot.modelId ?? bot.description ?? 'Start new chat with bot',
          icon: Icons.auto_awesome_outlined,
          group: 'Bots',
          onSelect: (ctx) {
            final ctrl = ref.read(chatControllerProvider.notifier);
            ctrl.setSelectedBot(bot.id);
            ctrl.createNewConversation(botId: bot.id);
            ctx.go('/chat');
          },
        ),
      for (final conv in chat.conversations)
        _QuickItem(
          label: conv.title,
          subtitle: conv.modelIdOverride ?? 'Conversation',
          icon: Icons.forum_outlined,
          group: 'Conversations',
          onSelect: (ctx) {
            ref.read(chatControllerProvider.notifier).selectConversation(conv.id);
            ctx.go('/chat');
          },
        ),
    ].where((item) {
      if (q.isEmpty) return true;
      return item.label.toLowerCase().contains(q) ||
          item.subtitle.toLowerCase().contains(q) ||
          item.group.toLowerCase().contains(q);
    }).toList();

    return Dialog(
      key: const Key('quick_switch_dialog'),
      insetPadding: const EdgeInsets.symmetric(horizontal: 24, vertical: 48),
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 520, maxHeight: 480),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 8, 8),
              child: Row(
                children: [
                  const Icon(Icons.search, size: 20),
                  const SizedBox(width: 10),
                  Expanded(
                    child: TextField(
                      key: const Key('quick_switch_input'),
                      controller: _queryCtrl,
                      autofocus: true,
                      decoration: const InputDecoration(
                        hintText: 'Jump to conversation, bot, or page...',
                        border: InputBorder.none,
                        enabledBorder: InputBorder.none,
                        focusedBorder: InputBorder.none,
                        isDense: true,
                      ),
                      onChanged: (v) => setState(() => _query = v),
                      onSubmitted: (_) {
                        if (items.isNotEmpty) {
                          final first = items.first;
                          Navigator.of(context).pop();
                          first.onSelect(context);
                        }
                      },
                    ),
                  ),
                  IconButton(
                    tooltip: 'Close (Esc)',
                    icon: const Icon(Icons.close, size: 18),
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
            ),
            const Divider(height: 1),
            Flexible(
              child: items.isEmpty
                  ? const Padding(
                      padding: EdgeInsets.all(24),
                      child: Text('No matches found.'),
                    )
                  : ListView.builder(
                      shrinkWrap: true,
                      itemCount: items.length,
                      itemBuilder: (context, index) {
                        final item = items[index];
                        return ListTile(
                          dense: true,
                          leading: Icon(item.icon, size: 20),
                          title: Text(
                            item.label,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                          subtitle: Text(
                            item.subtitle,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                          trailing: Text(
                            item.group,
                            style: Theme.of(context).textTheme.labelSmall,
                          ),
                          onTap: () {
                            Navigator.of(context).pop();
                            item.onSelect(context);
                          },
                        );
                      },
                    ),
            ),
            const Divider(height: 1),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
              child: Row(
                children: [
                  Text(
                    'Enter to open • Esc to close',
                    style: Theme.of(context).textTheme.labelSmall?.copyWith(
                          color: Theme.of(context).colorScheme.onSurfaceVariant,
                        ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
