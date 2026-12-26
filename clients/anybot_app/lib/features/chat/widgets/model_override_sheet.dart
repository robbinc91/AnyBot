import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../models/conversation.dart';
import '../models/provider_info.dart';
import '../state/chat_controller.dart';

/// Bottom sheet allowing per-chat provider/model override (AC-12.5).
class ModelOverrideSheet extends ConsumerStatefulWidget {
  const ModelOverrideSheet({
    super.key,
    required this.conversation,
  });

  final ConversationModel conversation;

  @override
  ConsumerState<ModelOverrideSheet> createState() => _ModelOverrideSheetState();
}

class _ModelOverrideSheetState extends ConsumerState<ModelOverrideSheet> {
  String? _selectedProviderId;
  String? _selectedModelId;
  bool _saving = false;

  @override
  void initState() {
    super.initState();
    _selectedProviderId = widget.conversation.providerIdOverride;
    _selectedModelId = widget.conversation.modelIdOverride;
    if (_selectedProviderId != null) {
      Future.microtask(() {
        ref.read(chatControllerProvider.notifier).loadModelsForProvider(_selectedProviderId!);
      });
    }
  }

  Future<void> _save({bool clear = false}) async {
    setState(() => _saving = true);
    await ref.read(chatControllerProvider.notifier).updateModelOverride(
          conversationId: widget.conversation.id,
          providerId: clear ? null : _selectedProviderId,
          modelId: clear ? null : _selectedModelId,
        );
    if (mounted) Navigator.pop(context);
  }

  @override
  Widget build(BuildContext context) {
    final chat = ref.watch(chatControllerProvider);
    final providers = chat.providers.where((p) => p.isEnabled).toList();
    final List<ModelInfo> models = _selectedProviderId != null
        ? (chat.modelsByProvider[_selectedProviderId!] ?? const <ModelInfo>[])
        : const <ModelInfo>[];
    final bot = chat.activeBot;

    return SafeArea(
      child: Padding(
        padding: EdgeInsets.fromLTRB(
          16,
          16,
          16,
          16 + MediaQuery.of(context).viewInsets.bottom,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                Text(
                  'Model Override',
                  style: Theme.of(context).textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                ),
                const Spacer(),
                IconButton(
                  icon: const Icon(Icons.close),
                  onPressed: () => Navigator.pop(context),
                ),
              ],
            ),
            if (bot != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 12),
                child: Text(
                  'Bot default: ${bot.modelId ?? 'Server default'}',
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: Theme.of(context).colorScheme.onSurfaceVariant,
                      ),
                ),
              ),
            DropdownButtonFormField<String>(
              initialValue: providers.any((p) => p.id == _selectedProviderId)
                  ? _selectedProviderId
                  : null,
              decoration: const InputDecoration(labelText: 'Provider'),
              items: providers
                  .map(
                    (p) => DropdownMenuItem(
                      value: p.id,
                      child: Text('${p.name} (${p.type})'),
                    ),
                  )
                  .toList(),
              onChanged: (value) {
                setState(() {
                  _selectedProviderId = value;
                  _selectedModelId = null;
                });
                if (value != null) {
                  ref.read(chatControllerProvider.notifier).loadModelsForProvider(value);
                }
              },
            ),
            const SizedBox(height: 12),
            DropdownButtonFormField<String>(
              initialValue: models.any((m) => m.id == _selectedModelId)
                  ? _selectedModelId
                  : null,
              decoration: const InputDecoration(labelText: 'Model'),
              items: models
                  .map(
                    (m) => DropdownMenuItem(
                      value: m.id,
                      child: Text(
                        m.supportsVision ? '${m.name} (vision)' : m.name,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  )
                  .toList(),
              onChanged: (value) => setState(() => _selectedModelId = value),
            ),
            const SizedBox(height: 16),
            Row(
              children: [
                TextButton(
                  onPressed: _saving ? null : () => _save(clear: true),
                  child: const Text('Use bot default'),
                ),
                const Spacer(),
                FilledButton(
                  onPressed: (_saving ||
                          _selectedProviderId == null ||
                          _selectedModelId == null)
                      ? null
                      : () => _save(clear: false),
                  child: const Text('Apply'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
