import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/api/api_error.dart';
import '../../core/auth/auth_models.dart';
import '../../core/auth/auth_state.dart';
import '../../core/widgets/adaptive_shell.dart';
import '../providers/data/providers_repository.dart';
import '../providers/models/provider_models.dart';
import 'data/admin_repository.dart';
import 'models/admin_models.dart';

class AdminScreen extends ConsumerStatefulWidget {
  const AdminScreen({super.key});

  @override
  ConsumerState<AdminScreen> createState() => _AdminScreenState();
}

class _AdminScreenState extends ConsumerState<AdminScreen>
    with SingleTickerProviderStateMixin {
  late final TabController _tabCtrl;

  List<UserModel> _users = const [];
  List<ProviderModel> _providers = const [];
  AdminSettingsModel? _settings;
  AdminHealthModel? _health;
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _tabCtrl = TabController(length: 3, vsync: this);
    Future.microtask(_loadAll);
  }

  @override
  void dispose() {
    _tabCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadAll() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final repo = ref.read(adminRepositoryProvider);
    try {
      final results = await Future.wait([
        repo.listUsers(),
        repo.getSettings(),
        repo.getHealth(),
      ]);
      List<ProviderModel> providers = const [];
      try {
        providers =
            await ref.read(providersRepositoryProvider).listProviders();
      } catch (_) {}
      if (!mounted) return;
      setState(() {
        _users = results[0] as List<UserModel>;
        _settings = results[1] as AdminSettingsModel;
        _health = results[2] as AdminHealthModel;
        _providers = providers;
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

  Future<void> _createUserDialog() async {
    final emailCtrl = TextEditingController();
    final userCtrl = TextEditingController();
    final passCtrl = TextEditingController();
    String role = 'user';
    bool mustChange = true;
    final formKey = GlobalKey<FormState>();

    final created = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModalState) => AlertDialog(
          title: const Text('Create User'),
          content: SizedBox(
            width: 420,
            child: Form(
              key: formKey,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  TextFormField(
                    controller: emailCtrl,
                    decoration: const InputDecoration(labelText: 'Email'),
                    validator: (v) =>
                        (v == null || !v.contains('@')) ? 'Valid email required' : null,
                  ),
                  const SizedBox(height: 10),
                  TextFormField(
                    controller: userCtrl,
                    decoration: const InputDecoration(labelText: 'Username'),
                    validator: (v) =>
                        (v == null || v.trim().length < 2) ? 'Min 2 chars' : null,
                  ),
                  const SizedBox(height: 10),
                  TextFormField(
                    controller: passCtrl,
                    obscureText: true,
                    decoration: const InputDecoration(labelText: 'Temp Password'),
                    validator: (v) =>
                        (v == null || v.length < 8) ? 'Min 8 chars' : null,
                  ),
                  const SizedBox(height: 10),
                  DropdownButtonFormField<String>(
                    initialValue: role,
                    decoration: const InputDecoration(labelText: 'Role'),
                    items: const [
                      DropdownMenuItem(value: 'user', child: Text('User')),
                      DropdownMenuItem(value: 'admin', child: Text('Admin')),
                    ],
                    onChanged: (v) {
                      if (v != null) setModalState(() => role = v);
                    },
                  ),
                  SwitchListTile(
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Require password change on login'),
                    value: mustChange,
                    onChanged: (v) => setModalState(() => mustChange = v),
                  ),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () async {
                if (!(formKey.currentState?.validate() ?? false)) return;
                try {
                  await ref.read(adminRepositoryProvider).createUser(
                        email: emailCtrl.text,
                        username: userCtrl.text,
                        password: passCtrl.text,
                        role: role,
                        mustChangePassword: mustChange,
                      );
                  if (ctx.mounted) Navigator.of(ctx).pop(true);
                } on ApiException catch (e) {
                  if (ctx.mounted) {
                    ScaffoldMessenger.of(ctx).showSnackBar(
                      SnackBar(content: Text(e.message)),
                    );
                  }
                }
              },
              child: const Text('Create'),
            ),
          ],
        ),
      ),
    );
    emailCtrl.dispose();
    userCtrl.dispose();
    passCtrl.dispose();
    if (created == true && mounted) await _loadAll();
  }

  Future<void> _resetPasswordDialog(UserModel user) async {
    final passCtrl = TextEditingController();
    final formKey = GlobalKey<FormState>();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Reset password for ${user.username}'),
        content: Form(
          key: formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'This sets must_change_password = true and revokes existing sessions.',
                style: TextStyle(fontSize: 12),
              ),
              const SizedBox(height: 10),
              TextFormField(
                controller: passCtrl,
                obscureText: true,
                decoration:
                    const InputDecoration(labelText: 'New temporary password'),
                validator: (v) =>
                    (v == null || v.length < 8) ? 'Min 8 chars' : null,
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () async {
              if (!(formKey.currentState?.validate() ?? false)) return;
              try {
                await ref
                    .read(adminRepositoryProvider)
                    .resetPassword(user.id, passCtrl.text);
                if (ctx.mounted) Navigator.of(ctx).pop(true);
              } on ApiException catch (e) {
                if (ctx.mounted) {
                  ScaffoldMessenger.of(ctx).showSnackBar(
                    SnackBar(content: Text(e.message)),
                  );
                }
              }
            },
            child: const Text('Reset'),
          ),
        ],
      ),
    );
    passCtrl.dispose();
    if (ok == true && mounted) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Password reset for ${user.username}')),
      );
      await _loadAll();
    }
  }

  Future<void> _toggleUserActive(UserModel user) async {
    try {
      await ref
          .read(adminRepositoryProvider)
          .updateUser(user.id, isActive: !user.isActive);
      if (mounted) await _loadAll();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(e.message)),
      );
    }
  }

  Future<void> _changeUserRole(UserModel user, String role) async {
    try {
      await ref.read(adminRepositoryProvider).updateUser(user.id, role: role);
      if (mounted) await _loadAll();
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(e.message)),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final me = ref.watch(authControllerProvider.select((s) => s.user));

    return ManagementScaffold(
      currentRoute: '/admin',
      title: 'Admin',
      actions: [
        IconButton(
          tooltip: 'Refresh',
          onPressed: _loadAll,
          icon: const Icon(Icons.refresh),
        ),
      ],
      bottom: TabBar(
        controller: _tabCtrl,
        tabs: const [
          Tab(text: 'Users'),
          Tab(text: 'Settings'),
          Tab(text: 'Health'),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        key: const Key('admin_create_user_button'),
        onPressed: _createUserDialog,
        icon: const Icon(Icons.person_add_outlined),
        label: const Text('Add User'),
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
                      FilledButton(
                        onPressed: _loadAll,
                        child: const Text('Retry'),
                      ),
                    ],
                  ),
                )
              : TabBarView(
                  controller: _tabCtrl,
                  children: [
                    // Users Tab
                    ListView.builder(
                      padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
                      itemCount: _users.length,
                      itemBuilder: (context, index) {
                        final u = _users[index];
                        final isMe = me?.id == u.id;
                        return Card(
                          margin: const EdgeInsets.only(bottom: 10),
                          child: ListTile(
                            leading: CircleAvatar(
                              child: Text(
                                u.username.isNotEmpty
                                    ? u.username[0].toUpperCase()
                                    : '?',
                              ),
                            ),
                            title: Wrap(
                              spacing: 6,
                              crossAxisAlignment: WrapCrossAlignment.center,
                              children: [
                                Text(u.username),
                                Chip(
                                  visualDensity: VisualDensity.compact,
                                  label: Text(u.role),
                                ),
                                if (!u.isActive)
                                  Chip(
                                    visualDensity: VisualDensity.compact,
                                    backgroundColor: scheme.errorContainer,
                                    label: const Text('Disabled'),
                                  ),
                                if (u.mustChangePassword)
                                  const Chip(
                                    visualDensity: VisualDensity.compact,
                                    label: Text('Must change pwd'),
                                  ),
                              ],
                            ),
                            subtitle: Text(u.email),
                            trailing: PopupMenuButton<String>(
                              onSelected: (action) {
                                if (action == 'reset') _resetPasswordDialog(u);
                                if (action == 'toggle') _toggleUserActive(u);
                                if (action == 'promote') {
                                  _changeUserRole(u, 'admin');
                                }
                                if (action == 'demote') {
                                  _changeUserRole(u, 'user');
                                }
                              },
                              itemBuilder: (_) => [
                                const PopupMenuItem(
                                  value: 'reset',
                                  child: Text('Reset password'),
                                ),
                                if (!isMe)
                                  PopupMenuItem(
                                    value: 'toggle',
                                    child: Text(
                                      u.isActive ? 'Deactivate' : 'Activate',
                                    ),
                                  ),
                                if (!isMe && u.role != 'admin')
                                  const PopupMenuItem(
                                    value: 'promote',
                                    child: Text('Make admin'),
                                  ),
                                if (!isMe && u.role == 'admin')
                                  const PopupMenuItem(
                                    value: 'demote',
                                    child: Text('Make standard user'),
                                  ),
                              ],
                            ),
                          ),
                        );
                      },
                    ),

                    // Settings Tab
                    if (_settings != null)
                      _AdminSettingsForm(
                        settings: _settings!,
                        providers: _providers,
                        onSaved: (updated) {
                          setState(() => _settings = updated);
                          ref.read(authControllerProvider.notifier)
                              .refreshSetupStatus();
                        },
                      )
                    else
                      const Center(child: Text('Settings unavailable.')),

                    // Health Tab
                    if (_health != null)
                      ListView(
                        padding: const EdgeInsets.all(16),
                        children: [
                          Card(
                            child: ListTile(
                              leading: Icon(
                                _health!.isHealthy
                                    ? Icons.check_circle
                                    : Icons.warning_amber,
                                color: _health!.isHealthy
                                    ? scheme.primary
                                    : scheme.error,
                              ),
                              title: Text('Overall: ${_health!.status}'),
                              subtitle: Text('Version ${_health!.version}'),
                            ),
                          ),
                          const SizedBox(height: 8),
                          Wrap(
                            spacing: 10,
                            runSpacing: 10,
                            children: [
                              _StatCard(label: 'Database', value: _health!.db),
                              _StatCard(label: 'Redis', value: _health!.redis),
                              _StatCard(
                                label: 'Users',
                                value:
                                    '${_health!.activeUsersCount} / ${_health!.usersCount}',
                              ),
                              _StatCard(
                                label: 'Providers',
                                value: '${_health!.providersCount}',
                              ),
                              _StatCard(
                                label: 'Bots',
                                value: '${_health!.botsCount}',
                              ),
                              _StatCard(
                                label: 'Conversations',
                                value: '${_health!.conversationsCount}',
                              ),
                            ],
                          ),
                        ],
                      )
                    else
                      const Center(child: Text('Health unavailable.')),
                  ],
                ),
    );
  }
}

