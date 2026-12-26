import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/api/api_error.dart';
import '../../core/auth/auth_state.dart';
import '../../core/widgets/adaptive_shell.dart';
import 'data/mcp_repository.dart';
import 'models/mcp_model.dart';

class McpScreen extends ConsumerStatefulWidget {
  const McpScreen({super.key});

  @override
  ConsumerState<McpScreen> createState() => _McpScreenState();
}

class _McpScreenState extends ConsumerState<McpScreen> {
  List<McpServerModel> _servers = const [];
  final Map<String, List<McpToolModel>> _toolsByServer = {};
  final Set<String> _expandedIds = {};
  final Set<String> _refreshingIds = {};
  final Set<String> _loadingToolsIds = {};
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
      final list = await ref.read(mcpRepositoryProvider).listServers();
      if (!mounted) return;
      setState(() {
        _servers = list;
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

  Future<void> _refreshServer(McpServerModel server) async {
    setState(() => _refreshingIds.add(server.id));
    try {
      final updated =
          await ref.read(mcpRepositoryProvider).refreshServer(server.id);
      if (!mounted) return;
      setState(() {
        _servers = _servers
            .map((s) => s.id == updated.id ? updated : s)
            .toList();
      });
      await _loadTools(server.id, expand: true);
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Refresh failed: ${e.message}')),
      );
    } finally {
      if (mounted) setState(() => _refreshingIds.remove(server.id));
    }
  }

  Future<void> _loadTools(String serverId, {bool expand = false}) async {
    setState(() {
      _loadingToolsIds.add(serverId);
      if (expand) _expandedIds.add(serverId);
    });
    try {
      final tools = await ref.read(mcpRepositoryProvider).listTools(serverId);
      if (!mounted) return;
      setState(() => _toolsByServer[serverId] = tools);
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Could not load tools: ${e.message}')),
      );
    } finally {
      if (mounted) setState(() => _loadingToolsIds.remove(serverId));
    }
  }

