import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../../rooms/utils/room_helpers.dart';
import '../models/message.dart';

/// Expandable live tool-call card with status badge, arguments, output,
/// inline Approve/Deny buttons, and truncated output download (AC-12.8).
class ToolCallCard extends StatefulWidget {
  const ToolCallCard({
    super.key,
    required this.toolCall,
    this.isResolving = false,
    this.onApprove,
    this.onDeny,
    this.onDownloadOutput,
    this.callerBotName,
    this.callerBotAccent,
  });

  final ToolCallItem toolCall;
  final bool isResolving;
  final VoidCallback? onApprove;
  final VoidCallback? onDeny;
  final void Function(String fileId)? onDownloadOutput;
  final String? callerBotName;
  final BotAccent? callerBotAccent;

  @override
  State<ToolCallCard> createState() => _ToolCallCardState();
}

class _ToolCallCardState extends State<ToolCallCard> {
  late bool _expanded;

  @override
  void initState() {
    super.initState();
    _expanded = widget.toolCall.isAwaitingApproval;
  }

  @override
  void didUpdateWidget(covariant ToolCallCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!oldWidget.toolCall.isAwaitingApproval &&
        widget.toolCall.isAwaitingApproval) {
      _expanded = true;
    }
  }

  String _prettyJson(Object? value) {
    if (value == null) return '';
    if (value is String) return value;
    try {
      return const JsonEncoder.withIndent('  ').convert(value);
    } catch (_) {
      return value.toString();
    }
  }

  @override
  Widget build(BuildContext context) {
    final tc = widget.toolCall;
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;

    final (statusColor, statusLabel, statusIcon) = switch (tc.status) {
      'awaiting_approval' => (
          scheme.tertiary,
          'Approval required',
          Icons.shield_outlined,
        ),
      'running' => (scheme.primary, 'Running', Icons.sync),
      'done' => (Colors.green.shade700, 'Done', Icons.check_circle_outline),
      'denied' => (scheme.error, 'Denied', Icons.block),
      'expired' => (scheme.outline, 'Expired', Icons.timer_off_outlined),
      'error' => (scheme.error, 'Failed', Icons.error_outline),
      _ => (scheme.outline, tc.status, Icons.build_outlined),
    };

    final argsText = _prettyJson(tc.arguments);
    final outputText = _prettyJson(tc.output);

    return Card(
      margin: const EdgeInsets.symmetric(vertical: 4),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
        side: BorderSide(
          color: tc.isAwaitingApproval ? scheme.tertiary : scheme.outlineVariant,
          width: tc.isAwaitingApproval ? 1.5 : 1,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          InkWell(
            borderRadius: BorderRadius.circular(10),
            onTap: () => setState(() => _expanded = !_expanded),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              child: Row(
                children: [
                  Icon(statusIcon, size: 16, color: statusColor),
                  const SizedBox(width: 8),
                  if ((widget.callerBotName ?? tc.botName) != null &&
                      (widget.callerBotName ?? tc.botName)!.isNotEmpty) ...[
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 6,
                        vertical: 2,
                      ),
                      decoration: BoxDecoration(
                        color: (widget.callerBotAccent?.primary ??
                                scheme.primary)
                            .withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(999),
                      ),
                      child: Text(
                        (widget.callerBotName ?? tc.botName)!,
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: widget.callerBotAccent?.primary ??
                              scheme.primary,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ),
                    const SizedBox(width: 6),
                  ],
                  Expanded(
                    child: Text(
                      tc.name,
                      style: theme.textTheme.labelLarge?.copyWith(
                        fontFamily: 'monospace',
                        fontWeight: FontWeight.w600,
                      ),
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
                  const SizedBox(width: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.14),
                      borderRadius: BorderRadius.circular(999),
                    ),
                    child: Text(
                      tc.durationMs != null && tc.isDone
                          ? '$statusLabel • ${tc.durationMs}ms'
                          : statusLabel,
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: statusColor,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                  Icon(
                    _expanded ? Icons.expand_less : Icons.expand_more,
                    size: 18,
                    color: scheme.onSurfaceVariant,
                  ),
                ],
              ),
            ),
          ),
          if (tc.isAwaitingApproval && tc.approvalId != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(12, 0, 12, 10),
              child: Row(
                children: [
                  FilledButton.icon(
                    key: Key('approve_tool_${tc.approvalId}'),
                    onPressed: widget.isResolving ? null : widget.onApprove,
                    icon: const Icon(Icons.check, size: 16),
                    label: const Text('Approve'),
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(0, 36),
                    ),
                  ),
                  const SizedBox(width: 8),
                  OutlinedButton.icon(
                    key: Key('deny_tool_${tc.approvalId}'),
                    onPressed: widget.isResolving ? null : widget.onDeny,
                    icon: const Icon(Icons.close, size: 16),
                    label: const Text('Deny'),
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, 36),
                      foregroundColor: scheme.error,
                    ),
                  ),
                  if (widget.isResolving) ...[
                    const SizedBox(width: 10),
                    const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                  ],
                ],
              ),
            ),
          if (_expanded) ...[
            const Divider(height: 1),
            Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (argsText.isNotEmpty) ...[
                    Text(
                      'Arguments',
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: scheme.onSurfaceVariant,
                      ),
                    ),
                    const SizedBox(height: 4),
                    _MonoBox(text: argsText),
                  ],
                  if (outputText.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Text(
                          tc.truncated ? 'Output (truncated)' : 'Output',
                          style: theme.textTheme.labelSmall?.copyWith(
                            color: scheme.onSurfaceVariant,
                          ),
                        ),
                        const Spacer(),
                        if (tc.outputFileId != null &&
                            widget.onDownloadOutput != null)
                          TextButton.icon(
                            key: Key('download_output_${tc.outputFileId}'),
                            onPressed: () =>
                                widget.onDownloadOutput!(tc.outputFileId!),
                            icon: const Icon(Icons.download, size: 15),
                            label: const Text('Download full output'),
                            style: TextButton.styleFrom(
                              padding: const EdgeInsets.symmetric(horizontal: 6),
                              minimumSize: const Size(0, 28),
                              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                            ),
                          ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    _MonoBox(text: outputText),
                  ] else if (tc.outputFileId != null &&
                      widget.onDownloadOutput != null) ...[
                    const SizedBox(height: 8),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: OutlinedButton.icon(
                        key: Key('download_output_${tc.outputFileId}'),
                        onPressed: () =>
                            widget.onDownloadOutput!(tc.outputFileId!),
                        icon: const Icon(Icons.download, size: 16),
                        label: const Text('Download full output'),
                      ),
                    ),
                  ],
                  if (tc.error != null && tc.error!.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    Text(
                      'Error: ${tc.error}',
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: scheme.error,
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

class _MonoBox extends StatelessWidget {
  const _MonoBox({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(8),
      constraints: const BoxConstraints(maxHeight: 200),
      decoration: BoxDecoration(
        color: scheme.surfaceContainerHighest.withValues(alpha: 0.6),
        borderRadius: BorderRadius.circular(8),
      ),
      child: SingleChildScrollView(
        child: SelectableText(
          text,
          style: const TextStyle(fontFamily: 'monospace', fontSize: 12),
        ),
      ),
    );
  }
}