class _StatCard extends StatelessWidget {
  const _StatCard({required this.label, required this.value});

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: 160,
      child: Card(
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(label, style: Theme.of(context).textTheme.labelSmall),
              const SizedBox(height: 4),
              Text(value, style: Theme.of(context).textTheme.titleLarge),
            ],
          ),
        ),
      ),
    );
  }
}

class _AdminSettingsForm extends ConsumerStatefulWidget {
  const _AdminSettingsForm({
    required this.settings,
    required this.providers,
    required this.onSaved,
  });

  final AdminSettingsModel settings;
  final List<ProviderModel> providers;
  final void Function(AdminSettingsModel updated) onSaved;

  @override
  ConsumerState<_AdminSettingsForm> createState() => _AdminSettingsFormState();
}

class _AdminSettingsFormState extends ConsumerState<_AdminSettingsForm> {
  late bool _allowRegistration;
  late bool _allowLocalProviders;
  String? _defaultProviderId;
  late String _searchBackend;
  late final TextEditingController _defaultModelCtrl;
  late final TextEditingController _maxUploadMbCtrl;
  late final TextEditingController _searchUrlCtrl;
  final _searchKeyCtrl = TextEditingController();
  late final TextEditingController _cpuCtrl;
  late final TextEditingController _memMbCtrl;
  late final TextEditingController _timeoutCtrl;
  late final TextEditingController _memBudgetCtrl;
  late final TextEditingController _approvalTimeoutCtrl;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    final s = widget.settings;
    _allowRegistration = s.allowRegistration;
    _allowLocalProviders = s.allowUserLocalProviders;
    _defaultProviderId = s.defaultProviderId;
    _searchBackend = s.webSearchBackend;
    _defaultModelCtrl = TextEditingController(text: s.defaultModelId ?? '');
    _maxUploadMbCtrl = TextEditingController(
      text: (s.maxUploadBytes / (1024 * 1024)).round().toString(),
    );
    _searchUrlCtrl = TextEditingController(text: s.webSearchBaseUrl);
    _cpuCtrl = TextEditingController(text: s.sandboxCpuLimit.toString());
    _memMbCtrl = TextEditingController(text: s.sandboxMemoryMb.toString());
    _timeoutCtrl =
        TextEditingController(text: s.sandboxTimeoutSeconds.toString());
    _memBudgetCtrl =
        TextEditingController(text: s.memoryInjectionBudget.toString());
    _approvalTimeoutCtrl =
        TextEditingController(text: s.approvalTimeoutSeconds.toString());
  }

  @override
  void dispose() {
    _defaultModelCtrl.dispose();
    _maxUploadMbCtrl.dispose();
    _searchUrlCtrl.dispose();
    _searchKeyCtrl.dispose();
    _cpuCtrl.dispose();
    _memMbCtrl.dispose();
    _timeoutCtrl.dispose();
    _memBudgetCtrl.dispose();
    _approvalTimeoutCtrl.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _saving = true);
    final mb = int.tryParse(_maxUploadMbCtrl.text.trim()) ?? 25;
    final patch = <String, dynamic>{
      'allow_registration': _allowRegistration,
      'allow_user_local_providers': _allowLocalProviders,
      'default_provider_id': _defaultProviderId,
      'default_model_id': _defaultModelCtrl.text.trim().isEmpty
          ? null
          : _defaultModelCtrl.text.trim(),
      'max_upload_bytes': (mb > 0 ? mb : 25) * 1024 * 1024,
      'web_search_backend': _searchBackend,
      'web_search_base_url': _searchUrlCtrl.text.trim(),
      if (_searchKeyCtrl.text.trim().isNotEmpty)
        'web_search_api_key': _searchKeyCtrl.text.trim(),
      'sandbox_cpu_limit': double.tryParse(_cpuCtrl.text.trim()) ?? 1.0,
      'sandbox_memory_mb': int.tryParse(_memMbCtrl.text.trim()) ?? 512,
      'sandbox_timeout_seconds':
          int.tryParse(_timeoutCtrl.text.trim()) ?? 60,
      'memory_injection_budget':
          int.tryParse(_memBudgetCtrl.text.trim()) ?? 4000,
      'approval_timeout_seconds':
          int.tryParse(_approvalTimeoutCtrl.text.trim()) ?? 300,
    };

    try {
      final updated =
          await ref.read(adminRepositoryProvider).updateSettings(patch);
      _searchKeyCtrl.clear();
      if (!mounted) return;
      widget.onSaved(updated);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Server settings saved.')),
      );
    } on ApiException catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Save failed: ${e.message}')),
      );
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 88),
      children: [
        SwitchListTile(
          key: const Key('admin_allow_registration_switch'),
          title: const Text('Allow self-registration'),
          value: _allowRegistration,
          onChanged: (v) => setState(() => _allowRegistration = v),
        ),
        SwitchListTile(
          title: const Text('Allow user local LLM providers'),
          value: _allowLocalProviders,
          onChanged: (v) => setState(() => _allowLocalProviders = v),
        ),
        const Divider(),
        DropdownButtonFormField<String?>(
          initialValue: widget.providers.any((p) => p.id == _defaultProviderId)
              ? _defaultProviderId
              : null,
          decoration: const InputDecoration(labelText: 'Default Provider'),
          items: [
            const DropdownMenuItem<String?>(
              value: null,
              child: Text('None'),
            ),
            for (final p in widget.providers)
              DropdownMenuItem<String?>(value: p.id, child: Text(p.name)),
          ],
          onChanged: (v) => setState(() => _defaultProviderId = v),
        ),
        const SizedBox(height: 10),
        TextFormField(
          controller: _defaultModelCtrl,
          decoration: const InputDecoration(labelText: 'Default Model ID'),
        ),
        const SizedBox(height: 10),
        TextFormField(
          controller: _maxUploadMbCtrl,
          keyboardType: TextInputType.number,
          decoration: const InputDecoration(labelText: 'Max Upload Size (MB)'),
        ),
        const Divider(height: 28),
        Text('Web Search', style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(height: 8),
        DropdownButtonFormField<String>(
          initialValue: kWebSearchBackends.contains(_searchBackend)
              ? _searchBackend
              : 'searxng',
          decoration: const InputDecoration(labelText: 'Search Backend'),
          items: [
            for (final b in kWebSearchBackends)
              DropdownMenuItem(value: b, child: Text(b)),
          ],
          onChanged: (v) {
            if (v != null) setState(() => _searchBackend = v);
          },
        ),
        const SizedBox(height: 10),
        TextFormField(
          controller: _searchUrlCtrl,
          decoration: const InputDecoration(labelText: 'Search Base URL'),
        ),
        const SizedBox(height: 10),
        TextFormField(
          controller: _searchKeyCtrl,
          obscureText: true,
          decoration: InputDecoration(
            labelText: 'Search API Key (write-only)',
            helperText: widget.settings.webSearchApiKeyConfigured
                ? 'Configured (${widget.settings.webSearchApiKeyHint ?? '••••'}). Leave blank to keep.'
                : 'Not configured.',
          ),
        ),
        const Divider(height: 28),
        Text('Sandbox & Limits', style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(height: 8),
        TextFormField(
          controller: _cpuCtrl,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          decoration: const InputDecoration(labelText: 'Sandbox CPU limit'),
        ),
        const SizedBox(height: 10),
        TextFormField(
          controller: _memMbCtrl,
          keyboardType: TextInputType.number,
          decoration: const InputDecoration(labelText: 'Sandbox Memory (MB)'),
        ),
        const SizedBox(height: 10),
        TextFormField(
          controller: _timeoutCtrl,
          keyboardType: TextInputType.number,
          decoration:
              const InputDecoration(labelText: 'Sandbox Timeout (seconds)'),
        ),
        const SizedBox(height: 10),
        TextFormField(
          controller: _memBudgetCtrl,
          keyboardType: TextInputType.number,
          decoration: const InputDecoration(
            labelText: 'Memory Injection Budget (chars)',
          ),
        ),
        const SizedBox(height: 10),
        TextFormField(
          controller: _approvalTimeoutCtrl,
          keyboardType: TextInputType.number,
          decoration:
              const InputDecoration(labelText: 'Approval Timeout (seconds)'),
        ),
        const SizedBox(height: 18),
        Align(
          alignment: Alignment.centerLeft,
          child: FilledButton.icon(
            key: const Key('admin_save_settings_button'),
            onPressed: _saving ? null : _save,
            icon: const Icon(Icons.save_outlined),
            label: Text(_saving ? 'Saving...' : 'Save Settings'),
          ),
        ),
      ],
    );
  }
}
