import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';
import 'package:uuid/uuid.dart';

import '../../../core/api/api_error.dart';
import '../models/room_models.dart';
import '../state/rooms_controller.dart';
import '../utils/room_helpers.dart';

const _uuid = Uuid();

/// Create or edit a team workflow for a group room (§17.4–17.6).
class WorkflowFormDialog extends ConsumerStatefulWidget {
  const WorkflowFormDialog({
    super.key,
    required this.roomId,
    required this.participants,
    this.existing,
  });

  final String roomId;
  final List<ResolvedParticipant> participants;
  final WorkflowModel? existing;

  @override
  ConsumerState<WorkflowFormDialog> createState() => _WorkflowFormDialogState();
}

class _StepDraft {
  _StepDraft({
    required this.id,
    required String title,
    required this.botIds,
    required String instructions,
    required this.mode,
  })  : titleCtrl = TextEditingController(text: title),
        instructionsCtrl = TextEditingController(text: instructions);

  final String id;
  final TextEditingController titleCtrl;
  final TextEditingController instructionsCtrl;
  List<String> botIds;
  WorkflowStepMode mode;

  void dispose() {
    titleCtrl.dispose();
    instructionsCtrl.dispose();
  }
}

class _WorkflowFormDialogState extends ConsumerState<WorkflowFormDialog> {
  late final TextEditingController _nameCtrl;
  late final TextEditingController _descCtrl;
  late final TextEditingController _rulesCtrl;
  late bool _isDefault;
  late List<_StepDraft> _steps;
  bool _saving = false;
  String? _error;

  bool get _isEditing => widget.existing != null;

  _StepDraft _makeEmptyStep() {
    final defaultBot = widget.participants.isNotEmpty
        ? [widget.participants.first.botId]
        : <String>[];
    return _StepDraft(
      id: _uuid.v4(),
      title: '',
      botIds: defaultBot,
      instructions: '',
      mode: 'sequential',
    );
  }

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    _nameCtrl = TextEditingController(text: e?.name ?? '');
    _descCtrl = TextEditingController(text: e?.description ?? '');
    _rulesCtrl = TextEditingController(text: e?.rules ?? '');
    _isDefault = e?.isDefault ?? false;

