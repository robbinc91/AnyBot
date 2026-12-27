import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/api/api_error.dart';
import '../../core/widgets/adaptive_shell.dart';
import '../chat/models/bot.dart';
import '../chat/models/provider_info.dart';
import '../chat/state/chat_controller.dart';
import '../mcp/data/mcp_repository.dart';
import '../mcp/models/mcp_model.dart';
import '../providers/data/providers_repository.dart';
import '../providers/models/provider_models.dart';
import 'data/bots_repository.dart';

const _kPolicyLabels = <String, String>{
  'safe_reads_auto': 'Safe reads auto',
  'approve_every': 'Approve every',
  'auto_all': 'Auto all',
};

const _kAvatarIcons = <String>['bot', 'code', 'research', 'spark', 'shield', 'terminal'];

IconData _botIconData(String? icon) {
  return switch (icon) {
    'code' => Icons.code,
    'research' => Icons.biotech_outlined,
    'spark' => Icons.auto_awesome,
    'shield' => Icons.security_outlined,
    'terminal' => Icons.terminal,
    _ => Icons.smart_toy_outlined,
  };
}

class BotsScreen extends ConsumerStatefulWidget {
  const BotsScreen({super.key});

  @override
  ConsumerState<BotsScreen> createState() => _BotsScreenState();
}

class _BotsScreenState extends ConsumerState<BotsScreen> {
  List<BotModel> _bots = const [];
  List<ProviderModel> _providers = const [];
  List<McpServerModel> _mcpServers = const [];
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
      final bots = await ref.read(botsRepositoryProvider).listBots();
      final providers =
          await ref.read(providersRepositoryProvider).listProviders();
      List<McpServerModel> mcpServers = const [];
      try {
        mcpServers = await ref.read(mcpRepositoryProvider).listServers();
      } catch (_) {
        // MCP list is optional if unavailable.
      }
      if (!mounted) return;
      setState(() {
        _bots = bots;
        _providers = providers;
        _mcpServers = mcpServers;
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

  String _providerLabel(BotModel bot) {
    if (bot.providerId == null && bot.modelId == null) {
      return 'Server default model';
    }
    final p = _providers.where((x) => x.id == bot.providerId).firstOrNull;
    final pName = p?.name ?? 'Provider';
    final model = bot.modelId ?? 'default';
    return '$pName • $model';
  }

  Future<void> _openEditor({BotModel? existing}) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _BotEditorDialog(
        existing: existing,
        providers: _providers,
        mcpServers: _mcpServers,
        allBots: _bots,
      ),
    );
    if (saved == true && mounted) {
      await _load();
      ref.read(chatControllerProvider.notifier).refreshCatalog();
    }
  }

