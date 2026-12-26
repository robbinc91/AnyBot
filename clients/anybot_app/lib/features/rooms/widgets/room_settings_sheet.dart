import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_error.dart';
import '../../chat/models/bot.dart';
import '../models/room_models.dart';
import '../state/rooms_controller.dart';
import '../utils/room_helpers.dart';
import 'room_form_dialog.dart';

/// Modal sheet for managing room participants (>=2 enforced), editing room
/// settings, and deleting the room while preserving history on updates (AC-13.6).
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
    final existingIds = room.participants.map((p) => p.botId).toSet();
    final availableBots =
        widget.allBots.where((b) => !existingIds.contains(b.id)).toList();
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
                '${room.routingMode == 'coordinator' ? 'Coordinator' : 'Round Robin'} • Max ${room.maxBotTurns} turns',
                style: theme.textTheme.bodySmall?.copyWith(
                  color: scheme.onSurfaceVariant,
                ),
              ),
              if (room.roomInstructions != null &&
                  room.roomInstructions!.isNotEmpty) ...[
                const SizedBox(height: 8),
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: scheme.surfaceContainerHighest.withValues(alpha: 0.5),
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
                'Participants (${room.participants.length})',
                style: theme.textTheme.titleSmall,
              ),
              const SizedBox(height: 6),
              for (var i = 0; i < room.participants.length; i++)
                Builder(
                  builder: (context) {
                    final p = room.participants[i];
                    final resolved = resolveParticipant(p, botMap);
                    final accent = getBotAccent(p.botId, index: i);
                    final isCoord = room.routingMode == 'coordinator' &&
                        room.coordinatorBotId == p.botId;
                    return ListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      leading: CircleAvatar(
                        radius: 16,
                        backgroundColor:
                            accent.backgroundFor(theme.brightness),
                        child: Text(
                          botInitials(resolved.name),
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
                              resolved.name,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          if (isCoord) ...[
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
                                'Coordinator',
                                style: theme.textTheme.labelSmall?.copyWith(
                                  fontSize: 10,
                                  color: scheme.onPrimaryContainer,
                                ),
                              ),
                            ),
                          ],
                        ],
                      ),
                      subtitle: resolved.description != null &&
                              resolved.description!.isNotEmpty
                          ? Text(
                              resolved.description!,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            )
                          : null,
                      trailing: IconButton(
                        key: Key('remove_participant_${p.botId}'),
                        tooltip: room.participants.length <= 2
                            ? 'At least 2 participants required'
                            : 'Remove ${resolved.name}',
                        onPressed: _busy ? null : () => _removeBot(room, p.botId),
                        icon: Icon(
                          Icons.person_remove_outlined,
                          size: 18,
                          color: room.participants.length <= 2
                              ? scheme.outline
                              : scheme.error,
                        ),
                      ),
                    );
                  },
                ),
              if (availableBots.isNotEmpty && room.participants.length < 10) ...[
                const SizedBox(height: 10),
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
                        items: [
                          for (final b in availableBots)
                            DropdownMenuItem(value: b.id, child: Text(b.name)),
                        ],
                        onChanged: (v) => setState(() => _selectedAddBotId = v),
                      ),
                    ),
                    const SizedBox(width: 8),
                    FilledButton.tonalIcon(
                      key: const Key('add_participant_button'),
                      onPressed: (_busy || _selectedAddBotId == null)
                          ? null
                          : () => _addBot(room),
                      icon: const Icon(Icons.add, size: 16),
                      label: const Text('Add'),
                    ),
                  ],
                ),
              ],
              const SizedBox(height: 16),
              const Divider(),
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  key: const Key('delete_room_button'),
                  style: TextButton.styleFrom(foregroundColor: scheme.error),
                  onPressed: _busy ? null : () => _confirmDelete(room),
                  icon: const Icon(Icons.delete_outline, size: 18),
                  label: const Text('Delete Room'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
