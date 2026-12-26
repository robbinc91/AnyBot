import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../models/file_record.dart';
import '../state/chat_controller.dart';

/// Collapsible right Details / Inspector panel shown on >=840dp desktop chat (AC-12.13).
/// Displays active bot info, attached/generated files, and pending tool approvals.
class ChatInspectorPanel extends ConsumerWidget {
  const ChatInspectorPanel({
    super.key,
    required this.onClose,
    required this.onDownloadFile,
  });

  final VoidCallback onClose;
  final Future<void> Function(String fileId, String? fileName) onDownloadFile;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final scheme = Theme.of(context).colorScheme;
    final chat = ref.watch(chatControllerProvider);
    final bot = chat.activeBot;
    final conv = chat.selectedConversation;

    // Collect unique files across all messages in the active conversation.
    final filesById = <String, FileRecordModel>{};
    for (final msg in chat.messages) {
      for (final f in msg.files) {
        filesById[f.id] = f;
      }
    }
    final files = filesById.values.toList();
    final pendingApprovals =
        chat.pendingApprovals.where((a) => a.isPending).toList();

    return Container(
      key: const Key('chat_inspector_panel'),
      width: 300,
      decoration: BoxDecoration(
        color: scheme.surface,
        border: Border(
          left: BorderSide(color: scheme.outlineVariant),
        ),
      ),
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 8, 10),
            child: Row(
              children: [
                Text(
                  'Details',
                  style: Theme.of(context).textTheme.titleSmall,
                ),
                const Spacer(),
                IconButton(
                  tooltip: 'Close details (Esc)',
                  icon: const Icon(Icons.close, size: 18),
                  onPressed: onClose,
                ),
              ],
            ),
          ),
          const Divider(height: 1),
          Expanded(
            child: ListView(
              padding: const EdgeInsets.all(14),
              children: [
                // Active Bot section
                Text(
                  'Active Bot',
                  style: Theme.of(context).textTheme.labelMedium?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                ),
                const SizedBox(height: 8),
                if (bot == null)
                  const Text('No bot selected.')
                else
                  Card(
                    margin: EdgeInsets.zero,
                    child: Padding(
                      padding: const EdgeInsets.all(12),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              const Icon(Icons.smart_toy_outlined, size: 18),
                              const SizedBox(width: 8),
                              Expanded(
                                child: Text(
                                  bot.name,
                                  style: Theme.of(context).textTheme.titleSmall,
                                ),
                              ),
                            ],
                          ),
                          if (bot.description != null &&
                              bot.description!.isNotEmpty)
                            Padding(
                              padding: const EdgeInsets.only(top: 6),
                              child: Text(
                                bot.description!,
                                style: Theme.of(context).textTheme.bodySmall,
                              ),
                            ),
                          const SizedBox(height: 8),
                          Text(
                            'Model: ${(conv?.hasOverride ?? false) ? (conv!.modelIdOverride ?? 'Override') : (bot.modelId ?? 'Server default')}',
                            style: Theme.of(context).textTheme.labelSmall,
                          ),
                          const SizedBox(height: 2),
                          Text(
                            'Policy: ${bot.executionPolicy}',
                            style: Theme.of(context).textTheme.labelSmall,
                          ),
                          const SizedBox(height: 8),
                          Wrap(
                            spacing: 4,
                            runSpacing: 4,
                            children: [
                              if (bot.enabledTools.memory)
                                const Chip(
                                  visualDensity: VisualDensity.compact,
                                  label: Text('Memory',
                                      style: TextStyle(fontSize: 11)),
                                ),
                              if (bot.enabledTools.shell)
                                const Chip(
                                  visualDensity: VisualDensity.compact,
                                  label: Text('Shell',
                                      style: TextStyle(fontSize: 11)),
                                ),
                              if (bot.enabledTools.webSearch)
                                const Chip(
                                  visualDensity: VisualDensity.compact,
                                  label: Text('Web',
                                      style: TextStyle(fontSize: 11)),
                                ),
                              if (bot.enabledTools.mcpServerIds.isNotEmpty)
                                Chip(
                                  visualDensity: VisualDensity.compact,
                                  label: Text(
                                    '${bot.enabledTools.mcpServerIds.length} MCP',
                                    style: const TextStyle(fontSize: 11),
                                  ),
                                ),
                            ],
                          ),
                          const SizedBox(height: 4),
                          Align(
                            alignment: Alignment.centerLeft,
                            child: TextButton(
                              onPressed: () =>
                                  GoRouter.maybeOf(context)?.go('/bots'),
                              child: const Text('Manage bots'),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),

                const SizedBox(height: 18),

                // Pending Approvals section
                Text(
                  'Pending Approvals (${pendingApprovals.length})',
                  style: Theme.of(context).textTheme.labelMedium?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                ),
                const SizedBox(height: 8),
                if (pendingApprovals.isEmpty)
                  Text(
                    'No tool approvals waiting.',
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: scheme.onSurfaceVariant,
                        ),
                  )
                else
                  for (final appr in pendingApprovals)
                    Card(
                      margin: const EdgeInsets.only(bottom: 8),
                      color: scheme.secondaryContainer,
                      child: Padding(
                        padding: const EdgeInsets.all(10),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              appr.toolName,
                              style: Theme.of(context).textTheme.titleSmall,
                            ),
                            const SizedBox(height: 4),
                            Text(
                              appr.arguments.toString(),
                              maxLines: 3,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontFamily: 'monospace',
                                fontSize: 11,
                              ),
                            ),
                            const SizedBox(height: 8),
                            Wrap(
                              spacing: 8,
                              runSpacing: 6,
                              children: [
                                FilledButton.tonal(
                                  onPressed: chat.resolvingApprovalIds
                                          .contains(appr.id)
                                      ? null
                                      : () => ref
                                          .read(chatControllerProvider.notifier)
                                          .resolveApproval(
                                            approvalId: appr.id,
                                            approve: true,
                                          ),
                                  child: const Text('Approve'),
                                ),
                                OutlinedButton(
                                  onPressed: chat.resolvingApprovalIds
                                          .contains(appr.id)
                                      ? null
                                      : () => ref
                                          .read(chatControllerProvider.notifier)
                                          .resolveApproval(
                                            approvalId: appr.id,
                                            approve: false,
                                          ),
                                  child: const Text('Deny'),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    ),

                const SizedBox(height: 18),

                // Attached Files section
                Text(
                  'Files (${files.length})',
                  style: Theme.of(context).textTheme.labelMedium?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                ),
                const SizedBox(height: 8),
                if (files.isEmpty)
                  Text(
                    'No files in this conversation.',
                    style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: scheme.onSurfaceVariant,
                        ),
                  )
                else
                  for (final f in files)
                    ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      leading: Icon(
                        f.isImage
                            ? Icons.image_outlined
                            : Icons.insert_drive_file_outlined,
                        size: 18,
                      ),
                      title: Text(
                        f.displayName,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      subtitle: Text('${(f.sizeBytes / 1024).toStringAsFixed(1)} KB'),
                      trailing: IconButton(
                        tooltip: 'Download',
                        icon: const Icon(Icons.download_outlined, size: 18),
                        onPressed: () => onDownloadFile(f.id, f.displayName),
                      ),
                    ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}