    final validIds = widget.participants.map((p) => p.botId).toSet();
    if (e != null && e.steps.isNotEmpty) {
      _steps = e.steps
          .map(
            (s) => _StepDraft(
              id: s.id.isNotEmpty ? s.id : _uuid.v4(),
              title: s.title,
              botIds: s.botIds.where(validIds.contains).toList(),
              instructions: s.instructions,
              mode: s.mode,
            ),
          )
          .toList();
    } else {
      _steps = [_makeEmptyStep()];
    }
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _descCtrl.dispose();
    _rulesCtrl.dispose();
    for (final s in _steps) {
      s.dispose();
    }
    super.dispose();
  }

  void _addStep() {
    if (_steps.length >= 20) return;
    setState(() {
      _steps.add(_makeEmptyStep());
      _error = null;
    });
  }

  void _removeStep(int index) {
    if (_steps.length <= 1) return;
    setState(() {
      final removed = _steps.removeAt(index);
      removed.dispose();
      _error = null;
    });
  }

  void _moveStep(int index, int delta) {
    final target = index + delta;
    if (target < 0 || target >= _steps.length) return;
    setState(() {
      final moved = _steps.removeAt(index);
      _steps.insert(target, moved);
    });
  }

  void _toggleStepBot(int index, String botId) {
    setState(() {
      final step = _steps[index];
      if (step.botIds.contains(botId)) {
        step.botIds = step.botIds.where((id) => id != botId).toList();
      } else if (step.botIds.length < 10) {
        step.botIds = [...step.botIds, botId];
      }
      _error = null;
    });
  }

  Future<void> _save() async {
    final name = _nameCtrl.text.trim();
    if (name.isEmpty) {
      setState(() => _error = 'Workflow name is required.');
      return;
    }
    if (name.length > 120) {
      setState(() => _error = 'Workflow name must be 120 characters or fewer.');
      return;
    }
    if (_steps.isEmpty || _steps.length > 20) {
      setState(() => _error = 'A workflow must have between 1 and 20 steps.');
      return;
    }
    final stepModels = <WorkflowStepModel>[];
    for (var i = 0; i < _steps.length; i++) {
      final s = _steps[i];
      final title = s.titleCtrl.text.trim();
      if (title.isEmpty) {
        setState(() => _error = 'Step ${i + 1} needs a title.');
        return;
      }
      if (title.length > 120) {
        setState(
          () => _error = 'Step ${i + 1} title must be 120 characters or fewer.',
        );
        return;
      }
      if (s.botIds.isEmpty || s.botIds.length > 10) {
        setState(
          () => _error =
              'Step ${i + 1} must select between 1 and 10 member bots.',
        );
        return;
      }
      stepModels.add(
        WorkflowStepModel(
          id: s.id,
          title: title,
          botIds: List<String>.from(s.botIds),
          instructions: s.instructionsCtrl.text.trim(),
          mode: s.mode,
        ),
      );
    }

    setState(() {
      _saving = true;
      _error = null;
    });

    final ctrl = ref.read(roomsControllerProvider.notifier);
    try {
      final saved = _isEditing
          ? await ctrl.updateWorkflow(
              widget.roomId,
              widget.existing!.id,
              name: name,
              description: _descCtrl.text.trim(),
              rules: _rulesCtrl.text.trim(),
              isDefault: _isDefault,
              steps: stepModels,
            )
          : await ctrl.createWorkflow(
              widget.roomId,
              name: name,
              description: _descCtrl.text.trim(),
              rules: _rulesCtrl.text.trim(),
              isDefault: _isDefault,
              steps: stepModels,
            );
      if (mounted) Navigator.of(context).pop(saved);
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

    return AlertDialog(
      key: const Key('workflow_form_dialog'),
      title: Text(_isEditing ? 'Edit Workflow' : 'Create Workflow'),
      content: SizedBox(
        width: 540,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (_error != null)
                Container(
                  key: const Key('workflow_form_error'),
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
              TextField(
                key: const Key('workflow_name_field'),
                controller: _nameCtrl,
                maxLength: 120,
                decoration: const InputDecoration(
                  labelText: 'Workflow name',
                  hintText: 'e.g. Research & Review Pipeline',
                ),
              ),
              const SizedBox(height: 8),
              TextField(
                key: const Key('workflow_description_field'),
                controller: _descCtrl,
                decoration: const InputDecoration(
                  labelText: 'When to use it',
                  hintText: 'e.g. Use for proposals needing parallel research',
                ),
              ),
              const SizedBox(height: 10),
              TextField(
                key: const Key('workflow_rules_field'),
                controller: _rulesCtrl,
                minLines: 2,
                maxLines: 4,
                decoration: const InputDecoration(
                  labelText: 'Working rules (optional)',
                  hintText: 'Shared collaboration guidelines for the team...',
                ),
              ),
              const SizedBox(height: 8),
              CheckboxListTile(
                key: const Key('workflow_default_checkbox'),
                value: _isDefault,
                onChanged: (v) => setState(() => _isDefault = v ?? false),
                contentPadding: EdgeInsets.zero,
                controlAffinity: ListTileControlAffinity.leading,
                title: const Text('Set as default workflow for this group'),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Text(
                    'Steps (${_steps.length}/20)',
                    style: theme.textTheme.titleSmall,
                  ),
                  const Spacer(),
                  TextButton.icon(
                    key: const Key('add_workflow_step_button'),
                    onPressed: _steps.length >= 20 ? null : _addStep,
                    icon: const Icon(Icons.add, size: 16),
                    label: const Text('Add step'),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              for (var i = 0; i < _steps.length; i++)
                _buildStepCard(context, i, _steps[i]),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _saving ? null : () => Navigator.of(context).pop(),
          child: const Text('Cancel'),
        ),
        FilledButton(
          key: const Key('save_workflow_button'),
          onPressed: _saving ? null : _save,
          child: _saving
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(_isEditing ? 'Save Changes' : 'Create Workflow'),
        ),
      ],
    );
  }

  Widget _buildStepCard(BuildContext context, int index, _StepDraft step) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Card(
      key: Key('workflow_step_card_$index'),
      margin: const EdgeInsets.only(bottom: 10),
      elevation: 0,
      color: scheme.surfaceContainerLow,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
        side: BorderSide(color: scheme.outlineVariant),
      ),
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Text(
                  'Step ${index + 1}',
                  style: theme.textTheme.labelLarge?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const Spacer(),
                IconButton(
                  key: Key('workflow_step_up_$index'),
                  tooltip: 'Move up',
                  visualDensity: VisualDensity.compact,
                  onPressed: index == 0 ? null : () => _moveStep(index, -1),
                  icon: const Icon(Icons.arrow_upward, size: 16),
                ),
                IconButton(
                  key: Key('workflow_step_down_$index'),
                  tooltip: 'Move down',
                  visualDensity: VisualDensity.compact,
                  onPressed: index == _steps.length - 1
                      ? null
                      : () => _moveStep(index, 1),
                  icon: const Icon(Icons.arrow_downward, size: 16),
                ),
                IconButton(
                  key: Key('workflow_step_remove_$index'),
                  tooltip: 'Remove step',
                  visualDensity: VisualDensity.compact,
                  onPressed: _steps.length <= 1
                      ? null
                      : () => _removeStep(index),
                  icon: Icon(
                    Icons.delete_outline,
                    size: 16,
                    color: _steps.length <= 1
                        ? scheme.onSurfaceVariant
                        : scheme.error,
                  ),
                ),
              ],
            ),
            TextField(
              key: Key('workflow_step_title_$index'),
              controller: step.titleCtrl,
              maxLength: 120,
              decoration: const InputDecoration(
                labelText: 'Step title',
                hintText: 'e.g. Research options',
                isDense: true,
              ),
            ),
            const SizedBox(height: 8),
            SegmentedButton<WorkflowStepMode>(
              key: Key('workflow_step_mode_$index'),
              segments: const [
                ButtonSegment(
                  value: 'sequential',
                  label: Text('Sequential'),
                ),
                ButtonSegment(
                  value: 'parallel',
                  label: Text('Parallel'),
                ),
              ],
              selected: {step.mode},
              onSelectionChanged: (s) {
                setState(() => step.mode = s.first);
              },
            ),
            const SizedBox(height: 8),
            Text(
              'Member bots (${step.botIds.length}/10)',
              style: theme.textTheme.labelSmall?.copyWith(
                color: scheme.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: 4),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final p in widget.participants)
                  FilterChip(
                    key: Key('workflow_step_${index}_bot_${p.botId}'),
                    label: Text(p.name),
                    selected: step.botIds.contains(p.botId),
                    onSelected: (_) => _toggleStepBot(index, p.botId),
                  ),
              ],
            ),
            const SizedBox(height: 8),
            TextField(
              key: Key('workflow_step_instructions_$index'),
              controller: step.instructionsCtrl,
              minLines: 1,
              maxLines: 3,
              decoration: const InputDecoration(
                labelText: 'Step instructions (optional)',
                isDense: true,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
