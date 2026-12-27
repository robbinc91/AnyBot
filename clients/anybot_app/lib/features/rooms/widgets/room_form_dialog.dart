import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_error.dart';
import '../../chat/models/bot.dart';
import '../models/room_models.dart';
import '../state/rooms_controller.dart';
import '../utils/room_helpers.dart';

/// Create or edit a multi-bot team room with leader picker and workflow turn budget (§17.5).
class RoomFormDialog extends ConsumerStatefulWidget {
  const RoomFormDialog({
    super.key,
    required this.bots,
    this.existing,
  });

  final List<BotModel> bots;
  final RoomModel? existing;

  @override
  ConsumerState<RoomFormDialog> createState() => _RoomFormDialogState();
}

class _RoomFormDialogState extends ConsumerState<RoomFormDialog> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _titleCtrl;
  late final TextEditingController _instructionsCtrl;

  late Set<String> _selectedBotIds;
  String? _leaderBotId;
  late int _workflowMaxTurns;
  bool _saving = false;
  String? _error;

  bool get _isEditing => widget.existing != null;

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    _titleCtrl = TextEditingController(text: e?.title ?? '');
    _instructionsCtrl =
        TextEditingController(text: e?.roomInstructions ?? '');
    _selectedBotIds = e != null
        ? e.participants.map((p) => p.botId).toSet()
        : <String>{};
    _leaderBotId = getRoomLeaderBotId(e);
    _workflowMaxTurns = (e?.workflowMaxTurns ?? 20).clamp(1, 50);
  }

  @override
  void dispose() {
    _titleCtrl.dispose();
    _instructionsCtrl.dispose();
    super.dispose();
  }

  void _toggleBot(String botId, bool checked) {
    setState(() {
      if (checked) {
        if (_selectedBotIds.length < 10) {
          _selectedBotIds.add(botId);
          _leaderBotId ??= botId;
        }
      } else {
        _selectedBotIds.remove(botId);
        if (_leaderBotId == botId) {
          _leaderBotId =
              _selectedBotIds.isNotEmpty ? _selectedBotIds.first : null;
        }
      }
      _error = null;
    });
  }

  Future<void> _save() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (!_isEditing && _selectedBotIds.length < 2) {
      setState(() => _error = 'Select at least 2 bots to create a group room.');
      return;
    }

    final pool = _isEditing
        ? widget.existing!.participants.map((p) => p.botId).toSet()
        : _selectedBotIds;
    final effectiveLeader =
        (_leaderBotId != null && pool.contains(_leaderBotId))
            ? _leaderBotId
            : (pool.isNotEmpty ? pool.first : null);
    if (effectiveLeader == null) {
      setState(() => _error = 'Select a team leader from the room members.');
      return;
    }

    setState(() {
      _saving = true;
      _error = null;
    });

    final ctrl = ref.read(roomsControllerProvider.notifier);
    final instructions = _instructionsCtrl.text.trim();
    final clampedBudget = _workflowMaxTurns.clamp(1, 50);
    try {
      if (_isEditing) {
        final updated = await ctrl.updateRoom(
          widget.existing!.id,
          title: _titleCtrl.text.trim(),
          roomInstructions: instructions.isEmpty ? null : instructions,
          clearRoomInstructions: instructions.isEmpty,
          routingMode: 'leader',
          leaderBotId: effectiveLeader,
          workflowMaxTurns: clampedBudget,
        );
        if (mounted) Navigator.of(context).pop(updated);
      } else {
        final created = await ctrl.createRoom(
          title: _titleCtrl.text.trim(),
          botIds: _selectedBotIds.toList(),
          roomInstructions: instructions.isEmpty ? null : instructions,
          routingMode: 'leader',
          leaderBotId: effectiveLeader,
          workflowMaxTurns: clampedBudget,
        );
        if (mounted) Navigator.of(context).pop(created);
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final botMap = {for (final b in widget.bots) b.id: b};
    final leaderPool = _isEditing
        ? widget.existing!.participants
            .map((p) => (
                  id: p.botId,
                  name: resolveParticipant(p, botMap).name,
                ))
            .toList()
        : widget.bots
            .where((b) => _selectedBotIds.contains(b.id))
            .map((b) => (id: b.id, name: b.name))
            .toList();

    final effectiveLeaderValue = leaderPool.any((p) => p.id == _leaderBotId)
        ? _leaderBotId
        : (leaderPool.isNotEmpty ? leaderPool.first.id : null);

    return AlertDialog(
      key: const Key('room_form_dialog'),
      title: Text(_isEditing ? 'Edit Room Settings' : 'Create Group Room'),
      content: SizedBox(
        width: 480,
        child: SingleChildScrollView(
          child: Form(
            key: _formKey,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (_error != null)
                  Container(
                    key: const Key('room_form_error'),
                    margin: const EdgeInsets.only(bottom: 12),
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
                TextFormField(
                  key: const Key('room_title_field'),
                  controller: _titleCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Room title',
                    hintText: 'e.g. Architecture Review',
                  ),
                  validator: (v) =>
                      (v == null || v.trim().isEmpty) ? 'Title is required' : null,
                ),
                const SizedBox(height: 12),
                TextFormField(
                  key: const Key('room_instructions_field'),
                  controller: _instructionsCtrl,
                  minLines: 2,
                  maxLines: 4,
                  decoration: const InputDecoration(
                    labelText: 'Room instructions (optional)',
                    hintText: 'Shared guidelines for all bots in this room...',
                  ),
                ),
                if (!_isEditing) ...[
                  const SizedBox(height: 14),
                  Text(
                    'Select participants (${_selectedBotIds.length}/10, min 2)',
                    style: theme.textTheme.titleSmall,
                  ),
                  const SizedBox(height: 6),
                  if (widget.bots.isEmpty)
                    Text(
                      'No bots available.',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                    )
                  else
                    for (final bot in widget.bots)
                      CheckboxListTile(
                        key: Key('room_bot_checkbox_${bot.id}'),
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        value: _selectedBotIds.contains(bot.id),
                        onChanged: (v) => _toggleBot(bot.id, v ?? false),
                        title: Text(bot.name),
                        subtitle: bot.description != null &&
                                bot.description!.isNotEmpty
                            ? Text(
                                bot.description!,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              )
                            : null,
                      ),
                ],
                const SizedBox(height: 14),
                Text('Team leader', style: theme.textTheme.titleSmall),
                const SizedBox(height: 6),
                DropdownButtonFormField<String>(
                  key: const Key('room_leader_dropdown'),
                  initialValue: effectiveLeaderValue,
                  decoration: const InputDecoration(
                    labelText: 'Leader bot',
                    helperText:
                        'Receives your request, runs the team, and delivers the final answer.',
                    prefixIcon: Icon(Icons.workspace_premium_outlined),
                  ),
                  items: leaderPool
                      .map(
                        (p) => DropdownMenuItem<String>(
                          value: p.id,
                          child: Text(p.name),
                        ),
                      )
                      .toList(),
                  onChanged: leaderPool.isEmpty
                      ? null
                      : (v) => setState(() => _leaderBotId = v),
                ),
                const SizedBox(height: 14),
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        'Workflow turn budget: $_workflowMaxTurns',
                        style: theme.textTheme.titleSmall,
                      ),
                    ),
                    Text(
                      '1–50',
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                ),
                Slider(
                  key: const Key('room_workflow_max_turns_slider'),
                  value: _workflowMaxTurns.toDouble(),
                  min: 1,
                  max: 50,
                  divisions: 49,
                  label: '$_workflowMaxTurns',
                  onChanged: (v) =>
                      setState(() => _workflowMaxTurns = v.round()),
                ),
              ],
            ),
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _saving ? null : () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const Key('save_room_button'),
          onPressed: _saving ? null : _save,
          child: _saving
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(_isEditing ? 'Save Changes' : 'Create Room'),
        ),
      ],
    );
  }
}
