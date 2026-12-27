import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_error.dart';
import '../../chat/models/bot.dart';
import '../models/room_models.dart';
import '../state/rooms_controller.dart';
import '../utils/room_helpers.dart';
import 'room_form_dialog.dart';
import 'workflow_form_dialog.dart';

/// Modal sheet for managing room participants (>=2 enforced), team leader,
/// workflows (list/create/edit/delete), and room settings (§17.5).
class RoomSettingsSheet extends ConsumerStatefulWidget {
  const RoomSettingsSheet({
    super.key,
    required this.room,
    required this.allBots,
    this.onDeleted,
  });

  final RoomModel room;
  final List<BotModel> allBots;
  final VoidCallback? onDeleted;

  @override
  ConsumerState<RoomSettingsSheet> createState() => _RoomSettingsSheetState();
}

class _RoomSettingsSheetState extends ConsumerState<RoomSettingsSheet> {
  String? _error;
  bool _busy = false;
  String? _selectedAddBotId;

  Future<void> _addBot(RoomModel room) async {
    final botId = _selectedAddBotId;
    if (botId == null) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref
          .read(roomsControllerProvider.notifier)
          .addParticipant(room.id, botId);
      if (mounted) setState(() => _selectedAddBotId = null);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _removeBot(RoomModel room, String botId) async {
    if (room.participants.length <= 2) {
      setState(
        () => _error = 'A group room must keep at least 2 participants.',
      );
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref
          .read(roomsControllerProvider.notifier)
          .removeParticipant(room.id, botId);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _openWorkflowEditor(
    RoomModel room,
    List<ResolvedParticipant> resolvedParticipants, {
    WorkflowModel? existing,
  }) async {
    await showDialog<WorkflowModel>(
      context: context,
      builder: (_) => WorkflowFormDialog(
        roomId: room.id,
        participants: resolvedParticipants,
        existing: existing,
      ),
    );
  }

  Future<void> _confirmDeleteWorkflow(RoomModel room, WorkflowModel wf) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete workflow?'),
        content: Text('Delete workflow "${wf.name}"? This cannot be undone.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: const Key('confirm_delete_workflow_button'),
            style: FilledButton.styleFrom(
              backgroundColor: Theme.of(ctx).colorScheme.error,
              foregroundColor: Theme.of(ctx).colorScheme.onError,
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await ref
          .read(roomsControllerProvider.notifier)
          .deleteWorkflow(room.id, wf.id);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _confirmDelete(RoomModel room) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete room?'),
        content: Text(
          'Delete "${room.title}" and its message history? This cannot be undone.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: const Key('confirm_delete_room_button'),
            style: FilledButton.styleFrom(
              backgroundColor: Theme.of(ctx).colorScheme.error,
              foregroundColor: Theme.of(ctx).colorScheme.onError,
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    setState(() => _busy = true);
    try {
      await ref.read(roomsControllerProvider.notifier).deleteRoom(room.id);
      if (mounted) {
        Navigator.of(context).pop();
        widget.onDeleted?.call();
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(roomsControllerProvider);
    final room = state.rooms.firstWhere(
      (r) => r.id == widget.room.id,
      orElse: () => widget.room,
    );
    final botMap = {for (final b in widget.allBots) b.id: b};
    final resolvedParticipants = room.participants
        .map((p) => resolveParticipant(p, botMap))
        .toList();
    final leaderBotId = getRoomLeaderBotId(room);
    final leaderName = resolvedParticipants
        .where((p) => p.botId == leaderBotId)
        .map((p) => p.name)
        .firstOrNull;
    final existingIds = room.participants.map((p) => p.botId).toSet();
    final availableBots =
        widget.allBots.where((b) => !existingIds.contains(b.id)).toList();
    final workflows =
        state.selectedRoomId == room.id ? state.workflows : const <WorkflowModel>[];
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;

    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 16),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      room.title,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  TextButton.icon(
                    key: const Key('edit_room_settings_button'),
                    onPressed: _busy
                        ? null
                        : () => showDialog<RoomModel>(
                              context: context,
                              builder: (_) => RoomFormDialog(
                                bots: widget.allBots,
                                existing: room,
                              ),
                            ),
                    icon: const Icon(Icons.edit_outlined, size: 16),
                    label: const Text('Edit'),
                  ),
                  IconButton(
                    icon: const Icon(Icons.close),
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
              Text(
                '${leaderName != null ? 'Leader: $leaderName' : 'Team Leader'} · Workflow budget: ${room.workflowMaxTurns} turns',
                style: theme.textTheme.bodySmall?.copyWith(
                  color: scheme.onSurfaceVariant,
                ),
              ),
              if (room.roomInstructions != null &&
                  room.roomInstructions!.trim().isNotEmpty) ...[
                const SizedBox(height: 8),
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: scheme.surfaceContainerLow,
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    room.roomInstructions!,
                    style: theme.textTheme.bodySmall,
                  ),
                ),
              ],
              if (_error != null) ...[
                const SizedBox(height: 10),
                Container(
                  key: const Key('room_settings_error'),
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: scheme.errorContainer,
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    _error!,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onErrorContainer,
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 14),
              Text(
                'Participants (${room.participants.length}/10)',
                style: theme.textTheme.titleSmall,
              ),
              const SizedBox(height: 6),
              for (var i = 0; i < resolvedParticipants.length; i++)
                Builder(
                  builder: (context) {
                    final r = resolvedParticipants[i];
                    final accent = getBotAccent(r.botId, index: i);
                    final isLeader = r.botId == leaderBotId;
                    return ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      leading: CircleAvatar(
                        radius: 16,
                        backgroundColor:
                            accent.backgroundFor(theme.brightness),
                        child: Text(
                          botInitials(r.name),
                          style: TextStyle(
                            fontSize: 11,
                            fontWeight: FontWeight.w700,
                            color: accent.primary,
                          ),
                        ),
                      ),
                      title: Row(
                        children: [
                          Flexible(
                            child: Text(
                              r.name,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          if (isLeader) ...[
                            const SizedBox(width: 6),
                            Container(
                              key: Key('participant_leader_badge_${r.botId}'),
                              padding: const EdgeInsets.symmetric(
                                horizontal: 6,
                                vertical: 2,
                              ),
                              decoration: BoxDecoration(
                                color: Colors.amber.withValues(alpha: 0.18),
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(
                                    Icons.workspace_premium,
                                    size: 12,
                                    color: Colors.amber.shade800,
                                  ),
                                  const SizedBox(width: 3),
                                  Text(
                                    'Leader',
                                    style: theme.textTheme.labelSmall?.copyWith(
                                      color: Colors.amber.shade900,
                                      fontWeight: FontWeight.w700,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ],
                        ],
                      ),
                      trailing: IconButton(
                        key: Key('remove_participant_${r.botId}'),
                        tooltip: 'Remove from room',
                        onPressed:
                            _busy ? null : () => _removeBot(room, r.botId),
                        icon: const Icon(Icons.person_remove_outlined, size: 18),
                      ),
                    );
                  },
                ),
              if (availableBots.isNotEmpty && room.participants.length < 10) ...[
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: DropdownButtonFormField<String>(
                        key: const Key('add_participant_dropdown'),
                        initialValue: availableBots
                                .any((b) => b.id == _selectedAddBotId)
                            ? _selectedAddBotId
                            : null,
                        decoration: const InputDecoration(
                          labelText: 'Add bot to room',
                          isDense: true,
                        ),
                        items: availableBots
                            .map(
                              (b) => DropdownMenuItem<String>(
                                value: b.id,
                                child: Text(b.name),
                              ),
                            )
                            .toList(),
                        onChanged: _busy
                            ? null
                            : (v) => setState(() => _selectedAddBotId = v),
                      ),
                    ),
                    const SizedBox(width: 8),
                    FilledButton(
                      key: const Key('add_participant_button'),
                      onPressed: _busy || _selectedAddBotId == null
                          ? null
                          : () => _addBot(room),
                      child: const Text('Add'),
                    ),
                  ],
                ),
              ],
              const Divider(height: 24),
              Row(
                children: [
                  Text(
                    'Workflows (${workflows.length})',
                    style: theme.textTheme.titleSmall,
                  ),
                  const Spacer(),
                  TextButton.icon(
                    key: const Key('new_workflow_button'),
                    onPressed: _busy
                        ? null
                        : () => _openWorkflowEditor(room, resolvedParticipants),
                    icon: const Icon(Icons.add, size: 16),
                    label: const Text('New workflow'),
                  ),
                ],
              ),
              if (workflows.isEmpty)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Text(
                    'No saved workflows yet. Create one to define ordered steps for this team.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                  ),
                )
              else
                for (final wf in workflows)
                  Card(
                    key: Key('workflow_item_${wf.id}'),
                    margin: const EdgeInsets.only(bottom: 8),
                    elevation: 0,
                    color: scheme.surfaceContainerLow,
                    child: ListTile(
                      dense: true,
                      leading: Icon(
                        Icons.account_tree_outlined,
                        size: 18,
                        color: scheme.primary,
                      ),
                      title: Row(
                        children: [
                          Flexible(
                            child: Text(
                              wf.name,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(fontWeight: FontWeight.w600),
                            ),
                          ),
                          if (wf.isDefault) ...[
                            const SizedBox(width: 6),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                horizontal: 6,
                                vertical: 1,
                              ),
                              decoration: BoxDecoration(
                                color: scheme.primaryContainer,
                                borderRadius: BorderRadius.circular(999),
                              ),
                              child: Text(
                                'Default',
                                style: theme.textTheme.labelSmall?.copyWith(
                                  color: scheme.onPrimaryContainer,
                                ),
                              ),
                            ),
                          ],
                        ],
                      ),
                      subtitle: Text(
                        '${wf.steps.length} ${wf.steps.length == 1 ? 'step' : 'steps'}${wf.description.isNotEmpty ? ' · ${wf.description}' : ''}',
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                      ),
                      trailing: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          IconButton(
                            key: Key('edit_workflow_${wf.id}'),
                            tooltip: 'Edit workflow',
                            icon: const Icon(Icons.edit_outlined, size: 18),
                            onPressed: _busy
                                ? null
                                : () => _openWorkflowEditor(
                                      room,
                                      resolvedParticipants,
                                      existing: wf,
                                    ),
                          ),
                          IconButton(
                            key: Key('delete_workflow_${wf.id}'),
                            tooltip: 'Delete workflow',
                            icon: Icon(
                              Icons.delete_outline,
                              size: 18,
                              color: scheme.error,
                            ),
                            onPressed: _busy
                                ? null
                                : () => _confirmDeleteWorkflow(room, wf),
                          ),
                        ],
                      ),
                    ),
                  ),
              const Divider(height: 24),
              OutlinedButton.icon(
                key: const Key('delete_room_button'),
                style: OutlinedButton.styleFrom(
                  foregroundColor: scheme.error,
                  side: BorderSide(color: scheme.error.withValues(alpha: 0.6)),
                ),
                onPressed: _busy ? null : () => _confirmDelete(room),
                icon: const Icon(Icons.delete_outline),
                label: const Text('Delete room'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