  Future<void> _duplicate(BotModel bot) async {
    try {
      await ref.read(botsRepositoryProvider).duplicateBot(bot.id);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Duplicated "${bot.name}"')),
      );
      await _load();
      ref.read(chatControllerProvider.notifier).refreshCatalog();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Duplicate failed: ${e.message}')),
      );
    }
  }

  Future<void> _delete(BotModel bot) async {
    String mode = 'archive';
    final confirmed = await showDialog<String>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) => AlertDialog(
          title: Text('Delete "${bot.name}"?'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Choose what to do with this bot\'s conversations:'),
              const SizedBox(height: 12),
              RadioGroup<String>(
                groupValue: mode,
                onChanged: (v) {
                  if (v != null) setModalState(() => mode = v);
                },
                child: Column(
                  children: const [
                    RadioListTile<String>(
                      key: Key('delete_bot_archive_radio'),
                      value: 'archive',
                      title: Text('Archive conversations'),
                      subtitle: Text('Keep chat history archived (recommended)'),
                    ),
                    RadioListTile<String>(
                      key: Key('delete_bot_purge_radio'),
                      value: 'delete',
                      title: Text('Delete conversations'),
                      subtitle: Text('Permanently remove all chats for this bot'),
                    ),
                  ],
                ),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: const Text('Cancel'),
            ),
            FilledButton(
              key: const Key('confirm_delete_bot_button'),
              style: FilledButton.styleFrom(
                backgroundColor: Theme.of(ctx).colorScheme.error,
                foregroundColor: Theme.of(ctx).colorScheme.onError,
              ),
              onPressed: () => Navigator.of(ctx).pop(mode),
              child: const Text('Delete'),
            ),
          ],
        ),
      ),
    );
    if (confirmed == null) return;
    try {
      await ref
          .read(botsRepositoryProvider)
          .deleteBot(bot.id, conversations: confirmed);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            confirmed == 'delete'
                ? 'Deleted "${bot.name}" and its conversations'
                : 'Deleted "${bot.name}" (conversations archived)',
          ),
        ),
      );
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

    return ManagementScaffold(
      currentRoute: '/bots',
      title: 'Bots',
      actions: [
        IconButton(
          tooltip: 'Refresh',
          onPressed: _load,
          icon: const Icon(Icons.refresh),
        ),
      ],
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('create_bot_button'),
        onPressed: () => _openEditor(),
        icon: const Icon(Icons.add),
        label: const Text('New Bot'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : _error != null
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Text(_error!, style: TextStyle(color: scheme.error)),
                        const SizedBox(height: 12),
                        FilledButton(onPressed: _load, child: const Text('Retry')),
                      ],
                    ),
                  ),
                )
              : _bots.isEmpty
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(Icons.smart_toy_outlined,
                                size: 48, color: scheme.primary),
                            const SizedBox(height: 12),
                            const Text('No bots configured yet.'),
                            const SizedBox(height: 12),
                            FilledButton.icon(
                              onPressed: () => _openEditor(),
                              icon: const Icon(Icons.add),
                              label: const Text('Create your first bot'),
                            ),
                          ],
                        ),
                      ),
                    )
                  : ListView.builder(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
                      itemCount: _bots.length,
                      itemBuilder: (context, index) {
                        final bot = _bots[index];
                        final isAutoAll = bot.executionPolicy == 'auto_all';
                        final mcpCount = bot.enabledTools.mcpServerIds.length;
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
                                    CircleAvatar(
                                      backgroundColor: scheme.primaryContainer,
                                      foregroundColor: scheme.onPrimaryContainer,
                                      child: Icon(_botIconData(bot.avatarIcon)),
                                    ),
                                    const SizedBox(width: 12),
                                    Expanded(
                                      child: Column(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                          Row(
                                            children: [
                                              Flexible(
                                                child: Text(
                                                  bot.name,
                                                  style: Theme.of(context)
                                                      .textTheme
                                                      .titleMedium,
                                                ),
                                              ),
                                              if (bot.isDefault) ...[
                                                const SizedBox(width: 8),
                                                Tooltip(
                                                  message:
                                                      'Default bot — manages other bots, groups, and workflows',
                                                  child: Chip(
                                                    key: Key(
                                                      'default_bot_badge_${bot.id}',
                                                    ),
                                                    avatar: Icon(
                                                      Icons.verified_user_outlined,
                                                      size: 16,
                                                      color: scheme.primary,
                                                    ),
                                                    label: const Text('Default'),
                                                    backgroundColor:
                                                        scheme.primaryContainer,
                                                    visualDensity:
                                                        VisualDensity.compact,
                                                    padding: EdgeInsets.zero,
                                                  ),
                                                ),
                                              ],
                                            ],
                                          ),
                                          if (bot.description != null &&
                                              bot.description!.isNotEmpty)
                                            Padding(
                                              padding:
                                                  const EdgeInsets.only(top: 2),
                                              child: Text(
                                                bot.description!,
                                                maxLines: 2,
                                                overflow: TextOverflow.ellipsis,
                                                style: Theme.of(context)
                                                    .textTheme
                                                    .bodySmall
                                                    ?.copyWith(
                                                      color: scheme
                                                          .onSurfaceVariant,
                                                    ),
                                              ),
                                            ),
                                          const SizedBox(height: 4),
                                          Text(
                                            _providerLabel(bot),
                                            style: Theme.of(context)
                                                .textTheme
                                                .labelSmall
                                                ?.copyWith(
                                                  color: scheme.onSurfaceVariant,
                                                ),
                                          ),
                                        ],
                                      ),
                                    ),
                                    IconButton(
                                      tooltip: 'Edit',
                                      onPressed: () => _openEditor(existing: bot),
                                      icon: const Icon(Icons.edit_outlined),
                                    ),
                                    IconButton(
                                      tooltip: 'Duplicate',
                                      onPressed: () => _duplicate(bot),
                                      icon: const Icon(Icons.copy_outlined),
                                    ),
                                    if (!bot.isDefault)
                                      IconButton(
                                        key: Key('delete_bot_${bot.id}'),
                                        tooltip: 'Delete',
                                        onPressed: () => _delete(bot),
                                        icon: Icon(Icons.delete_outline,
                                            color: scheme.error),
                                      ),
                                  ],
                                ),
                                const SizedBox(height: 10),
                                Wrap(
                                  spacing: 6,
                                  runSpacing: 6,
                                  children: [
                                    Chip(
                                      visualDensity: VisualDensity.compact,
                                      avatar: Icon(
                                        isAutoAll
                                            ? Icons.warning_amber
                                            : Icons.shield_outlined,
                                        size: 16,
                                        color: isAutoAll ? scheme.error : null,
                                      ),
                                      backgroundColor: isAutoAll
                                          ? scheme.errorContainer
                                          : null,
                                      label: Text(
                                        _kPolicyLabels[bot.executionPolicy] ??
                                            bot.executionPolicy,
                                      ),
                                    ),
                                    if (bot.enabledTools.memory)
                                      const Chip(
                                        visualDensity: VisualDensity.compact,
                                        label: Text('Memory'),
                                      ),
                                    if (bot.enabledTools.shell)
                                      const Chip(
                                        visualDensity: VisualDensity.compact,
                                        label: Text('Shell'),
                                      ),
                                    if (bot.enabledTools.webSearch)
                                      const Chip(
                                        visualDensity: VisualDensity.compact,
                                        label: Text('Web search'),
                                      ),
                                    if (bot.enabledTools.delegation)
                                      Chip(
                                        key: Key('bot_collab_badge_${bot.id}'),
                                        visualDensity: VisualDensity.compact,
                                        avatar: const Icon(
                                          Icons.swap_horiz,
                                          size: 15,
                                        ),
                                        label: const Text('Collaboration'),
                                      ),
                                    if (mcpCount > 0)
                                      Chip(
                                        visualDensity: VisualDensity.compact,
                                        label: Text(
                                          '$mcpCount MCP',
                                        ),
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

class _BotEditorDialog extends ConsumerStatefulWidget {
  const _BotEditorDialog({
    this.existing,
    required this.providers,
    required this.mcpServers,
    this.allBots = const [],
  });

  final BotModel? existing;
  final List<ProviderModel> providers;
  final List<McpServerModel> mcpServers;
  final List<BotModel> allBots;

  @override
  ConsumerState<_BotEditorDialog> createState() => _BotEditorDialogState();
}

class _BotEditorDialogState extends ConsumerState<_BotEditorDialog> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _nameCtrl;
  late final TextEditingController _descCtrl;
  late final TextEditingController _promptCtrl;
  late final TextEditingController _modelCtrl;

  String _avatarIcon = 'bot';
  String? _providerId;
  double _temperature = 0.7;
  bool _toolMemory = false;
  bool _toolShell = false;
  bool _toolWebSearch = false;
  bool _toolDelegation = false;
  late Set<String> _delegationAllowedBotIds;
  String _executionPolicy = 'safe_reads_auto';
  late Set<String> _mcpIds;
  List<ModelInfo> _models = const [];
  bool _loadingModels = false;
  bool _saving = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final e = widget.existing;
    _nameCtrl = TextEditingController(text: e?.name ?? '');
    _descCtrl = TextEditingController(text: e?.description ?? '');
    _promptCtrl = TextEditingController(text: e?.systemPrompt ?? '');
    _modelCtrl = TextEditingController(text: e?.modelId ?? '');
    _avatarIcon = e?.avatarIcon ?? 'bot';
    _providerId = e?.providerId;
    _temperature = e?.temperature ?? 0.7;
    _toolMemory = e?.enabledTools.memory ?? false;
    _toolShell = e?.enabledTools.shell ?? false;
    _toolWebSearch = e?.enabledTools.webSearch ?? false;
    _toolDelegation = e?.enabledTools.delegation ?? false;
    _delegationAllowedBotIds = {
      ...(e?.enabledTools.delegationAllowedBotIds ?? const []),
    }..remove(e?.id);
    _executionPolicy = e?.executionPolicy ?? 'safe_reads_auto';
    _mcpIds = {...(e?.enabledTools.mcpServerIds ?? const [])};
    if (_providerId != null) {
      Future.microtask(() => _fetchModels(_providerId!));
    }
  }

  @override
  void dispose() {
    _nameCtrl.dispose();
    _descCtrl.dispose();
    _promptCtrl.dispose();
    _modelCtrl.dispose();
    super.dispose();
  }

  Future<void> _fetchModels(String providerId) async {
    setState(() => _loadingModels = true);
    try {
      final list =
          await ref.read(providersRepositoryProvider).listModels(providerId);
      if (mounted) setState(() => _models = list);
    } catch (_) {
      if (mounted) setState(() => _models = const []);
    } finally {
      if (mounted) setState(() => _loadingModels = false);
    }
  }

  Future<void> _save() async {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    final selfId = widget.existing?.id;
    final allowedIds = _delegationAllowedBotIds
        .where((id) => id != selfId)
        .toList();
    final tools = EnabledToolsModel(
      memory: _toolMemory,
      shell: _toolShell,
      webSearch: _toolWebSearch,
      mcpServerIds: _mcpIds.toList(),
      delegation: _toolDelegation,
      delegationAllowedBotIds: _toolDelegation ? allowedIds : const [],
    );
    final repo = ref.read(botsRepositoryProvider);
    final modelText = _modelCtrl.text.trim();
    final descText = _descCtrl.text.trim();
    try {
      if (widget.existing == null) {
        await repo.createBot(
          name: _nameCtrl.text.trim(),
          description: _descCtrl.text.trim(),
          avatarIcon: _avatarIcon,
          systemPrompt: _promptCtrl.text,
          providerId: _providerId,
          modelId: modelText.isEmpty ? null : modelText,
          temperature: _temperature,
          enabledTools: tools,
          executionPolicy: _executionPolicy,
        );
      } else {
        await repo.updateBot(
          widget.existing!.id,
          name: _nameCtrl.text.trim(),
          description: descText.isEmpty ? null : descText,
          clearDescription: descText.isEmpty,
          avatarIcon: _avatarIcon,
          systemPrompt: _promptCtrl.text,
          providerId: _providerId,
          clearProviderId: _providerId == null,
          modelId: modelText.isEmpty ? null : modelText,
          clearModelId: modelText.isEmpty,
          temperature: _temperature,
          enabledTools: tools,
          executionPolicy: _executionPolicy,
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

    return AlertDialog(
      title: Text(isEdit ? 'Edit Bot' : 'Create Bot'),
      content: SizedBox(
        width: 520,
        child: Form(
          key: _formKey,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (_error != null)
                  Container(
                    margin: const EdgeInsets.only(bottom: 12),
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: scheme.errorContainer,
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      _error!,
                      style: TextStyle(color: scheme.onErrorContainer),
                    ),
                  ),
                TextFormField(
                  key: const Key('bot_name_field'),
                  controller: _nameCtrl,
                  decoration: const InputDecoration(labelText: 'Name'),
                  validator: (v) =>
                      (v == null || v.trim().isEmpty) ? 'Name is required' : null,
                ),
                const SizedBox(height: 10),
                TextFormField(
                  controller: _descCtrl,
                  decoration: const InputDecoration(labelText: 'Description'),
                  maxLines: 2,
                ),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 6,
                  children: [
                    for (final iconName in _kAvatarIcons)
                      ChoiceChip(
                        selected: _avatarIcon == iconName,
                        avatar: Icon(_botIconData(iconName), size: 16),
                        label: Text(iconName),
                        onSelected: (_) =>
                            setState(() => _avatarIcon = iconName),
                      ),
                  ],
                ),
                const SizedBox(height: 12),
                TextFormField(
                  key: const Key('bot_system_prompt_field'),
                  controller: _promptCtrl,
                  decoration: const InputDecoration(
                    labelText: 'System Prompt',
                    alignLabelWithHint: true,
                  ),
                  minLines: 3,
                  maxLines: 6,
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String?>(
                  initialValue: widget.providers.any((p) => p.id == _providerId)
                      ? _providerId
                      : null,
                  decoration: const InputDecoration(labelText: 'Default Provider'),
                  items: [
                    const DropdownMenuItem<String?>(
                      value: null,
                      child: Text('Server default'),
                    ),
                    for (final p in widget.providers)
                      DropdownMenuItem<String?>(
                        value: p.id,
                        child: Text('${p.name} (${p.type})'),
                      ),
                  ],
                  onChanged: (v) {
                    setState(() {
                      _providerId = v;
                      _models = const [];
                    });
                    if (v != null) _fetchModels(v);
                  },
                ),
                const SizedBox(height: 10),
                TextFormField(
                  controller: _modelCtrl,
                  decoration: InputDecoration(
                    labelText: 'Default Model ID',
                    helperText: _loadingModels
                        ? 'Loading models...'
                        : (_models.isNotEmpty
                            ? 'Available: ${_models.take(4).map((m) => m.id).join(', ')}'
                            : 'Leave blank for provider/server default'),
                  ),
                ),
                if (_models.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 6),
                    child: Wrap(
                      spacing: 6,
                      runSpacing: 4,
                      children: [
                        for (final m in _models.take(8))
                          ActionChip(
                            label: Text(
                              m.supportsVision ? '${m.id} (vision)' : m.id,
                              style: const TextStyle(fontSize: 11),
                            ),
                            visualDensity: VisualDensity.compact,
                            onPressed: () =>
                                setState(() => _modelCtrl.text = m.id),
                          ),
                      ],
                    ),
                  ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    const Text('Temperature'),
                    const Spacer(),
                    Text(_temperature.toStringAsFixed(2)),
                  ],
                ),
                Slider(
                  value: _temperature,
                  min: 0.0,
                  max: 2.0,
                  divisions: 40,
                  onChanged: (v) => setState(() => _temperature = v),
                ),
                const Divider(),
                Text('Enabled Tools',
                    style: Theme.of(context).textTheme.titleSmall),
                SwitchListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Persistent Memory'),
                  subtitle: const Text(
                    'Budget is configured globally in Admin Settings.',
                  ),
                  value: _toolMemory,
                  onChanged: (v) => setState(() => _toolMemory = v),
                ),
                SwitchListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Shell Sandbox'),
                  value: _toolShell,
                  onChanged: (v) => setState(() => _toolShell = v),
                ),
                SwitchListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Web Search'),
                  value: _toolWebSearch,
                  onChanged: (v) => setState(() => _toolWebSearch = v),
                ),
                SwitchListTile(
                  key: const Key('bot_delegation_switch'),
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Bot-to-Bot Collaboration'),
                  subtitle: const Text(
                    'Allow this bot to delegate tasks to your other bots.',
                  ),
                  value: _toolDelegation,
                  onChanged: (v) => setState(() => _toolDelegation = v),
                ),
                if (_toolDelegation) ...[
                  Padding(
                    padding: const EdgeInsets.only(left: 12, bottom: 6),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          'Allowed target bots (optional)',
                          style: Theme.of(context).textTheme.labelMedium,
                        ),
                        const SizedBox(height: 2),
                        Text(
                          _delegationAllowedBotIds.isEmpty
                              ? 'Empty allowlist: can delegate to all your other bots.'
                              : 'Restricted to ${_delegationAllowedBotIds.length} selected bot(s).',
                          style: Theme.of(context).textTheme.bodySmall?.copyWith(
                                color: scheme.onSurfaceVariant,
                              ),
                        ),
                        const SizedBox(height: 4),
                        Builder(
                          builder: (context) {
                            final candidates = widget.allBots
                                .where((b) => b.id != widget.existing?.id)
                                .toList();
                            if (candidates.isEmpty) {
                              return Padding(
                                padding: const EdgeInsets.symmetric(vertical: 4),
                                child: Text(
                                  'Create another bot to configure an allowlist.',
                                  style: Theme.of(context)
                                      .textTheme
                                      .bodySmall
                                      ?.copyWith(color: scheme.onSurfaceVariant),
                                ),
                              );
                            }
                            return Column(
                              children: [
                                for (final bot in candidates)
                                  CheckboxListTile(
                                    key: Key('delegation_allow_${bot.id}'),
                                    dense: true,
                                    contentPadding: EdgeInsets.zero,
                                    value: _delegationAllowedBotIds
                                        .contains(bot.id),
                                    title: Text(bot.name),
                                    subtitle: bot.description != null &&
                                            bot.description!.isNotEmpty
                                        ? Text(
                                            bot.description!,
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                          )
                                        : null,
                                    onChanged: (checked) {
                                      setState(() {
                                        if (checked == true) {
                                          _delegationAllowedBotIds.add(bot.id);
                                        } else {
                                          _delegationAllowedBotIds
                                              .remove(bot.id);
                                        }
                                      });
                                    },
                                  ),
                              ],
                            );
                          },
                        ),
                      ],
                    ),
                  ),
                ],
                const SizedBox(height: 8),
                DropdownButtonFormField<String>(
                  key: const Key('bot_execution_policy_dropdown'),
                  initialValue: _executionPolicy,
                  decoration: const InputDecoration(
                    labelText: 'Tool Approval Policy',
                  ),
                  items: const [
                    DropdownMenuItem(
                      value: 'safe_reads_auto',
                      child: Text('Safe reads auto (recommended)'),
                    ),
                    DropdownMenuItem(
                      value: 'approve_every',
                      child: Text('Approve every tool call'),
                    ),
                    DropdownMenuItem(
                      value: 'auto_all',
                      child: Text('Auto-approve all commands'),
                    ),
                  ],
                  onChanged: (v) {
                    if (v != null) setState(() => _executionPolicy = v);
                  },
                ),
                if (_executionPolicy == 'auto_all')
                  Container(
                    key: const Key('auto_all_warning_banner'),
                    margin: const EdgeInsets.only(top: 10),
                    padding: const EdgeInsets.all(10),
                    decoration: BoxDecoration(
                      color: scheme.errorContainer,
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(color: scheme.error),
                    ),
                    child: Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Icon(Icons.warning_amber_rounded,
                            color: scheme.error, size: 20),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            'Warning: Auto-approve all bypasses manual approvals. '
                            'This bot can execute shell commands and tools without asking first.',
                            style: TextStyle(
                              color: scheme.onErrorContainer,
                              fontSize: 12,
                              fontWeight: FontWeight.w500,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                const SizedBox(height: 12),
                Text('MCP Servers',
                    style: Theme.of(context).textTheme.titleSmall),
                if (widget.mcpServers.isEmpty)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    child: Text(
                      'No MCP servers configured yet.',
                      style: Theme.of(context).textTheme.bodySmall?.copyWith(
                            color: scheme.onSurfaceVariant,
                          ),
                    ),
                  )
                else
                  for (final server in widget.mcpServers)
                    CheckboxListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      value: _mcpIds.contains(server.id),
                      title: Text(server.name),
                      subtitle: Text(
                        '${server.transport} • ${server.scope} • ${server.toolCount} tools',
                      ),
                      onChanged: (checked) {
                        setState(() {
                          if (checked == true) {
                            _mcpIds.add(server.id);
                          } else {
                            _mcpIds.remove(server.id);
                          }
                        });
                      },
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
          key: const Key('save_bot_button'),
          onPressed: _saving ? null : _save,
          child: Text(_saving ? 'Saving...' : 'Save'),
        ),
      ],
    );
  }
}
