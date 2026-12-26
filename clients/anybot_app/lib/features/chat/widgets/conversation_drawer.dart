import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/auth/auth_state.dart';
import '../models/conversation.dart';
import '../state/chat_controller.dart';

class ConversationSidebar extends ConsumerStatefulWidget {
  const ConversationSidebar({
    super.key,
    this.closeOnSelect = false,
  });

  final bool closeOnSelect;

  @override
  ConsumerState<ConversationSidebar> createState() => _ConversationSidebarState();
}

class _ConversationSidebarState extends ConsumerState<ConversationSidebar> {
  final _searchCtrl = TextEditingController();

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  void _maybeCloseDrawer() {
    if (widget.closeOnSelect) {
      Navigator.of(context).maybePop();
    }
  }

  Future<void> _renameDialog(ConversationModel conv) async {
    final ctrl = TextEditingController(text: conv.title);
    final newTitle = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Rename conversation'),
        content: TextField(
          controller: ctrl,
          autofocus: true,
          decoration: const InputDecoration(labelText: 'Title'),
          onSubmitted: (v) => Navigator.pop(ctx, v),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    ctrl.dispose();
    if (newTitle != null && newTitle.trim().isNotEmpty) {
      await ref
          .read(chatControllerProvider.notifier)
          .renameConversation(conv.id, newTitle);
    }
  }

  Future<void> _deleteDialog(ConversationModel conv) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete conversation?'),
        content: Text('Delete "${conv.title}"? This cannot be undone.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: Theme.of(ctx).colorScheme.error,
              foregroundColor: Theme.of(ctx).colorScheme.onError,
            ),
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (ok == true) {
      await ref.read(chatControllerProvider.notifier).deleteConversation(conv.id);
    }
  }

  @override
  Widget build(BuildContext context) {
    final chat = ref.watch(chatControllerProvider);
    final auth = ref.watch(authControllerProvider);
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;

    return SafeArea(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 8, 8),
            child: Row(
              children: [
                Icon(Icons.smart_toy_outlined, color: scheme.primary),
                const SizedBox(width: 8),
                Text(
                  'AnyBot',
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const Spacer(),
                IconButton(
                  tooltip: 'New chat',
                  onPressed: () async {
                    await ref
                        .read(chatControllerProvider.notifier)
                        .createNewConversation();
                    _maybeCloseDrawer();
                  },
                  icon: const Icon(Icons.edit_square),
                ),
              ],
            ),
          ),

          if (chat.bots.isNotEmpty)
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
              child: DropdownButtonFormField<String>(
                initialValue: chat.activeBot?.id,
                isDense: true,
                decoration: const InputDecoration(
                  labelText: 'Bot',
                  contentPadding: EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                ),
                items: chat.bots
                    .map(
                      (b) => DropdownMenuItem(
                        value: b.id,
                        child: Text(b.name, overflow: TextOverflow.ellipsis),
                      ),
                    )
                    .toList(),
                onChanged: (botId) {
                  if (botId != null) {
                    ref.read(chatControllerProvider.notifier).setSelectedBot(botId);
                  }
                },
              ),
            ),

          Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 6),
            child: TextField(
              controller: _searchCtrl,
              decoration: InputDecoration(
                hintText: 'Search chats...',
                isDense: true,
                prefixIcon: const Icon(Icons.search, size: 18),
                suffixIcon: _searchCtrl.text.isNotEmpty
                    ? IconButton(
                        icon: const Icon(Icons.clear, size: 16),
                        onPressed: () {
                          _searchCtrl.clear();
                          ref
                              .read(chatControllerProvider.notifier)
                              .refreshConversations(query: '');
                          setState(() {});
                        },
                      )
                    : null,
              ),
              onChanged: (val) {
                setState(() {});
                ref
                    .read(chatControllerProvider.notifier)
                    .refreshConversations(query: val);
              },
            ),
          ),

          Expanded(
            child: chat.conversations.isEmpty
                ? Center(
                    child: Text(
                      'No conversations yet',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  )
                : ListView.builder(
                    itemCount: chat.conversations.length,
                    itemBuilder: (context, index) {
                      final conv = chat.conversations[index];
                      final selected = conv.id == chat.selectedConversationId;
                      return ListTile(
                        dense: true,
                        selected: selected,
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(8),
                        ),
                        contentPadding: const EdgeInsets.only(left: 14, right: 4),
                        title: Text(
                          conv.title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        onTap: () {
                          ref
                              .read(chatControllerProvider.notifier)
                              .selectConversation(conv.id);
                          _maybeCloseDrawer();
                        },
                        trailing: PopupMenuButton<String>(
                          iconSize: 18,
                          onSelected: (action) {
                            if (action == 'rename') _renameDialog(conv);
                            if (action == 'delete') _deleteDialog(conv);
                          },
                          itemBuilder: (_) => const [
                            PopupMenuItem(value: 'rename', child: Text('Rename')),
                            PopupMenuItem(value: 'delete', child: Text('Delete')),
                          ],
                        ),
                      );
                    },
                  ),
          ),

          const Divider(height: 1),
          _NavItem(
            icon: Icons.smart_toy_outlined,
            label: 'Bots',
            onTap: () {
              _maybeCloseDrawer();
              context.push('/bots');
            },
          ),
          _NavItem(
            icon: Icons.hub_outlined,
            label: 'Providers',
            onTap: () {
              _maybeCloseDrawer();
              context.push('/providers');
            },
          ),
          _NavItem(
            icon: Icons.psychology_outlined,
            label: 'Memories',
            onTap: () {
              _maybeCloseDrawer();
              context.push('/memories');
            },
          ),
          _NavItem(
            icon: Icons.schedule_outlined,
            label: 'Routines',
            onTap: () {
              _maybeCloseDrawer();
              context.push('/routines');
            },
          ),
          _NavItem(
            icon: Icons.extension_outlined,
            label: 'MCP Servers',
            onTap: () {
              _maybeCloseDrawer();
              context.push('/mcp');
            },
          ),
          if (auth.isAdmin)
            _NavItem(
              icon: Icons.admin_panel_settings_outlined,
              label: 'Admin',
              onTap: () {
                _maybeCloseDrawer();
                context.push('/admin');
              },
            ),
          _NavItem(
            icon: Icons.settings_outlined,
            label: 'Settings',
            onTap: () {
              _maybeCloseDrawer();
              context.push('/settings');
            },
          ),
          const SizedBox(height: 4),
        ],
      ),
    );
  }
}

class _NavItem extends StatelessWidget {
  const _NavItem({
    required this.icon,
    required this.label,
    required this.onTap,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return ListTile(
      dense: true,
      visualDensity: VisualDensity.compact,
      leading: Icon(icon, size: 19),
      title: Text(label),
      onTap: onTap,
    );
  }
}
