import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/api/api_error.dart';
import '../../core/widgets/adaptive_shell.dart';
import '../bots/data/bots_repository.dart';
import '../chat/data/chat_repository.dart';
import '../chat/models/bot.dart';
import '../chat/models/conversation.dart';
import '../chat/state/chat_controller.dart';
import 'data/routines_repository.dart';
import 'models/routine_model.dart';

class RoutinesScreen extends ConsumerStatefulWidget {
  const RoutinesScreen({super.key});

  @override
  ConsumerState<RoutinesScreen> createState() => _RoutinesScreenState();
}

class _RoutinesScreenState extends ConsumerState<RoutinesScreen> {
  List<RoutineModel> _routines = const [];
  List<BotModel> _bots = const [];
  List<ConversationModel> _conversations = const [];
  final Set<String> _busyIds = {};
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    Future.microtask(_load);
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final routines = await ref.read(routinesRepositoryProvider).listRoutines();
      List<BotModel> bots = const [];
      List<ConversationModel> conversations = const [];
      try {
        bots = await ref.read(botsRepositoryProvider).listBots();
      } catch (_) {}
      try {
        conversations =
            await ref.read(chatRepositoryProvider).listConversations(limit: 100);
      } catch (_) {}
      if (!mounted) return;
      setState(() {
        _routines = routines;
        _bots = bots;
        _conversations = conversations;
        _loading = false;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _loading = false;
      });
    }
  }

  String _botName(String botId) =>
      _bots.where((b) => b.id == botId).firstOrNull?.name ?? 'Bot';

  Future<void> _togglePause(RoutineModel r) async {
    setState(() => _busyIds.add(r.id));
    try {
      final repo = ref.read(routinesRepositoryProvider);
      if (r.isPaused) {
        await repo.resumeRoutine(r.id);
      } else {
        await repo.pauseRoutine(r.id);
      }
      if (mounted) await _load();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Failed: ${e.message}')),
      );
    } finally {
      if (mounted) setState(() => _busyIds.remove(r.id));
    }
  }

  Future<void> _runNow(RoutineModel r) async {
    setState(() => _busyIds.add(r.id));
    try {
      final run = await ref.read(routinesRepositoryProvider).runNow(r.id);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Triggered "${r.name}" (status: ${run.status})')),
      );
      await _load();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Run failed: ${e.message}')),
      );
    } finally {
      if (mounted) setState(() => _busyIds.remove(r.id));
    }
  }

  Future<void> _openEditor({RoutineModel? existing}) async {
    if (_bots.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Create a bot before creating a routine.')),
      );
      return;
    }
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _RoutineEditorDialog(
        existing: existing,
        bots: _bots,
        conversations: _conversations,
      ),
    );
    if (saved == true && mounted) {
      await _load();
    }
  }

  Future<void> _openHistory(RoutineModel routine) async {
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (_) => _RoutineHistorySheet(routine: routine),
    );
  }

  Future<void> _delete(RoutineModel r) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete "${r.name}"?'),
        content: const Text('This removes the schedule and its run history.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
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
    if (ok != true) return;
    try {
      await ref.read(routinesRepositoryProvider).deleteRoutine(r.id);
      if (mounted) await _load();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Delete failed: ${e.message}')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final dtFmt = DateFormat.yMMMd().add_Hm();

    return ManagementScaffold(
      currentRoute: '/routines',
      title: 'Routines',
      actions: [
        IconButton(
          tooltip: 'Refresh',
          onPressed: _load,
          icon: const Icon(Icons.refresh),
        ),
      ],
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('create_routine_button'),
        onPressed: () => _openEditor(),
        icon: const Icon(Icons.add),
        label: const Text('New Routine'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Center(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(_error!, style: TextStyle(color: scheme.error)),
                      const SizedBox(height: 12),
                      FilledButton(onPressed: _load, child: const Text('Retry')),
                    ],
                  ),
                )
              : _routines.isEmpty
                  ? Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.schedule_outlined,
                              size: 48, color: scheme.primary),
                          const SizedBox(height: 12),
                          const Text('No scheduled routines yet.'),
                        ],
                      ),
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
                      itemCount: _routines.length,
                      itemBuilder: (context, index) {
                        final r = _routines[index];
                        final busy = _busyIds.contains(r.id);

                        return Card(
                          margin: const EdgeInsets.only(bottom: 10),
                          child: Padding(
                            padding: const EdgeInsets.all(14),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Expanded(
                                      child: Column(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                          Row(
                                            children: [
                                              Flexible(
                                                child: Text(
                                                  r.name,
                                                  style: Theme.of(context)
                                                      .textTheme
                                                      .titleMedium,
                                                ),
                                              ),
                                              const SizedBox(width: 8),
                                              Chip(
                                                visualDensity:
                                                    VisualDensity.compact,
                                                backgroundColor: r.isPaused
                                                    ? scheme.surfaceContainerHighest
                                                    : scheme.primaryContainer,
                                                label: Text(
                                                  r.isPaused ? 'Paused' : 'Active',
                                                ),
                                              ),
                                              if (r.lastStatus != null) ...[
                                                const SizedBox(width: 4),
                                                Chip(
                                                  visualDensity:
                                                      VisualDensity.compact,
                                                  label: Text(r.lastStatus!),
                                                ),
                                              ],
                                            ],
                                          ),
                                          const SizedBox(height: 4),
                                          Text(
                                            '${_botName(r.botId)} • ${r.scheduleType}: ${r.scheduleExpr} (${r.timezone})',
                                            style: Theme.of(context)
                                                .textTheme
                                                .labelMedium
                                                ?.copyWith(
                                                  color: scheme.onSurfaceVariant,
                                                ),
                                          ),
                                          const SizedBox(height: 4),
                                          Text(
                                            r.prompt,
                                            maxLines: 2,
                                            overflow: TextOverflow.ellipsis,
                                            style: Theme.of(context)
                                                .textTheme
                                                .bodySmall,
                                          ),
                                          const SizedBox(height: 6),
                                          Wrap(
                                            spacing: 12,
                                            children: [
                                              if (r.nextRunAt != null)
                                                Text(
                                                  'Next: ${dtFmt.format(r.nextRunAt!.toLocal())}',
                                                  style: Theme.of(context)
                                                      .textTheme
                                                      .labelSmall,
                                                ),
                                              if (r.lastRunAt != null)
                                                Text(
                                                  'Last: ${dtFmt.format(r.lastRunAt!.toLocal())}',
                                                  style: Theme.of(context)
                                                      .textTheme
                                                      .labelSmall,
                                                ),
                                            ],
                                          ),
                                        ],
                                      ),
                                    ),
                                    IconButton(
                                      tooltip: 'Edit',
                                      onPressed: () => _openEditor(existing: r),
                                      icon: const Icon(Icons.edit_outlined),
                                    ),
                                    IconButton(
                                      tooltip: 'Delete',
                                      onPressed: () => _delete(r),
                                      icon: Icon(Icons.delete_outline,
                                          color: scheme.error),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 10),
                                Wrap(
                                  spacing: 8,
                                  runSpacing: 6,
                                  children: [
                                    OutlinedButton.icon(
                                      key: Key('toggle_routine_${r.id}'),
                                      onPressed:
                                          busy ? null : () => _togglePause(r),
                                      icon: Icon(
                                        r.isPaused
                                            ? Icons.play_arrow
                                            : Icons.pause,
                                        size: 18,
                                      ),
                                      label:
                                          Text(r.isPaused ? 'Resume' : 'Pause'),
                                    ),
                                    FilledButton.tonalIcon(
                                      key: Key('run_routine_${r.id}'),
                                      onPressed: busy ? null : () => _runNow(r),
                                      icon: const Icon(Icons.bolt, size: 18),
                                      label: const Text('Run now'),
                                    ),
                                    OutlinedButton.icon(
                                      key: Key('history_routine_${r.id}'),
                                      onPressed: () => _openHistory(r),
                                      icon: const Icon(Icons.history, size: 18),
                                      label: const Text('History'),
                                    ),
                                  ],
                                ),
                              ],
                            ),
                          ),
                        );
                      },
                    ),
    );
  }
}

