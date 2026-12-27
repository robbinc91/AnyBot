import 'dart:convert';

import 'package:material_ui/material_ui.dart';

import '../../rooms/utils/room_helpers.dart';
import '../models/message.dart';

/// Displays a default-bot management tool call with category icon, summary,
/// status badge, expandable payload/output, and Approve/Deny actions (§17.5).
class ManagementActionCard extends StatefulWidget {
  const ManagementActionCard({
    super.key,
    required this.toolCall,
    this.isResolving = false,
    this.onApprove,
    this.onDeny,
    this.callerBotName,
    this.callerBotAccent,
  });

  final ToolCallItem toolCall;
  final bool isResolving;
  final VoidCallback? onApprove;
  final VoidCallback? onDeny;
  final String? callerBotName;
  final BotAccent? callerBotAccent;

  @override
  State<ManagementActionCard> createState() => _ManagementActionCardState();
}

class _ManagementActionCardState extends State<ManagementActionCard> {
  bool? _userExpanded;

  bool get _isPending =>
      widget.toolCall.status == 'awaiting_approval' ||
      widget.toolCall.status == 'pending';

  bool get _expanded => _userExpanded ?? _isPending;

  String _prettyJson(Object? value) {
    if (value == null) return '';
    if (value is String) {
      try {
        final decoded = jsonDecode(value);
        return const JsonEncoder.withIndent('  ').convert(decoded);
      } catch (_) {
        return value;
      }
    }
    try {
      return const JsonEncoder.withIndent('  ').convert(value);
    } catch (_) {
      return value.toString();
    }
  }

  IconData _categoryIcon(String toolName, String? category) {
    if (toolName == 'set_group_leader') return Icons.workspace_premium_outlined;
    switch (category) {
      case 'bot':
        return Icons.smart_toy_outlined;
      case 'group':
        return Icons.groups_outlined;
      case 'workflow':
        return Icons.account_tree_outlined;
      default:
        return Icons.admin_panel_settings_outlined;
    }
  }

