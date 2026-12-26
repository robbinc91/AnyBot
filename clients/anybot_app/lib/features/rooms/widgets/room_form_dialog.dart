import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_error.dart';
import '../../chat/models/bot.dart';
import '../models/room_models.dart';
import '../state/rooms_controller.dart';
import '../utils/room_helpers.dart';

/// Create or edit a multi-bot group room (AC-13.6, §16.4 #8).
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
  late RoomRoutingMode _routingMode;
  String? _coordinatorBotId;
  late int _maxBotTurns;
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
    _routingMode = e?.routingMode ?? 'round_robin';
    _coordinatorBotId = e?.coordinatorBotId;
    _maxBotTurns = (e?.maxBotTurns ?? 5).clamp(1, 10);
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
          _coordinatorBotId ??= botId;
        }
      } else {
        _selectedBotIds.remove(botId);
        if (_coordinatorBotId == botId) {
          _coordinatorBotId =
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
    if (_routingMode == 'coordinator') {
      final pool = _isEditing
          ? widget.existing!.participants.map((p) => p.botId).toSet()
          : _selectedBotIds;
      if (_coordinatorBotId == null || !pool.contains(_coordinatorBotId)) {
        setState(() => _error = 'Select a coordinator bot from the room.');
        return;
      }
    }

    setState(() {
      _saving = true;
      _error = null;
    });

    final ctrl = ref.read(roomsControllerProvider.notifier);
    final instructions = _instructionsCtrl.text.trim();
    try {
      if (_isEditing) {
        final updated = await ctrl.updateRoom(
          widget.existing!.id,
          title: _titleCtrl.text.trim(),
          roomInstructions: instructions.isEmpty ? null : instructions,
          clearRoomInstructions: instructions.isEmpty,
          routingMode: _routingMode,
          coordinatorBotId:
              _routingMode == 'coordinator' ? _coordinatorBotId : null,
          clearCoordinatorBotId: _routingMode != 'coordinator',
          maxBotTurns: _maxBotTurns,
        );
        if (mounted) Navigator.of(context).pop(updated);
      } else {
        final created = await ctrl.createRoom(
          title: _titleCtrl.text.trim(),
          botIds: _selectedBotIds.toList(),
          roomInstructions: instructions.isEmpty ? null : instructions,
          routingMode: _routingMode,
          coordinatorBotId:
              _routingMode == 'coordinator' ? _coordinatorBotId : null,
          maxBotTurns: _maxBotTurns,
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
    final coordinatorPool = _isEditing
        ? widget.existing!.participants
            .map((p) => (
                  id: p.botId,
                  name: resolveParticipant(p, {
                    for (final b in widget.bots) b.id: b,
                  }).name,
                ))
            .toList()
        : widget.bots
            .where((b) => _selectedBotIds.contains(b.id))
            .map((b) => (id: b.id, name: b.name))
            .toList();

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
                const SizedBox(height: 14),
                Text('Routing mode', style: theme.textTheme.titleSmall),
                const SizedBox(height: 6),
                SegmentedButton<RoomRoutingMode>(
                  key: const Key('room_routing_mode_selector'),
                  segments: const [
                    ButtonSegment(
                      value: 'round_robin',
                      icon: Icon(Icons.loop, size: 16),
                      label: Text('Round Robin'),
                    ),
                    ButtonSegment(
                      value: 'coordinator',
                      icon: Icon(Icons.hub_outlined, size: 16),
                      label: Text('Coordinator'),
                    ),
                  ],
                  selected: {_routingMode},
                  onSelectionChanged: (s) {
                    final next = s.first;
                    setState(() {
                      _routingMode = next;
                      if (next == 'coordinator' &&
                          (_coordinatorBotId == null ||
                              !coordinatorPool
                                  .any((p) => p.id == _coordinatorBotId))) {
                        _coordinatorBotId = coordinatorPool.isNotEmpty
                            ? coordinatorPool.first.id
                            : null;
                      }
                    });
                  },
                ),
                if (_routingMode == 'coordinator') ...[
                  const SizedBox(height: 12),
                  DropdownButtonFormField<String>(
                    key: const Key('room_coordinator_dropdown'),
                    initialValue: coordinatorPool
                            .any((p) => p.id == _coordinatorBotId)
                        ? _coordinatorBotId
                        : null,
                    decoration: const InputDecoration(
                      labelText: 'Coordinator bot',
                    ),
                    items: [
                      for (final p in coordinatorPool)
                        DropdownMenuItem(value: p.id, child: Text(p.name)),
                    ],
                    onChanged: (v) => setState(() => _coordinatorBotId = v),
                  ),
                ],
                const SizedBox(height: 14),
                Row(
                  children: [
                    Text('Max bot turns', style: theme.textTheme.titleSmall),
                    const Spacer(),
                    Text(
                      '$_maxBotTurns',
                      key: const Key('room_max_turns_value'),
                      style: theme.textTheme.labelLarge?.copyWith(
                        color: scheme.primary,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ],
                ),
                Slider(
                  key: const Key('room_max_turns_slider'),
                  value: _maxBotTurns.toDouble(),
                  min: 1,
                  max: 10,
                  divisions: 9,
                  label: '$_maxBotTurns',
                  onChanged: (v) => setState(() => _maxBotTurns = v.round()),
                ),
                if (!_isEditing) ...[
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Text('Participants (min 2)',
                          style: theme.textTheme.titleSmall),
                      const Spacer(),
                      Text(
                        '${_selectedBotIds.length} / 10 selected',
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: _selectedBotIds.length >= 2
                              ? scheme.primary
                              : scheme.error,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 4),
                  if (widget.bots.length < 2)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      child: Text(
                        'Create at least 2 bots before creating a group room.',
                        style: theme.textTheme.bodySmall?.copyWith(
                          color: scheme.error,
                        ),
                      ),
                    )
                  else
                    for (final bot in widget.bots)
                      CheckboxListTile(
                        key: Key('room_bot_checkbox_${bot.id}'),
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        value: _selectedBotIds.contains(bot.id),
                        title: Text(bot.name),
                        subtitle: bot.description != null &&
                                bot.description!.isNotEmpty
                            ? Text(
                                bot.description!,
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              )
                            : null,
                        onChanged: (checked) =>
                            _toggleBot(bot.id, checked == true),
                      ),
                ],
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
          child: Text(_saving
              ? 'Saving...'
              : (_isEditing ? 'Save' : 'Create Room')),
        ),
      ],
    );
  }
}
