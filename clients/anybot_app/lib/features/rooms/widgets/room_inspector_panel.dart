import 'package:material_ui/material_ui.dart';

import '../../chat/models/bot.dart';
import '../../chat/models/file_record.dart';
import '../../chat/models/message.dart';
import '../../chat/models/tool_approval.dart';
import '../models/room_models.dart';
import '../utils/room_helpers.dart';

/// Collapsible right inspector panel for desktop >=840dp room views (AC-13.12).
class RoomInspectorPanel extends StatelessWidget {
  const RoomInspectorPanel({
    super.key,
    required this.room,
    required this.botMap,
    required this.messages,
    required this.pendingApprovals,
    required this.resolvingApprovalIds,
    required this.onClose,
    required this.onEditSettings,
    required this.onApproveTool,
    required this.onDenyTool,
    required this.onDownloadFile,
  });

  final RoomModel room;
  final Map<String, BotModel> botMap;
  final List<MessageModel> messages;
  final List<ToolApprovalModel> pendingApprovals;
  final Set<String> resolvingApprovalIds;
  final VoidCallback onClose;
  final VoidCallback onEditSettings;
  final void Function(String approvalId) onApproveTool;
  final void Function(String approvalId) onDenyTool;
  final Future<void> Function(String fileId, String? fileName) onDownloadFile;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;

    final filesById = <String, FileRecordModel>{};
    for (final msg in messages) {
      for (final f in msg.files) {
        filesById[f.id] = f;
      }
    }
    final files = filesById.values.toList();

    return Container(
      key: const Key('room_inspector_panel'),
      width: 300,
      decoration: BoxDecoration(
        color: scheme.surface,
        border: Border(left: BorderSide(color: scheme.outlineVariant)),
      ),
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 8, 10),
            child: Row(
              children: [
                Text('Room Details', style: theme.textTheme.titleSmall),
                const Spacer(),
                IconButton(
                  tooltip: 'Edit settings & participants',
                  icon: const Icon(Icons.tune, size: 18),
                  onPressed: onEditSettings,
                ),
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
                Text(
                  'Participants (${room.participants.length})',
                  style: theme.textTheme.labelMedium?.copyWith(
                    color: scheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 8),
                for (var i = 0; i < room.participants.length; i++)
                  Builder(
                    builder: (context) {
                      final p = room.participants[i];
                      final r = resolveParticipant(p, botMap);
                      final accent = getBotAccent(p.botId, index: i);
                      final isCoord = room.routingMode == 'coordinator' &&
                          room.coordinatorBotId == p.botId;
                      return Padding(
                        padding: const EdgeInsets.only(bottom: 8),
                        child: Row(
                          children: [
                            CircleAvatar(
                              radius: 13,
                              backgroundColor:
                                  accent.backgroundFor(theme.brightness),
                              child: Text(
                                botInitials(r.name),
                                style: TextStyle(
                                  fontSize: 10,
                                  fontWeight: FontWeight.w700,
                                  color: accent.primary,
                                ),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Text(
                                r.name,
                                style: theme.textTheme.bodySmall?.copyWith(
                                  fontWeight: FontWeight.w600,
                                ),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            if (isCoord)
                              Text(
                                'Coordinator',
                                style: theme.textTheme.labelSmall?.copyWith(
                                  color: scheme.primary,
                                ),
                              ),
                          ],
                        ),
                      );
                    },
                  ),
                const Divider(height: 20),
                Text(
                  'Routing',
                  style: theme.textTheme.labelMedium?.copyWith(
                    color: scheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  '${room.routingMode == 'coordinator' ? 'Coordinator' : 'Round Robin'} • Max ${room.maxBotTurns} bot turns',
                  style: theme.textTheme.bodySmall,
                ),
                if (room.roomInstructions != null &&
                    room.roomInstructions!.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text(
                    room.roomInstructions!,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                  ),
                ],
                const Divider(height: 20),
                Text(
                  'Pending Approvals (${pendingApprovals.length})',
                  style: theme.textTheme.labelMedium?.copyWith(
                    color: scheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 6),
                if (pendingApprovals.isEmpty)
                  Text(
                    'No pending tool approvals.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                  )
                else
                  for (final a in pendingApprovals)
                    Card(
                      margin: const EdgeInsets.only(bottom: 8),
                      child: Padding(
                        padding: const EdgeInsets.all(10),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            if (a.botName != null && a.botName!.isNotEmpty)
                              Text(
                                a.botName!,
                                style: theme.textTheme.labelSmall?.copyWith(
                                  color: getBotAccent(a.botId ?? a.botName)
                                      .primary,
                                  fontWeight: FontWeight.w700,
                                ),
                              ),
                            Text(
                              a.toolName,
                              style: theme.textTheme.labelMedium?.copyWith(
                                fontFamily: 'monospace',
                              ),
                            ),
                            const SizedBox(height: 6),
                            Row(
                              children: [
                                FilledButton(
                                  onPressed:
                                      resolvingApprovalIds.contains(a.id)
                                          ? null
                                          : () => onApproveTool(a.id),
                                  style: FilledButton.styleFrom(
                                    minimumSize: const Size(0, 32),
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 10,
                                    ),
                                  ),
                                  child: const Text('Approve'),
                                ),
                                const SizedBox(width: 6),
                                OutlinedButton(
                                  onPressed:
                                      resolvingApprovalIds.contains(a.id)
                                          ? null
                                          : () => onDenyTool(a.id),
                                  style: OutlinedButton.styleFrom(
                                    minimumSize: const Size(0, 32),
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 10,
                                    ),
                                    foregroundColor: scheme.error,
                                  ),
                                  child: const Text('Deny'),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    ),
                const Divider(height: 20),
                Text(
                  'Shared Files (${files.length})',
                  style: theme.textTheme.labelMedium?.copyWith(
                    color: scheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 6),
                if (files.isEmpty)
                  Text(
                    'No files shared in this room yet.',
                    style: theme.textTheme.bodySmall?.copyWith(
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
                        overflow: TextOverflow.ellipsis,
                      ),
                      trailing: IconButton(
                        icon: const Icon(Icons.download, size: 18),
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
