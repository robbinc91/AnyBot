import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/api/api_error.dart';
import '../../core/widgets/adaptive_shell.dart';
import '../bots/data/bots_repository.dart';
import '../chat/models/bot.dart';
import 'data/memories_repository.dart';
import 'models/memory_model.dart';

class MemoriesScreen extends ConsumerStatefulWidget {
  const MemoriesScreen({super.key});

  @override
  ConsumerState<MemoriesScreen> createState() => _MemoriesScreenState();
}

class _MemoriesScreenState extends ConsumerState<MemoriesScreen> {
  final _searchCtrl = TextEditingController();
  List<MemoryModel> _memories = const [];
  List<BotModel> _bots = const [];
  String _scopeFilter = 'all'; // 'all' | 'global' | 'bot'
  String? _botFilterId;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    Future.microtask(_loadInitial);
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadInitial() async {
    try {
      final bots = await ref.read(botsRepositoryProvider).listBots();
      if (mounted) setState(() => _bots = bots);
    } catch (_) {
      // Non-fatal.
    }
    await _load();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final list = await ref.read(memoriesRepositoryProvider).listMemories(
            scope: _scopeFilter,
            botId: _scopeFilter == 'bot' ? _botFilterId : null,
            query: _searchCtrl.text,
          );
      if (!mounted) return;
      setState(() {
        _memories = list;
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

  String _botName(String? botId) {
    if (botId == null) return 'Bot';
    return _bots.where((b) => b.id == botId).firstOrNull?.name ?? 'Bot';
  }

  Future<void> _openEditor({MemoryModel? existing}) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _MemoryEditorDialog(existing: existing, bots: _bots),
    );
    if (saved == true && mounted) {
      await _load();
    }
  }

  Future<void> _delete(MemoryModel mem) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete memory?'),
        content: Text(
          mem.content,
          maxLines: 4,
          overflow: TextOverflow.ellipsis,
        ),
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
      await ref.read(memoriesRepositoryProvider).deleteMemory(mem.id);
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
    final dateFmt = DateFormat.yMMMd();

    return ManagementScaffold(
      currentRoute: '/memories',
      title: 'Memories',
      actions: [
        IconButton(
          tooltip: 'Refresh',
          onPressed: _load,
          icon: const Icon(Icons.refresh),
        ),
      ],
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('create_memory_button'),
        onPressed: () => _openEditor(),
        icon: const Icon(Icons.add),
        label: const Text('Add Memory'),
      ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                TextField(
                  key: const Key('memory_search_field'),
                  controller: _searchCtrl,
                  decoration: InputDecoration(
                    hintText: 'Search memories...',
                    prefixIcon: const Icon(Icons.search),
                    isDense: true,
                    suffixIcon: _searchCtrl.text.isEmpty
                        ? null
                        : IconButton(
                            icon: const Icon(Icons.clear),
                            onPressed: () {
                              _searchCtrl.clear();
                              _load();
                            },
                          ),
                  ),
                  onSubmitted: (_) => _load(),
                  onChanged: (_) => setState(() {}),
                ),
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    ChoiceChip(
                      key: const Key('memory_filter_all'),
                      label: const Text('All'),
                      selected: _scopeFilter == 'all',
                      onSelected: (_) {
                        setState(() {
                          _scopeFilter = 'all';
                          _botFilterId = null;
                        });
                        _load();
                      },
                    ),
                    ChoiceChip(
                      key: const Key('memory_filter_global'),
                      label: const Text('Global'),
                      selected: _scopeFilter == 'global',
                      onSelected: (_) {
                        setState(() {
                          _scopeFilter = 'global';
                          _botFilterId = null;
                        });
                        _load();
                      },
                    ),
                    ChoiceChip(
                      key: const Key('memory_filter_bot'),
                      label: const Text('Bot-specific'),
                      selected: _scopeFilter == 'bot',
                      onSelected: (_) {
                        setState(() => _scopeFilter = 'bot');
                        _load();
                      },
                    ),
                    if (_scopeFilter == 'bot' && _bots.isNotEmpty)
                      SizedBox(
                        width: 240,
                        child: DropdownButtonFormField<String?>(
                          initialValue: _botFilterId,
                          isExpanded: true,
                          isDense: true,
                          decoration: const InputDecoration(
                            labelText: 'Bot',
                            isDense: true,
                          ),
                          items: [
                            const DropdownMenuItem<String?>(
                              value: null,
                              child: Text('All bots'),
                            ),
                            for (final b in _bots)
                              DropdownMenuItem<String?>(
                                value: b.id,
                                child: Text(b.name),
                              ),
                          ],
                          onChanged: (v) {
                            setState(() => _botFilterId = v);
                            _load();
                          },
                        ),
                      ),
                  ],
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
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(_error!, style: TextStyle(color: scheme.error)),
                            const SizedBox(height: 12),
                            FilledButton(
                                onPressed: _load, child: const Text('Retry')),
                          ],
                        ),
                      )
                    : _memories.isEmpty
                        ? Center(
                            child: Column(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(Icons.psychology_outlined,
                                    size: 48, color: scheme.primary),
                                const SizedBox(height: 12),
                                const Text('No memories found.'),
                              ],
                            ),
                          )
                        : ListView.builder(
                            padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
                            itemCount: _memories.length,
                            itemBuilder: (context, index) {
                              final mem = _memories[index];
                              return Card(
                                margin: const EdgeInsets.only(bottom: 10),
                                child: Padding(
                                  padding: const EdgeInsets.all(14),
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Row(
                                        children: [
                                          Chip(
                                            visualDensity: VisualDensity.compact,
                                            label: Text(
                                              mem.isGlobal
                                                  ? 'Global'
                                                  : _botName(mem.botId),
                                            ),
                                          ),
                                          const SizedBox(width: 6),
                                          Chip(
                                            visualDensity: VisualDensity.compact,
                                            label: Text(
                                              mem.isToolSource ? 'Tool' : 'User',
                                            ),
                                          ),
                                          const Spacer(),
                                          Text(
                                            dateFmt.format(mem.updatedAt),
                                            style: Theme.of(context)
                                                .textTheme
                                                .labelSmall,
                                          ),
                                          IconButton(
                                            tooltip: 'Edit',
                                            onPressed: () =>
                                                _openEditor(existing: mem),
                                            icon: const Icon(
                                              Icons.edit_outlined,
                                              size: 18,
                                            ),
                                          ),
                                          IconButton(
                                            tooltip: 'Delete',
                                            onPressed: () => _delete(mem),
                                            icon: Icon(
                                              Icons.delete_outline,
                                              size: 18,
                                              color: scheme.error,
                                            ),
                                          ),
                                        ],
                                      ),
                                      const SizedBox(height: 8),
                                      Text(mem.content),
                                      if (mem.tags.isNotEmpty) ...[
                                        const SizedBox(height: 8),
                                        Wrap(
                                          spacing: 6,
                                          runSpacing: 4,
                                          children: [
                                            for (final tag in mem.tags)
                                              Chip(
                                                visualDensity:
                                                    VisualDensity.compact,
                                                label: Text('#$tag',
                                                    style: const TextStyle(
                                                        fontSize: 11)),
                                              ),
                                          ],
                                        ),
                                      ],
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

class _MemoryEditorDialog extends ConsumerStatefulWidget {
  const _MemoryEditorDialog({this.existing, required this.bots});

  final MemoryModel? existing;
  final List<BotModel> bots;

  @override
  ConsumerState<_MemoryEditorDialog> createState() =>
      _MemoryEditorDialogState();
}

class _MemoryEditorDialogState extends ConsumerState<_MemoryEditorDialog> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _contentCtrl;
  late final TextEditingController _tagsCtrl;
  String _scope = 'global';
  String? _botId;
  bool _saving = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    _contentCtrl = TextEditingController(text: e?.content ?? '');
    _tagsCtrl = TextEditingController(text: e?.tags.join(', ') ?? '');
    _scope = e?.scope ?? 'global';
    _botId = e?.botId ?? (widget.bots.isNotEmpty ? widget.bots.first.id : null);
  }

  @override
  void dispose() {
    _contentCtrl.dispose();
    _tagsCtrl.dispose();
    super.dispose();
  }

  List<String> _parseTags(String raw) => raw
      .split(',')
      .map((s) => s.trim())
      .where((s) => s.isNotEmpty)
      .toList();

  Future<void> _save() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    if (_scope == 'bot' && _botId == null) {
      setState(() => _error = 'Please select a bot for bot-scoped memory.');
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    final repo = ref.read(memoriesRepositoryProvider);
    final tags = _parseTags(_tagsCtrl.text);
    try {
      if (widget.existing == null) {
        await repo.createMemory(
          content: _contentCtrl.text.trim(),
          scope: _scope,
          botId: _botId,
          tags: tags,
        );
      } else {
        await repo.updateMemory(
          widget.existing!.id,
          content: _contentCtrl.text.trim(),
          scope: _scope,
          botId: _botId,
          tags: tags,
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
    final tagsPreview = _parseTags(_tagsCtrl.text);

    return AlertDialog(
      title: Text(widget.existing == null ? 'Add Memory' : 'Edit Memory'),
      content: SizedBox(
        width: 480,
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
                  controller: _contentCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Memory Content',
                    alignLabelWithHint: true,
                  ),
                  minLines: 3,
                  maxLines: 6,
                  validator: (v) =>
                      (v == null || v.trim().isEmpty) ? 'Required' : null,
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: _scope,
                  decoration: const InputDecoration(labelText: 'Scope'),
                  items: const [
                    DropdownMenuItem(
                        value: 'global', child: Text('User-global')),
                    DropdownMenuItem(value: 'bot', child: Text('Bot-specific')),
                  ],
                  onChanged: (v) {
                    if (v != null) setState(() => _scope = v);
                  },
                ),
                if (_scope == 'bot') ...[
                  const SizedBox(height: 10),
                  DropdownButtonFormField<String>(
                    initialValue: widget.bots.any((b) => b.id == _botId)
                        ? _botId
                        : null,
                    decoration: const InputDecoration(labelText: 'Bot'),
                    items: [
                      for (final b in widget.bots)
                        DropdownMenuItem(value: b.id, child: Text(b.name)),
                    ],
                    onChanged: (v) => setState(() => _botId = v),
                  ),
                ],
                const SizedBox(height: 10),
                TextFormField(
                  controller: _tagsCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Tags (comma-separated)',
                    hintText: 'preference, work, timezone',
                  ),
                  onChanged: (_) => setState(() {}),
                ),
                if (tagsPreview.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Wrap(
                      spacing: 6,
                      children: [
                        for (final t in tagsPreview)
                          Chip(
                            visualDensity: VisualDensity.compact,
                            label: Text('#$t',
                                style: const TextStyle(fontSize: 11)),
                          ),
                      ],
                    ),
                  ),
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