  Future<void> _openEditor({McpServerModel? existing}) async {
    final isAdmin = ref.read(authControllerProvider).isAdmin;
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _McpEditorDialog(existing: existing, isAdmin: isAdmin),
    );
    if (saved == true && mounted) {
      await _load();
    }
  }

  Future<void> _delete(McpServerModel server) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete "${server.name}"?'),
        content: const Text(
          'Bots linked to this MCP server will no longer see its tools.',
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
      await ref.read(mcpRepositoryProvider).deleteServer(server.id);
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
    final isAdmin = ref.watch(authControllerProvider.select((s) => s.isAdmin));

    return ManagementScaffold(
      currentRoute: '/mcp',
      title: 'MCP Servers',
      actions: [
        IconButton(
          tooltip: 'Refresh',
          onPressed: _load,
          icon: const Icon(Icons.refresh),
        ),
      ],
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('create_mcp_button'),
        onPressed: () => _openEditor(),
        icon: const Icon(Icons.add),
        label: const Text('Add Server'),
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
              : _servers.isEmpty
                  ? Center(
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.extension_outlined,
                              size: 48, color: scheme.primary),
                          const SizedBox(height: 12),
                          const Text('No MCP servers configured yet.'),
                        ],
                      ),
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
                      itemCount: _servers.length,
                      itemBuilder: (context, index) {
                        final s = _servers[index];
                        final readOnly = s.isServerScope && !isAdmin;
                        final expanded = _expandedIds.contains(s.id);
                        final tools = _toolsByServer[s.id];
                        final refreshing = _refreshingIds.contains(s.id);
                        final isHealthy = s.healthStatus == 'healthy';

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
                                          Wrap(
                                            spacing: 6,
                                            runSpacing: 4,
                                            crossAxisAlignment:
                                                WrapCrossAlignment.center,
                                            children: [
                                              Text(
                                                s.name,
                                                style: Theme.of(context)
                                                    .textTheme
                                                    .titleMedium,
                                              ),
                                              Chip(
                                                visualDensity:
                                                    VisualDensity.compact,
                                                label: Text(s.transport),
                                              ),
                                              Chip(
                                                visualDensity:
                                                    VisualDensity.compact,
                                                label: Text(
                                                  readOnly
                                                      ? 'Server shared (read-only)'
                                                      : (s.isServerScope
                                                          ? 'Server shared'
                                                          : 'Personal'),
                                                ),
                                              ),
                                              Chip(
                                                visualDensity:
                                                    VisualDensity.compact,
                                                backgroundColor: isHealthy
                                                    ? scheme.primaryContainer
                                                    : (s.healthStatus ==
                                                                'unhealthy' ||
                                                            s.healthStatus ==
                                                                'error'
                                                        ? scheme.errorContainer
                                                        : null),
                                                label: Text(s.healthStatus),
                                              ),
                                            ],
                                          ),
                                          const SizedBox(height: 4),
                                          Text(
                                            s.isStdio
                                                ? '${s.command ?? ''} ${s.args.join(' ')}'
                                                    .trim()
                                                : (s.url ?? ''),
                                            style: Theme.of(context)
                                                .textTheme
                                                .bodySmall
                                                ?.copyWith(
                                                  color:
                                                      scheme.onSurfaceVariant,
                                                ),
                                          ),
                                          const SizedBox(height: 6),
                                          Wrap(
                                            spacing: 6,
                                            children: [
                                              Text(
                                                '${s.toolCount} tools',
                                                style: Theme.of(context)
                                                    .textTheme
                                                    .labelSmall,
                                              ),
                                              if (s.hasHeaders)
                                                const Text(
                                                  '• Headers encrypted',
                                                  style:
                                                      TextStyle(fontSize: 11),
                                                ),
                                              if (s.hasEnv)
                                                const Text(
                                                  '• Env encrypted',
                                                  style:
                                                      TextStyle(fontSize: 11),
                                                ),
                                            ],
                                          ),
                                          if (s.lastError != null &&
                                              s.lastError!.isNotEmpty)
                                            Padding(
                                              padding:
                                                  const EdgeInsets.only(top: 6),
                                              child: Text(
                                                s.lastError!,
                                                style: TextStyle(
                                                  color: scheme.error,
                                                  fontSize: 12,
                                                ),
                                              ),
                                            ),
                                        ],
                                      ),
                                    ),
                                    if (!readOnly) ...[
                                      IconButton(
                                        key: Key('edit_mcp_${s.id}'),
                                        tooltip: 'Edit',
                                        onPressed: () =>
                                            _openEditor(existing: s),
                                        icon: const Icon(Icons.edit_outlined),
                                      ),
                                      IconButton(
                                        key: Key('delete_mcp_${s.id}'),
                                        tooltip: 'Delete',
                                        onPressed: () => _delete(s),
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
                                      key: Key('refresh_mcp_${s.id}'),
                                      onPressed: refreshing
                                          ? null
                                          : () => _refreshServer(s),
                                      icon: const Icon(Icons.sync, size: 18),
                                      label: Text(
                                        refreshing
                                            ? 'Refreshing...'
                                            : 'Refresh / Test',
                                      ),
                                    ),
                                    OutlinedButton.icon(
                                      key: Key('tools_mcp_${s.id}'),
                                      onPressed: () {
                                        if (expanded) {
                                          setState(
                                              () => _expandedIds.remove(s.id));
                                        } else {
                                          _loadTools(s.id, expand: true);
                                        }
                                      },
                                      icon: Icon(
                                        expanded
                                            ? Icons.expand_less
                                            : Icons.expand_more,
                                        size: 18,
                                      ),
                                      label: Text(
                                        expanded ? 'Hide tools' : 'View tools',
                                      ),
                                    ),
                                  ],
                                ),
                                if (expanded) ...[
                                  const Divider(height: 20),
                                  if (_loadingToolsIds.contains(s.id))
                                    const Padding(
                                      padding: EdgeInsets.all(8),
                                      child: Center(
                                          child: CircularProgressIndicator()),
                                    )
                                  else if (tools == null || tools.isEmpty)
                                    const Text('No tools discovered yet.')
                                  else
                                    for (final tool in tools)
                                      Container(
                                        margin:
                                            const EdgeInsets.only(bottom: 8),
                                        padding: const EdgeInsets.all(10),
                                        decoration: BoxDecoration(
                                          color: scheme.surfaceContainerHighest,
                                          borderRadius:
                                              BorderRadius.circular(8),
                                        ),
                                        child: Column(
                                          crossAxisAlignment:
                                              CrossAxisAlignment.start,
                                          children: [
                                            Text(
                                              tool.name,
                                              style: Theme.of(context)
                                                  .textTheme
                                                  .titleSmall,
                                            ),
                                            Text(
                                              tool.namespacedName,
                                              style: TextStyle(
                                                fontFamily: 'monospace',
                                                fontSize: 11,
                                                color: scheme.onSurfaceVariant,
                                              ),
                                            ),
                                            if (tool.description != null &&
                                                tool.description!.isNotEmpty)
                                              Padding(
                                                padding: const EdgeInsets.only(
                                                    top: 4),
                                                child: Text(
                                                  tool.description!,
                                                  style: const TextStyle(
                                                      fontSize: 12),
                                                ),
                                              ),
                                            if (tool.inputSchema != null &&
                                                tool.inputSchema!.isNotEmpty)
                                              Padding(
                                                padding: const EdgeInsets.only(
                                                    top: 6),
                                                child: SelectableText(
                                                  const JsonEncoder.withIndent(
                                                          '  ')
                                                      .convert(
                                                          tool.inputSchema),
                                                  style: const TextStyle(
                                                    fontFamily: 'monospace',
                                                    fontSize: 11,
                                                  ),
                                                ),
                                              ),
                                          ],
                                        ),
                                      ),
                                ],
                              ],
                            ),
                          ),
                        );
                      },
                    ),
    );
  }
}