class _RoutineEditorDialog extends ConsumerStatefulWidget {
  const _RoutineEditorDialog({
    this.existing,
    required this.bots,
    required this.conversations,
  });

  final RoutineModel? existing;
  final List<BotModel> bots;
  final List<ConversationModel> conversations;

  @override
  ConsumerState<_RoutineEditorDialog> createState() =>
      _RoutineEditorDialogState();
}

class _RoutineEditorDialogState extends ConsumerState<_RoutineEditorDialog> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _nameCtrl;
  late final TextEditingController _promptCtrl;
  late final TextEditingController _exprCtrl;
  late final TextEditingController _tzCtrl;
  late String _botId;
  String _scheduleType = 'cron';
  String _deliveryMode = 'dedicated';
  String? _conversationId;
  bool _saving = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    _nameCtrl = TextEditingController(text: e?.name ?? '');
    _promptCtrl = TextEditingController(text: e?.prompt ?? '');
    _exprCtrl = TextEditingController(text: e?.scheduleExpr ?? '0 9 * * 1-5');
    _tzCtrl = TextEditingController(text: e?.timezone ?? 'UTC');
    _botId = e?.botId ?? widget.bots.first.id;
    _scheduleType = e?.scheduleType ?? 'cron';
    _deliveryMode = e?.deliveryMode ?? 'dedicated';
    _conversationId = e?.conversationId;
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _promptCtrl.dispose();
    _exprCtrl.dispose();
    _tzCtrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (_deliveryMode == 'existing' && _conversationId == null) {
      setState(() => _error = 'Select a target conversation.');
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    final repo = ref.read(routinesRepositoryProvider);
    try {
      if (widget.existing == null) {
        await repo.createRoutine(
          botId: _botId,
          name: _nameCtrl.text.trim(),
          prompt: _promptCtrl.text.trim(),
          scheduleType: _scheduleType,
          scheduleExpr: _exprCtrl.text.trim(),
          timezone: _tzCtrl.text.trim().isEmpty ? 'UTC' : _tzCtrl.text.trim(),
          deliveryMode: _deliveryMode,
          conversationId: _conversationId,
        );
      } else {
        await repo.updateRoutine(
          widget.existing!.id,
          botId: _botId,
          name: _nameCtrl.text.trim(),
          prompt: _promptCtrl.text.trim(),
          scheduleType: _scheduleType,
          scheduleExpr: _exprCtrl.text.trim(),
          timezone: _tzCtrl.text.trim().isEmpty ? 'UTC' : _tzCtrl.text.trim(),
          deliveryMode: _deliveryMode,
          conversationId: _conversationId,
        );
      }
      if (mounted) Navigator.of(context).pop(true);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final exprHint = switch (_scheduleType) {
      'interval' => 'e.g. 30m, 2h, 1d',
      'once' => 'e.g. 2026-12-31T09:00:00Z',
      _ => 'e.g. 0 9 * * 1-5',
    };

    return AlertDialog(
      title: Text(widget.existing == null ? 'New Routine' : 'Edit Routine'),
      content: SizedBox(
        width: 500,
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (_error != null)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: Text(_error!, style: TextStyle(color: scheme.error)),
                  ),
                TextFormField(
                  controller: _nameCtrl,
                  decoration: const InputDecoration(labelText: 'Name'),
                  validator: (v) =>
                      (v == null || v.trim().isEmpty) ? 'Required' : null,
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: widget.bots.any((b) => b.id == _botId)
                      ? _botId
                      : widget.bots.first.id,
                  decoration: const InputDecoration(labelText: 'Bot'),
                  items: [
                    for (final b in widget.bots)
                      DropdownMenuItem(value: b.id, child: Text(b.name)),
                  ],
                  onChanged: (v) {
                    if (v != null) setState(() => _botId = v);
                  },
                ),
                const SizedBox(height: 10),
                TextFormField(
                  controller: _promptCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Prompt',
                    alignLabelWithHint: true,
                  ),
                  minLines: 3,
                  maxLines: 6,
                  validator: (v) =>
                      (v == null || v.trim().isEmpty) ? 'Required' : null,
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: _scheduleType,
                  decoration: const InputDecoration(labelText: 'Schedule Type'),
                  items: const [
                    DropdownMenuItem(value: 'cron', child: Text('Cron')),
                    DropdownMenuItem(
                        value: 'interval', child: Text('Interval')),
                    DropdownMenuItem(value: 'once', child: Text('Once')),
                  ],
                  onChanged: (v) {
                    if (v != null) setState(() => _scheduleType = v);
                  },
                ),
                const SizedBox(height: 10),
                TextFormField(
                  controller: _exprCtrl,
                  decoration: InputDecoration(
                    labelText: 'Schedule Expression',
                    helperText: exprHint,
                  ),
                  validator: (v) =>
                      (v == null || v.trim().isEmpty) ? 'Required' : null,
                ),
                const SizedBox(height: 10),
                TextFormField(
                  controller: _tzCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Timezone (IANA)',
                    helperText: 'e.g. UTC, America/New_York',
                  ),
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: _deliveryMode,
                  decoration: const InputDecoration(labelText: 'Delivery Mode'),
                  items: const [
                    DropdownMenuItem(
                      value: 'dedicated',
                      child: Text('Dedicated thread'),
                    ),
                    DropdownMenuItem(
                      value: 'existing',
                      child: Text('Existing conversation'),
                    ),
                  ],
                  onChanged: (v) {
                    if (v != null) setState(() => _deliveryMode = v);
                  },
                ),
                if (_deliveryMode == 'existing') ...[
                  const SizedBox(height: 10),
                  DropdownButtonFormField<String>(
                    initialValue: widget.conversations
                            .any((c) => c.id == _conversationId)
                        ? _conversationId
                        : null,
                    decoration:
                        const InputDecoration(labelText: 'Conversation'),
                    items: [
                      for (final c in widget.conversations)
                        DropdownMenuItem(
                          value: c.id,
                          child: Text(
                            c.title,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                    ],
                    onChanged: (v) => setState(() => _conversationId = v),
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: _saving ? null : () => Navigator.of(context).pop(false),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: _saving ? null : _save,
          child: Text(_saving ? 'Saving...' : 'Save'),
        ),
      ],
    );
  }
}