  @override
  Widget build(BuildContext context) {
    final tc = widget.toolCall;
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final meta = getManagementToolMeta(tc.name);
    final label = meta?.label ?? tc.name;
    final summary = summarizeManagementAction(tc.name, tc.arguments, tc.output);
    final canDecide = _isPending &&
        tc.approvalId != null &&
        (widget.onApprove != null || widget.onDeny != null);

    final Color statusColor;
    final String statusLabel;
    final IconData statusIcon;
    switch (tc.status) {
      case 'awaiting_approval':
        statusColor = scheme.tertiary;
        statusLabel = 'Approval required';
        statusIcon = Icons.shield_outlined;
      case 'pending':
        statusColor = scheme.tertiary;
        statusLabel = 'Pending';
        statusIcon = Icons.schedule;
      case 'approved':
        statusColor = Colors.green;
        statusLabel = 'Approved';
        statusIcon = Icons.check_circle_outline;
      case 'running':
        statusColor = scheme.primary;
        statusLabel = 'Running';
        statusIcon = Icons.sync;
      case 'done':
        statusColor = Colors.green;
        statusLabel = 'Done';
        statusIcon = Icons.check_circle_outline;
      case 'denied':
        statusColor = scheme.onSurfaceVariant;
        statusLabel = 'Denied';
        statusIcon = Icons.block;
      case 'expired':
        statusColor = scheme.error;
        statusLabel = 'Expired';
        statusIcon = Icons.timer_off_outlined;
      case 'error':
        statusColor = scheme.error;
        statusLabel = 'Error';
        statusIcon = Icons.error_outline;
      default:
        statusColor = scheme.primary;
        statusLabel = tc.status;
        statusIcon = Icons.info_outline;
    }

    final argsText = _prettyJson(tc.arguments);
    final outputText = _prettyJson(tc.output);

    return Card(
      key: Key('management_action_card_${tc.id}'),
      margin: const EdgeInsets.only(bottom: 8),
      elevation: 0,
      color: _isPending
          ? scheme.tertiaryContainer.withValues(alpha: 0.45)
          : scheme.primaryContainer.withValues(alpha: 0.25),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: BorderSide(
          color: _isPending
              ? scheme.tertiary.withValues(alpha: 0.7)
              : scheme.primary.withValues(alpha: 0.35),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            InkWell(
              onTap: () => setState(() => _userExpanded = !_expanded),
              borderRadius: BorderRadius.circular(8),
              child: Row(
                children: [
                  Icon(
                    _categoryIcon(tc.name, meta?.category),
                    size: 18,
                    color: _isPending ? scheme.tertiary : scheme.primary,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Flexible(
                              child: Text(
                                label,
                                style: theme.textTheme.labelLarge?.copyWith(
                                  fontWeight: FontWeight.w700,
                                ),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            if (widget.callerBotName != null &&
                                widget.callerBotName!.isNotEmpty) ...[
                              const SizedBox(width: 6),
                              Text(
                                widget.callerBotName!,
                                style: theme.textTheme.labelSmall?.copyWith(
                                  color: widget.callerBotAccent?.primary ??
                                      scheme.onSurfaceVariant,
                                ),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ],
                          ],
                        ),
                        if (summary != null && summary.isNotEmpty)
                          Text(
                            summary,
                            style: theme.textTheme.bodySmall?.copyWith(
                              color: scheme.onSurfaceVariant,
                            ),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                      ],
                    ),
                  ),
                  const SizedBox(width: 6),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 3,
                    ),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.14),
                      borderRadius: BorderRadius.circular(999),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        if (tc.isRunning)
                          SizedBox(
                            width: 11,
                            height: 11,
                            child: CircularProgressIndicator(
                              strokeWidth: 1.8,
                              color: statusColor,
                            ),
                          )
                        else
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
                  const SizedBox(width: 4),
                  Icon(
                    _expanded ? Icons.expand_less : Icons.expand_more,
                    size: 18,
                    color: scheme.onSurfaceVariant,
                  ),
                ],
              ),
            ),
            if (canDecide) ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: scheme.surface.withValues(alpha: 0.85),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(
                    color: scheme.tertiary.withValues(alpha: 0.5),
                  ),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      meta?.isDestructive == true
                          ? 'Approve this destructive management action?'
                          : 'Approve this management action?',
                      style: theme.textTheme.labelMedium?.copyWith(
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      children: [
                        FilledButton.icon(
                          key: Key('mgmt_approve_${tc.approvalId}'),
                          onPressed:
                              widget.isResolving ? null : widget.onApprove,
                          icon: const Icon(Icons.check, size: 16),
                          label: const Text('Approve'),
                        ),
                        OutlinedButton.icon(
                          key: Key('mgmt_deny_${tc.approvalId}'),
                          onPressed: widget.isResolving ? null : widget.onDeny,
                          icon: Icon(Icons.close, size: 16, color: scheme.error),
                          label: Text(
                            'Deny',
                            style: TextStyle(color: scheme.error),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ],
            if (_expanded) ...[
              const SizedBox(height: 8),
              Text(
                tc.name,
                style: theme.textTheme.labelSmall?.copyWith(
                  fontFamily: 'monospace',
                  color: scheme.onSurfaceVariant,
                ),
              ),
              if (argsText.isNotEmpty) ...[
                const SizedBox(height: 6),
                Text('Arguments', style: theme.textTheme.labelSmall),
                const SizedBox(height: 2),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: scheme.surface,
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: SelectableText(
                    argsText,
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 11,
                    ),
                  ),
                ),
              ],
              if (outputText.isNotEmpty) ...[
                const SizedBox(height: 6),
                Text('Result', style: theme.textTheme.labelSmall),
                const SizedBox(height: 2),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: scheme.surface,
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: SelectableText(
                    outputText,
                    style: const TextStyle(
                      fontFamily: 'monospace',
                      fontSize: 11,
                    ),
                  ),
                ),
              ],
              if (tc.error != null && tc.error!.isNotEmpty) ...[
                const SizedBox(height: 6),
                Text(
                  tc.error!,
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: scheme.error,
                  ),
                ),
              ],
            ],
          ],
        ),
      ),
    );
  }
}