class _McpEditorDialog extends ConsumerStatefulWidget {
  const _McpEditorDialog({this.existing, required this.isAdmin});

  final McpServerModel? existing;
  final bool isAdmin;

  @override
  ConsumerState<_McpEditorDialog> createState() => _McpEditorDialogState();
}

class _McpEditorDialogState extends ConsumerState<_McpEditorDialog> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _nameCtrl;
  late final TextEditingController _urlCtrl;
  late final TextEditingController _commandCtrl;
  late final TextEditingController _argsCtrl;
  final _secretsCtrl = TextEditingController();

  String _transport = 'streamable-http';
  String _scope = 'personal';
  bool _saving = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    _nameCtrl = TextEditingController(text: e?.name ?? '');
    _urlCtrl = TextEditingController(text: e?.url ?? '');
    _commandCtrl = TextEditingController(text: e?.command ?? '');
    _argsCtrl = TextEditingController(text: e?.args.join(' ') ?? '');
    _transport = e?.transport ?? 'streamable-http';
    _scope = e?.scope ?? 'personal';
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _urlCtrl.dispose();
    _commandCtrl.dispose();
    _argsCtrl.dispose();
    _secretsCtrl.dispose();
    super.dispose();
  }

  Map<String, String> _parseKv(String raw) {
    final out = <String, String>{};
    for (final line in raw.split('\n')) {
      final trimmed = line.trim();
      if (trimmed.isEmpty) continue;
      final sep = trimmed.contains('=') ? '=' : ':';
      final idx = trimmed.indexOf(sep);
      if (idx > 0) {
        final k = trimmed.substring(0, idx).trim();
        final v = trimmed.substring(idx + 1).trim();
        if (k.isNotEmpty) out[k] = v;
      }
    }
    return out;
  }

  Future<void> _save() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    final repo = ref.read(mcpRepositoryProvider);
    final isStdio = _transport == 'stdio';
    final kv = _parseKv(_secretsCtrl.text);
    final args = _argsCtrl.text
        .trim()
        .split(RegExp(r'\s+'))
        .where((s) => s.isNotEmpty)
        .toList();

    try {
      if (widget.existing == null) {
        await repo.createServer(
          name: _nameCtrl.text.trim(),
          transport: _transport,
          scope: _scope,
          url: isStdio ? null : _urlCtrl.text,
          command: isStdio ? _commandCtrl.text : null,
          args: isStdio ? args : const [],
          headers: (!isStdio && kv.isNotEmpty) ? kv : null,
          env: (isStdio && kv.isNotEmpty) ? kv : null,
        );
      } else {
        await repo.updateServer(
          widget.existing!.id,
          name: _nameCtrl.text.trim(),
          transport: _transport,
          scope: _scope,
          url: isStdio ? null : _urlCtrl.text,
          command: isStdio ? _commandCtrl.text : null,
          args: isStdio ? args : null,
          headers: (!isStdio && kv.isNotEmpty) ? kv : null,
          env: (isStdio && kv.isNotEmpty) ? kv : null,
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
    final isStdio = _transport == 'stdio';
    final isEdit = widget.existing != null;

    return AlertDialog(
      title: Text(isEdit ? 'Edit MCP Server' : 'Add MCP Server'),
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
                  key: const Key('mcp_transport_dropdown'),
                  initialValue: _transport,
                  decoration: const InputDecoration(labelText: 'Transport'),
                  items: [
                    const DropdownMenuItem(
                      value: 'streamable-http',
                      child: Text('streamable-http'),
                    ),
                    const DropdownMenuItem(
                      value: 'sse',
                      child: Text('sse'),
                    ),
                    if (widget.isAdmin)
                      const DropdownMenuItem(
                        value: 'stdio',
                        child: Text('stdio (Admin only)'),
                      ),
                  ],
                  onChanged: (v) {
                    if (v != null) setState(() => _transport = v);
                  },
                ),
                if (widget.isAdmin) ...[
                  const SizedBox(height: 10),
                  DropdownButtonFormField<String>(
                    initialValue: _scope,
                    decoration: const InputDecoration(labelText: 'Scope'),
                    items: const [
                      DropdownMenuItem(
                        value: 'personal',
                        child: Text('Personal'),
                      ),
                      DropdownMenuItem(
                        value: 'server',
                        child: Text('Server shared (all users)'),
                      ),
                    ],
                    onChanged: (v) {
                      if (v != null) setState(() => _scope = v);
                    },
                  ),
                ],
                const SizedBox(height: 10),
                if (!isStdio)
                  TextFormField(
                    controller: _urlCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Endpoint URL',
                      hintText: 'https://mcp.example.com/mcp',
                    ),
                    validator: (v) =>
                        (v == null || v.trim().isEmpty) ? 'Required' : null,
                  )
                else ...[
                  TextFormField(
                    controller: _commandCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Command',
                      hintText: 'npx',
                    ),
                    validator: (v) =>
                        (v == null || v.trim().isEmpty) ? 'Required' : null,
                  ),
                  const SizedBox(height: 10),
                  TextFormField(
                    controller: _argsCtrl,
                    decoration: const InputDecoration(
                      labelText: 'Arguments (space-separated)',
                      hintText: '-y @modelcontextprotocol/server-filesystem /data',
                    ),
                  ),
                ],
                const SizedBox(height: 10),
                TextFormField(
                  controller: _secretsCtrl,
                  decoration: InputDecoration(
                    labelText: isStdio
                        ? 'Env Vars (write-only, KEY=VALUE per line)'
                        : 'Headers (write-only, Header: Value per line)',
                    helperText: isEdit
                        ? 'Leave blank to keep existing encrypted values.'
                        : 'Encrypted at rest and never echoed back.',
                    alignLabelWithHint: true,
                  ),
                  minLines: 2,
                  maxLines: 5,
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
