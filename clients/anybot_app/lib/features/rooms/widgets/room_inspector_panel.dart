import 'package:material_ui/material_ui.dart';

import '../../chat/models/bot.dart';
import '../../chat/models/file_record.dart';
import '../../chat/models/message.dart';
import '../../chat/models/tool_approval.dart';
import '../models/room_models.dart';
import '../utils/room_helpers.dart';

/// Collapsible right inspector panel for desktop >=840dp room views (AC-13.12, AC-14.14).
class RoomInspectorPanel extends StatelessWidget {
  const RoomInspectorPanel({
    super.key,
    required this.room,
    required this.botMap,
    required this.messages,
    this.workflows = const [],
    required this.pendingApprovals,
    required this.resolvingApprovalIds,
    required this.onClose,
    required this.onEditSettings,
    this.onCreateWorkflow,
    this.onEditWorkflow,
    this.onDeleteWorkflow,
    required this.onApproveTool,
    required this.onDenyTool,
    required this.onDownloadFile,
  });

  final RoomModel room;
  final Map<String, BotModel> botMap;
  final List<MessageModel> messages;
  final List<WorkflowModel> workflows;
  final List<ToolApprovalModel> pendingApprovals;
  final Set<String> resolvingApprovalIds;
  final VoidCallback onClose;
  final VoidCallback onEditSettings;
  final VoidCallback? onCreateWorkflow;
  final void Function(WorkflowModel workflow)? onEditWorkflow;
  final void Function(WorkflowModel workflow)? onDeleteWorkflow;
  final void Function(String approvalId) onApproveTool;
  final void Function(String approvalId) onDenyTool;
  final Future<void> Function(String fileId, String? fileName) onDownloadFile;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final leaderBotId = getRoomLeaderBotId(room);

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
                      final isLeader = p.botId == leaderBotId;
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
                            if (isLeader)
                              Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(
                                    Icons.workspace_premium,
                                    size: 13,
                                    color: Colors.amber.shade700,
                                  ),
                                  const SizedBox(width: 3),
                                  Text(
                                    'Leader',
                                    style: theme.textTheme.labelSmall?.copyWith(
                                      color: Colors.amber.shade800,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                ],
                              ),
                          ],
                        ),
                      );
                    },
                  ),
                const Divider(height: 20),
                Text(
                  'Team Settings',
                  style: theme.textTheme.labelMedium?.copyWith(
                    color: scheme.onSurfaceVariant,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  'Workflow budget: ${room.workflowMaxTurns} turns',
                  style: theme.textTheme.bodySmall,
                ),
                if (room.roomInstructions != null &&
                    room.roomInstructions!.trim().isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text(
                    room.roomInstructions!,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                  ),
                ],
                const Divider(height: 20),
                Row(
                  children: [
                    Text(
                      'Workflows (${workflows.length})',
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                    const Spacer(),
                    if (onCreateWorkflow != null)
                      IconButton(
                        key: const Key('inspector_new_workflow_button'),
                        tooltip: 'New workflow',
                        visualDensity: VisualDensity.compact,
                        icon: const Icon(Icons.add, size: 18),
                        onPressed: onCreateWorkflow,
                      ),
                  ],
                ),
                if (workflows.isEmpty)
                  Text(
                    'No workflows yet.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                  )
                else
                  for (final wf in workflows)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 6),
                      child: Row(
                        children: [
                          Icon(
                            Icons.account_tree_outlined,
                            size: 15,
                            color: scheme.primary,
                          ),
                          const SizedBox(width: 6),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  wf.isDefault
                                      ? '${wf.name} (Default)'
                                      : wf.name,
                                  style: theme.textTheme.bodySmall?.copyWith(
                                    fontWeight: FontWeight.w600,
                                  ),
                                  overflow: TextOverflow.ellipsis,
                                ),
                                Text(
                                  '${wf.steps.length} ${wf.steps.length == 1 ? 'step' : 'steps'}',
                                  style: theme.textTheme.labelSmall?.copyWith(
                                    color: scheme.onSurfaceVariant,
                                  ),
                                ),
                              ],
                            ),
                          ),
                          if (onEditWorkflow != null)
                            IconButton(
                              tooltip: 'Edit workflow',
                              visualDensity: VisualDensity.compact,
                              icon: const Icon(Icons.edit_outlined, size: 15),
                              onPressed: () => onEditWorkflow!(wf),
                            ),
                          if (onDeleteWorkflow != null)
                            IconButton(
                              tooltip: 'Delete workflow',
                              visualDensity: VisualDensity.compact,
                              icon: Icon(
                                Icons.delete_outline,
                                size: 15,
                                color: scheme.error,
                              ),
                              onPressed: () => onDeleteWorkflow!(wf),
                            ),
                        ],
                      ),
                    ),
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
                    'No pending approvals.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                  )
                else
                  for (final ap in pendingApprovals)
                    Card(
                      margin: const EdgeInsets.only(bottom: 8),
                      elevation: 0,
                      color: scheme.tertiaryContainer.withValues(alpha: 0.45),
                      child: Padding(
                        padding: const EdgeInsets.all(8),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              ap.toolName,
                              style: theme.textTheme.labelMedium?.copyWith(
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            if (ap.botName != null)
                              Text(
                                ap.botName!,
                                style: theme.textTheme.labelSmall?.copyWith(
                                  color: scheme.onSurfaceVariant,
                                ),
                              ),
                            const SizedBox(height: 6),
                            Row(
                              children: [
                                FilledButton(
                                  onPressed: resolvingApprovalIds.contains(ap.id)
                                      ? null
                                      : () => onApproveTool(ap.id),
                                  style: FilledButton.styleFrom(
                                    visualDensity: VisualDensity.compact,
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 10,
                                    ),
                                  ),
                                  child: const Text('Approve'),
                                ),
                                const SizedBox(width: 6),
                                OutlinedButton(
                                  onPressed: resolvingApprovalIds.contains(ap.id)
                                      ? null
                                      : () => onDenyTool(ap.id),
                                  style: OutlinedButton.styleFrom(
                                    visualDensity: VisualDensity.compact,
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
