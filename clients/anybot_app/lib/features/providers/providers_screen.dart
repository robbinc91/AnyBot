import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/api/api_error.dart';
import '../../core/auth/auth_state.dart';
import '../../core/widgets/adaptive_shell.dart';
import '../chat/models/provider_info.dart';
import '../chat/state/chat_controller.dart';
import 'data/providers_repository.dart';
import 'models/provider_models.dart';

class ProvidersScreen extends ConsumerStatefulWidget {
  const ProvidersScreen({super.key});

  @override
  ConsumerState<ProvidersScreen> createState() => _ProvidersScreenState();
}

class _ProvidersScreenState extends ConsumerState<ProvidersScreen> {
  List<ProviderModel> _providers = const [];
  final Map<String, TestConnectionResult> _testResults = {};
  final Map<String, List<ModelInfo>> _modelsById = {};
  final Set<String> _testingIds = {};
  final Set<String> _loadingModelIds = {};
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
      final list =
          await ref.read(providersRepositoryProvider).listProviders();
      if (!mounted) return;
      setState(() {
        _providers = list;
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

  Future<void> _testProvider(ProviderModel provider) async {
    setState(() => _testingIds.add(provider.id));
    try {
      final result = await ref
          .read(providersRepositoryProvider)
          .testSavedProvider(provider.id);
      if (!mounted) return;
      setState(() {
        _testResults[provider.id] = result;
        if (result.models.isNotEmpty) {
          _modelsById[provider.id] = result.models;
        }
      });
    } on ApiException catch (e) {
      if (!mounted) return;
      setState(() {
        _testResults[provider.id] = TestConnectionResult(
          ok: false,
          error: e.message,
        );
      });
    } finally {
      if (mounted) setState(() => _testingIds.remove(provider.id));
    }
  }

  Future<void> _loadModels(ProviderModel provider) async {
    setState(() => _loadingModelIds.add(provider.id));
    try {
      final list = await ref
          .read(providersRepositoryProvider)
          .listModels(provider.id);
      if (!mounted) return;
      setState(() => _modelsById[provider.id] = list);
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not load models: ${e.message}')),
      );
    } finally {
      if (mounted) setState(() => _loadingModelIds.remove(provider.id));
    }
  }

  Future<void> _openEditor({ProviderModel? existing}) async {
    final isAdmin = ref.read(authControllerProvider).isAdmin;
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _ProviderEditorDialog(
        existing: existing,
        isAdmin: isAdmin,
      ),
    );
    if (saved == true && mounted) {
      await _load();
      ref.read(chatControllerProvider.notifier).refreshCatalog();
    }
  }

