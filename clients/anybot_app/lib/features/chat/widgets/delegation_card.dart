import 'package:material_ui/material_ui.dart';

import '../../rooms/models/room_models.dart';
import '../../rooms/utils/room_helpers.dart';
import '../models/bot.dart';
import '../models/message.dart';

/// Expandable card rendering `delegate_to_bot` / `message_bot` tool calls
/// in both 1:1 chats and multi-bot group rooms (AC-13.4, AC-13.12).
class DelegationCard extends StatefulWidget {
  const DelegationCard({
    super.key,
    required this.toolCall,
    this.delegation,
    this.botMap,
    this.callerBotName,
    this.callerBotAccent,
    this.defaultExpanded = false,
    this.onOpenConversation,
  });

  final ToolCallItem toolCall;
  final DelegationRecordModel? delegation;
  final Map<String, BotModel>? botMap;
  final String? callerBotName;
  final BotAccent? callerBotAccent;
  final bool defaultExpanded;
  final void Function(String conversationId)? onOpenConversation;

  @override
  State<DelegationCard> createState() => _DelegationCardState();
}

class _DelegationCardState extends State<DelegationCard> {
  bool? _userExpanded;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final info = extractDelegationInfo(
      widget.toolCall,
      record: widget.delegation,
      botMap: widget.botMap,
    );

    final expanded = _userExpanded ??
        (widget.defaultExpanded ||
            info.status == 'failed' ||
            info.status == 'timed_out');

    final (Color statusColor, String statusLabel, IconData statusIcon) =
        switch (info.status) {
      'queued' => (Colors.amber.shade800, 'Queued', Icons.schedule),
      'running' => (scheme.primary, 'Running', Icons.sync),
      'completed' => (
          Colors.green.shade700,
          'Completed',
          Icons.check_circle_outline,
        ),
      'timed_out' => (scheme.error, 'Timed out', Icons.timer_off_outlined),
      'cancelled' => (scheme.outline, 'Cancelled', Icons.block),
      'failed' => (scheme.error, 'Failed', Icons.error_outline),
      _ => (scheme.error, 'Failed', Icons.error_outline),
    };

    final duration = formatDurationLabel(
      widget.delegation?.durationMs ?? widget.toolCall.durationMs,
      startedAt: widget.delegation?.createdAt ??
          (widget.toolCall.startedAt != null
              ? DateTime.tryParse(widget.toolCall.startedAt!)
              : null),
      completedAt: widget.delegation?.completedAt ??
          (widget.toolCall.finishedAt != null
              ? DateTime.tryParse(widget.toolCall.finishedAt!)
              : null),
    );

    final callerName = widget.callerBotName ??
        widget.toolCall.botName ??
        widget.delegation?.callerBotName;

    final indigo = const Color(0xFF4F46E5);
    final isDark = theme.brightness == Brightness.dark;
    final cardBg = isDark
        ? const Color(0xFF1E1B4B).withValues(alpha: 0.35)
        : const Color(0xFFEEF2FF).withValues(alpha: 0.65);
    final borderColor = isDark
        ? const Color(0xFF4338CA).withValues(alpha: 0.65)
        : const Color(0xFFC7D2FE);