class _RoutineHistorySheet extends ConsumerStatefulWidget {
  const _RoutineHistorySheet({required this.routine});

  final RoutineModel routine;

  @override
  ConsumerState<_RoutineHistorySheet> createState() =>
      _RoutineHistorySheetState();
}

class _RoutineHistorySheetState extends ConsumerState<_RoutineHistorySheet> {
  List<RoutineRunModel> _runs = const [];
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    Future.microtask(_load);
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final runs = await ref
          .read(routinesRepositoryProvider)
          .listRuns(widget.routine.id);
      if (!mounted) return;
      setState(() {
        _runs = runs;
        _loading = false;
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.message;
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final dtFmt = DateFormat.yMMMd().add_Hms();

    return DraggableScrollableSheet(
      expand: false,
      initialChildSize: 0.65,
      maxChildSize: 0.9,
      minChildSize: 0.4,
      builder: (context, scrollCtrl) => Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 14, 8, 8),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    'Run History: ${widget.routine.name}',
                    style: Theme.of(context).textTheme.titleMedium,
                  ),
                ),
                IconButton(
                  icon: const Icon(Icons.refresh),
                  onPressed: _load,
                ),
                IconButton(
                  icon: const Icon(Icons.close),
                  onPressed: () => Navigator.of(context).pop(),
                ),
              ],
            ),
          ),
          const Divider(height: 1),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : _error != null
                    ? Center(
                        child: Text(_error!,
                            style: TextStyle(color: scheme.error)),
                      )
                    : _runs.isEmpty
                        ? const Center(child: Text('No runs recorded yet.'))
                        : ListView.separated(
                            controller: scrollCtrl,
                            padding: const EdgeInsets.all(16),
                            itemCount: _runs.length,
                            separatorBuilder: (_, _) =>
                                const SizedBox(height: 8),
                            itemBuilder: (context, index) {
                              final run = _runs[index];
                              return Card(
                                child: Padding(
                                  padding: const EdgeInsets.all(12),
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Row(
                                        children: [
                                          Chip(
                                            visualDensity:
                                                VisualDensity.compact,
                                            backgroundColor: run.status ==
                                                    'failed'
                                                ? scheme.errorContainer
                                                : scheme.primaryContainer,
                                            label: Text(run.status),
                                          ),
                                          const SizedBox(width: 8),
                                          Expanded(
                                            child: Text(
                                              dtFmt.format(
                                                  run.startedAt.toLocal()),
                                              style: Theme.of(context)
                                                  .textTheme
                                                  .labelSmall,
                                            ),
                                          ),
                                          if (run.durationMs != null)
                                            Text(
                                              '${run.durationMs} ms',
                                              style: Theme.of(context)
                                                  .textTheme
                                                  .labelSmall,
                                            ),
                                        ],
                                      ),
                                      if (run.outputSummary != null &&
                                          run.outputSummary!.isNotEmpty)
                                        Padding(
                                          padding:
                                              const EdgeInsets.only(top: 6),
                                          child: Text(run.outputSummary!),
                                        ),
                                      if (run.errorMessage != null &&
                                          run.errorMessage!.isNotEmpty)
                                        Padding(
                                          padding:
                                              const EdgeInsets.only(top: 6),
                                          child: Text(
                                            run.errorMessage!,
                                            style: TextStyle(
                                              color: scheme.error,
                                              fontSize: 12,
                                            ),
                                          ),
                                        ),
                                      if (run.conversationId != null &&
                                          run.conversationId!.isNotEmpty)
                                        Align(
                                          alignment: Alignment.centerLeft,
                                          child: TextButton.icon(
                                            onPressed: () {
                                              final convId = run.conversationId!;
                                              Navigator.of(context).pop();
                                              ref
                                                  .read(chatControllerProvider
                                                      .notifier)
                                                  .selectConversation(convId);
                                              GoRouter.maybeOf(context)?.go(
                                                '/chat?conversationId=$convId',
                                              );
                                            },
                                            icon: const Icon(
                                              Icons.open_in_new,
                                              size: 16,
                                            ),
                                            label:
                                                const Text('Open conversation'),
                                          ),
                                        ),
                                    ],
                                  ),
                                ),
                              );
                            },
                          ),
          ),
        ],
      ),
    );
  }
}