  Future<void> _delete(ProviderModel provider) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete "${provider.name}"?'),
        content: const Text(
          'Bots using this provider will fall back to the server default.',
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
      await ref.read(providersRepositoryProvider).deleteProvider(provider.id);
      if (!mounted) return;
      await _load();
      ref.read(chatControllerProvider.notifier).refreshCatalog();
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
    final isAdmin = ref.watch(authControllerProvider.select((s) => s.isAdmin));

    return ManagementScaffold(
      currentRoute: '/providers',
      title: 'LLM Providers',
      actions: [
        IconButton(
          tooltip: 'Refresh',
          onPressed: _load,
          icon: const Icon(Icons.refresh),
        ),
      ],
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('create_provider_button'),
        onPressed: () => _openEditor(),
        icon: const Icon(Icons.add),
        label: const Text('Add Provider'),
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
              : _providers.isEmpty
                  ? Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.hub_outlined,
                              size: 48, color: scheme.primary),
                          const SizedBox(height: 12),
                          const Text('No LLM providers configured yet.'),
                        ],
                      ),
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
                      itemCount: _providers.length,
                      itemBuilder: (context, index) {
                        final p = _providers[index];
                        final testRes = _testResults[p.id];
                        final models = _modelsById[p.id];
                        final testing = _testingIds.contains(p.id);
                        final canEdit = !p.isServerScope || isAdmin;

                        return Card(
                          margin: const EdgeInsets.only(bottom: 10),
                          child: Padding(
                            padding: const EdgeInsets.all(14),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(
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
                                                  p.name,
                                                  style: Theme.of(context)
                                                      .textTheme
                                                      .titleMedium,
                                                ),
                                              ),
                                              const SizedBox(width: 8),
                                              Chip(
                                                visualDensity:
                                                    VisualDensity.compact,
                                                label: Text(p.type),
                                              ),
                                              const SizedBox(width: 4),
                                              Chip(
                                                visualDensity:
                                                    VisualDensity.compact,
                                                label: Text(
                                                  p.isServerScope
                                                      ? 'Server'
                                                      : 'Personal',
                                                ),
                                              ),
                                              if (!p.isEnabled) ...[
                                                const SizedBox(width: 4),
                                                Chip(
                                                  visualDensity:
                                                      VisualDensity.compact,
                                                  label: const Text('Disabled'),
                                                ),
                                              ],
                                            ],
                                          ),
                                          if (p.baseUrl != null &&
                                              p.baseUrl!.isNotEmpty)
                                            Padding(
                                              padding:
                                                  const EdgeInsets.only(top: 4),
                                              child: Text(
                                                p.baseUrl!,
                                                style: Theme.of(context)
                                                    .textTheme
                                                    .bodySmall
                                                    ?.copyWith(
                                                      color: scheme
                                                          .onSurfaceVariant,
                                                    ),
                                              ),
                                            ),
                                          Padding(
                                            padding:
                                                const EdgeInsets.only(top: 4),
                                            child: Text(
                                              p.hasApiKey
                                                  ? 'API key: ${p.apiKeyHint ?? '•••• configured'}'
                                                  : 'API key: Not set',
                                              style: Theme.of(context)
                                                  .textTheme
                                                  .labelSmall,
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                    if (canEdit) ...[
                                      IconButton(
                                        tooltip: 'Edit',
                                        onPressed: () =>
                                            _openEditor(existing: p),
                                        icon: const Icon(Icons.edit_outlined),
                                      ),
                                      IconButton(
                                        tooltip: 'Delete',
                                        onPressed: () => _delete(p),
                                        icon: Icon(Icons.delete_outline,
                                            color: scheme.error),
                                      ),
                                    ],
                                  ],
                                ),
                                const SizedBox(height: 10),
                                Wrap(
                                  spacing: 8,
                                  runSpacing: 6,
                                  children: [
                                    FilledButton.tonalIcon(
                                      key: Key('test_provider_${p.id}'),
                                      onPressed: testing
                                          ? null
                                          : () => _testProvider(p),
                                      icon: testing
                                          ? const SizedBox(
                                              width: 14,
                                              height: 14,
                                              child: CircularProgressIndicator(
                                                strokeWidth: 2,
                                              ),
                                            )
                                          : const Icon(Icons.bolt_outlined,
                                              size: 18),
                                      label: Text(
                                        testing
                                            ? 'Testing...'
                                            : 'Test Connection',
                                      ),
                                    ),
                                    OutlinedButton.icon(
                                      onPressed: _loadingModelIds.contains(p.id)
                                          ? null
                                          : () => _loadModels(p),
                                      icon: const Icon(Icons.list, size: 18),
                                      label: const Text('Models'),
                                    ),
                                  ],
                                ),
                                if (testRes != null)
                                  Container(
                                    key: Key('test_result_${p.id}'),
                                    margin: const EdgeInsets.only(top: 10),
                                    padding: const EdgeInsets.all(10),
                                    decoration: BoxDecoration(
                                      color: testRes.ok
                                          ? scheme.primaryContainer
                                          : scheme.errorContainer,
                                      borderRadius: BorderRadius.circular(8),
                                    ),
                                    child: Row(
                                      children: [
                                        Icon(
                                          testRes.ok
                                              ? Icons.check_circle_outline
                                              : Icons.error_outline,
                                          size: 18,
                                          color: testRes.ok
                                              ? scheme.onPrimaryContainer
                                              : scheme.onErrorContainer,
                                        ),
                                        const SizedBox(width: 8),
                                        Expanded(
                                          child: Text(
                                            testRes.ok
                                                ? 'Connected${testRes.latencyMs != null ? ' (${testRes.latencyMs} ms)' : ''} • ${testRes.models.length} models'
                                                : 'Failed: ${testRes.error ?? testRes.errorCode ?? 'Connection error'}',
                                            style: TextStyle(
                                              fontSize: 12,
                                              color: testRes.ok
                                                  ? scheme.onPrimaryContainer
                                                  : scheme.onErrorContainer,
                                            ),
                                          ),
                                        ),
                                      ],
                                    ),
                                  ),
                                if (models != null && models.isNotEmpty)
                                  Padding(
                                    padding: const EdgeInsets.only(top: 8),
                                    child: Wrap(
                                      spacing: 6,
                                      runSpacing: 4,
                                      children: [
                                        for (final m in models.take(12))
                                          Chip(
                                            visualDensity:
                                                VisualDensity.compact,
                                            label: Text(
                                              m.supportsVision
                                                  ? '${m.id} (vision)'
                                                  : m.id,
                                              style:
                                                  const TextStyle(fontSize: 11),
                                            ),
                                          ),
                                      ],
                                    ),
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

class _ProviderEditorDialog extends ConsumerStatefulWidget {
  const _ProviderEditorDialog({
    this.existing,
    required this.isAdmin,
  });

  final ProviderModel? existing;
  final bool isAdmin;

  @override
  ConsumerState<_ProviderEditorDialog> createState() =>
      _ProviderEditorDialogState();
}

class _ProviderEditorDialogState extends ConsumerState<_ProviderEditorDialog> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _nameCtrl;
  late final TextEditingController _baseUrlCtrl;
  final _apiKeyCtrl = TextEditingController();

  String _type = 'openai';
  String _scope = 'personal';
  bool _isEnabled = true;
  bool _saving = false;
  bool _testing = false;
  TestConnectionResult? _testResult;
  String? _error;

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    _nameCtrl = TextEditingController(text: e?.name ?? '');
    _baseUrlCtrl = TextEditingController(text: e?.baseUrl ?? '');
    _type = e?.type ?? 'openai';
    _scope = e?.scope ?? 'personal';
    _isEnabled = e?.isEnabled ?? true;
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _baseUrlCtrl.dispose();
    _apiKeyCtrl.dispose();
    super.dispose();
  }

  Future<void> _test() async {
    setState(() {
      _testing = true;
      _testResult = null;
    });
    try {
      final repo = ref.read(providersRepositoryProvider);
      final res = (widget.existing != null && _apiKeyCtrl.text.trim().isEmpty)
          ? await repo.testSavedProvider(widget.existing!.id)
          : await repo.testUnsavedProvider(
              type: _type,
              baseUrl: _baseUrlCtrl.text,
              apiKey: _apiKeyCtrl.text,
            );
      if (mounted) setState(() => _testResult = res);
    } on ApiException catch (e) {
      if (mounted) {
        setState(
          () => _testResult = TestConnectionResult(ok: false, error: e.message),
        );
      }
    } finally {
      if (mounted) setState(() => _testing = false);
    }
  }

  Future<void> _save() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    final repo = ref.read(providersRepositoryProvider);
    try {
      if (widget.existing == null) {
        await repo.createProvider(
          name: _nameCtrl.text.trim(),
          type: _type,
          baseUrl: _baseUrlCtrl.text,
          apiKey: _apiKeyCtrl.text,
          scope: _scope,
          isEnabled: _isEnabled,
        );
      } else {
        await repo.updateProvider(
          widget.existing!.id,
          name: _nameCtrl.text.trim(),
          baseUrl: _baseUrlCtrl.text,
          apiKey: _apiKeyCtrl.text,
          isEnabled: _isEnabled,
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
    final isEdit = widget.existing != null;
    final urlHint = switch (_type) {
      'ollama' => 'http://localhost:11434',
      'openai-compatible' => 'https://example.com/v1',
      _ => 'Optional custom base URL',
    };

    return AlertDialog(
      title: Text(isEdit ? 'Edit Provider' : 'Add Provider'),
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
                  Container(
                    margin: const EdgeInsets.only(bottom: 10),
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: scheme.errorContainer,
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(_error!,
                        style: TextStyle(color: scheme.onErrorContainer)),
                  ),
                TextFormField(
                  controller: _nameCtrl,
                  decoration: const InputDecoration(labelText: 'Display Name'),
                  validator: (v) =>
                      (v == null || v.trim().isEmpty) ? 'Required' : null,
                ),
                const SizedBox(height: 10),
                DropdownButtonFormField<String>(
                  initialValue: _type,
                  decoration: const InputDecoration(labelText: 'Provider Type'),
                  items: [
                    for (final t in kProviderTypes)
                      DropdownMenuItem(value: t, child: Text(t)),
                  ],
                  onChanged: isEdit
                      ? null
                      : (v) {
                          if (v != null) setState(() => _type = v);
                        },
                ),
                const SizedBox(height: 10),
                TextFormField(
                  controller: _baseUrlCtrl,
                  decoration: InputDecoration(
                    labelText: 'Base URL',
                    hintText: urlHint,
                  ),
                ),
                const SizedBox(height: 10),
                TextFormField(
                  controller: _apiKeyCtrl,
                  obscureText: true,
                  decoration: InputDecoration(
                    labelText: 'API Key (write-only)',
                    helperText: isEdit && widget.existing!.hasApiKey
                        ? 'Leave blank to keep existing key (${widget.existing!.apiKeyHint ?? '••••'})'
                        : 'Encrypted at rest and never echoed back.',
                  ),
                ),
                if (widget.isAdmin && !isEdit) ...[
                  const SizedBox(height: 10),
                  DropdownButtonFormField<String>(
                    initialValue: _scope,
                    decoration: const InputDecoration(labelText: 'Scope'),
                    items: const [
                      DropdownMenuItem(
                        value: 'personal',
                        child: Text('Personal (only me)'),
                      ),
                      DropdownMenuItem(
                        value: 'server',
                        child: Text('Server-wide (all users)'),
                      ),
                    ],
                    onChanged: (v) {
                      if (v != null) setState(() => _scope = v);
                    },
                  ),
                ],
                SwitchListTile(
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Enabled'),
                  value: _isEnabled,
                  onChanged: (v) => setState(() => _isEnabled = v),
                ),
                Align(
                  alignment: Alignment.centerLeft,
                  child: OutlinedButton.icon(
                    onPressed: _testing ? null : _test,
                    icon: const Icon(Icons.bolt_outlined, size: 18),
                    label: Text(_testing ? 'Testing...' : 'Test Connection'),
                  ),
                ),
                if (_testResult != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 8),
                    child: Text(
                      _testResult!.ok
                          ? 'Connection OK (${_testResult!.models.length} models)'
                          : 'Failed: ${_testResult!.error ?? 'Connection error'}',
                      style: TextStyle(
                        fontSize: 12,
                        color: _testResult!.ok ? scheme.primary : scheme.error,
                      ),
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