    return Card(
      key: Key('delegation_card_${widget.toolCall.id}'),
      margin: const EdgeInsets.symmetric(vertical: 4),
      color: cardBg,
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(color: borderColor),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          InkWell(
            key: Key('delegation_card_toggle_${widget.toolCall.id}'),
            borderRadius: BorderRadius.circular(12),
            onTap: () => setState(() => _userExpanded = !expanded),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
              child: Wrap(
                spacing: 6,
                runSpacing: 4,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Icon(
                    expanded ? Icons.expand_more : Icons.chevron_right,
                    size: 18,
                    color: scheme.onSurfaceVariant,
                  ),
                  Icon(
                    Icons.swap_horiz,
                    size: 16,
                    color: isDark ? const Color(0xFFA5B4FC) : indigo,
                  ),
                  if (callerName != null && callerName.isNotEmpty)
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 6,
                        vertical: 2,
                      ),
                      decoration: BoxDecoration(
                        color: (widget.callerBotAccent?.primary ??
                                scheme.outline)
                            .withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(999),
                      ),
                      child: Text(
                        callerName,
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: widget.callerBotAccent?.primary ??
                              scheme.onSurfaceVariant,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                  Text(
                    'Delegated to ${info.targetBotName}',
                    style: theme.textTheme.labelMedium?.copyWith(
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 6,
                      vertical: 2,
                    ),
                    decoration: BoxDecoration(
                      color: indigo.withValues(alpha: isDark ? 0.3 : 0.12),
                      borderRadius: BorderRadius.circular(6),
                    ),
                    child: Text(
                      info.mode.toUpperCase(),
                      style: theme.textTheme.labelSmall?.copyWith(
                        fontSize: 10,
                        fontWeight: FontWeight.w700,
                        color: isDark ? const Color(0xFFC7D2FE) : indigo,
                      ),
                    ),
                  ),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 7,
                      vertical: 2,
                    ),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.14),
                      borderRadius: BorderRadius.circular(999),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(statusIcon, size: 12, color: statusColor),
                        const SizedBox(width: 4),
                        Text(
                          statusLabel,
                          style: theme.textTheme.labelSmall?.copyWith(
                            color: statusColor,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (duration != null)
                    Text(
                      duration,
                      style: theme.textTheme.labelSmall?.copyWith(
                        fontFamily: 'monospace',
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                ],
              ),
            ),
          ),
          if (expanded) ...[
            Divider(height: 1, color: borderColor),
            Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (info.task.isNotEmpty) ...[
                    _SectionLabel(label: 'TASK', color: scheme.onSurfaceVariant),
                    const SizedBox(height: 4),
                    _ContentBox(text: info.task),
                  ],
                  if (info.context != null && info.context!.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    _SectionLabel(
                      label: 'CONTEXT',
                      color: scheme.onSurfaceVariant,
                    ),
                    const SizedBox(height: 4),
                    _ContentBox(text: info.context!),
                  ],
                  if (info.task.isEmpty && info.rawArgsFallback != null) ...[
                    _SectionLabel(
                      label: 'ARGUMENTS',
                      color: scheme.onSurfaceVariant,
                    ),
                    const SizedBox(height: 4),
                    _ContentBox(text: info.rawArgsFallback!, monospace: true),
                  ],
                  if (info.errorText != null && info.errorText!.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    _SectionLabel(label: 'ERROR', color: scheme.error),
                    const SizedBox(height: 4),
                    _ContentBox(
                      text: info.errorText!,
                      monospace: true,
                      isError: true,
                    ),
                  ],
                  if (info.outputText != null &&
                      info.outputText!.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    _SectionLabel(
                      label: 'RESPONSE',
                      color: scheme.onSurfaceVariant,
                    ),
                    const SizedBox(height: 4),
                    _ContentBox(text: info.outputText!),
                  ],
                  if (info.outputText == null &&
                      info.errorText == null &&
                      info.status == 'queued') ...[
                    const SizedBox(height: 6),
                    Text(
                      info.mode == 'async'
                          ? 'Handoff queued for asynchronous execution.'
                          : 'Waiting in queue to start...',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: Colors.amber.shade800,
                      ),
                    ),
                  ],
                  if (info.outputText == null &&
                      info.errorText == null &&
                      info.status == 'cancelled') ...[
                    const SizedBox(height: 6),
                    Text(
                      'Delegation was cancelled before completion.',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                  ],
                  if (info.outputText == null &&
                      info.errorText == null &&
                      info.rawOutputFallback != null) ...[
                    const SizedBox(height: 8),
                    _SectionLabel(
                      label: 'OUTPUT',
                      color: scheme.onSurfaceVariant,
                    ),
                    const SizedBox(height: 4),
                    _ContentBox(text: info.rawOutputFallback!, monospace: true),
                  ],
                  if (info.outputText == null &&
                      info.errorText == null &&
                      info.status == 'running') ...[
                    const SizedBox(height: 6),
                    Text(
                      'Waiting for ${info.targetBotName} to respond...',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: scheme.onSurfaceVariant,
                        fontStyle: FontStyle.italic,
                      ),
                    ),
                  ],
                  if (info.targetConversationId != null &&
                      widget.onOpenConversation != null) ...[
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: TextButton.icon(
                        key: Key(
                          'open_delegation_conv_${info.targetConversationId}',
                        ),
                        onPressed: () => widget
                            .onOpenConversation!(info.targetConversationId!),
                        icon: const Icon(Icons.open_in_new, size: 15),
                        label: const Text('Open target conversation'),
                        style: TextButton.styleFrom(
                          padding: const EdgeInsets.symmetric(horizontal: 6),
                          minimumSize: const Size(0, 28),
                          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _SectionLabel extends StatelessWidget {
  const _SectionLabel({required this.label, required this.color});

  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Text(
      label,
      style: Theme.of(context).textTheme.labelSmall?.copyWith(
            color: color,
            fontSize: 10,
            fontWeight: FontWeight.w700,
            letterSpacing: 0.6,
          ),
    );
  }
}

class _ContentBox extends StatelessWidget {
  const _ContentBox({
    required this.text,
    this.monospace = false,
    this.isError = false,
  });

  final String text;
  final bool monospace;
  final bool isError;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(8),
      constraints: const BoxConstraints(maxHeight: 200),
      decoration: BoxDecoration(
        color: isError
            ? scheme.errorContainer.withValues(alpha: 0.5)
            : scheme.surface.withValues(alpha: 0.9),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: isError
              ? scheme.error.withValues(alpha: 0.4)
              : scheme.outlineVariant,
        ),
      ),
      child: SingleChildScrollView(
        child: SelectableText(
          text,
          style: (monospace
                  ? theme.textTheme.bodySmall?.copyWith(fontFamily: 'monospace')
                  : theme.textTheme.bodySmall)
              ?.copyWith(
            color: isError ? scheme.onErrorContainer : scheme.onSurface,
          ),
        ),
      ),
    );
  }
}
