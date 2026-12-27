import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../rooms/models/room_models.dart';
import '../../rooms/utils/room_helpers.dart';
import '../data/chat_repository.dart';
import '../models/bot.dart';
import '../models/file_record.dart';
import '../models/message.dart';
import 'delegation_card.dart';
import 'management_action_card.dart';
import 'markdown_message.dart';
import 'tool_call_card.dart';

class MessageBubble extends StatelessWidget {
  const MessageBubble({
    super.key,
    required this.message,
    this.resolvingApprovalIds = const {},
    this.onApproveTool,
    this.onDenyTool,
    this.onDownloadFile,
    this.onOpenConversation,
    this.delegationsById = const {},
    this.botMap = const {},
    this.showSpeakerHeader = false,
    this.isLeader = false,
    this.speakerName,
    this.speakerAvatarIcon,
    this.speakerAccent,
  });

  final MessageModel message;
  final Set<String> resolvingApprovalIds;
  final void Function(String approvalId)? onApproveTool;
  final void Function(String approvalId)? onDenyTool;
  final void Function(String fileId, String? fileName)? onDownloadFile;
  final void Function(String conversationId)? onOpenConversation;
  final Map<String, DelegationRecordModel> delegationsById;
  final Map<String, BotModel> botMap;
  final bool showSpeakerHeader;
  final bool isLeader;
  final String? speakerName;
  final String? speakerAvatarIcon;
  final BotAccent? speakerAccent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isUser = message.isUser;
    final effectiveSpeakerName = speakerName ?? message.senderBotName;
    final effectiveAccent = speakerAccent ??
        (showSpeakerHeader && !isUser
            ? getBotAccent(message.senderBotId ?? effectiveSpeakerName)
            : null);
    final isFinalAnswer = message.isFinalAnswer;
    final isLeaderPlan = message.isLeaderPlan;
    final isMemberContribution = message.isMemberContribution;
    final stepLabel = formatStepLabel(
      message.workflowStepIndex,
      message.workflowStepTitle,
    );
    final finalAnswerColor = theme.brightness == Brightness.dark
        ? Colors.green.shade300
        : Colors.green.shade700;

    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      child: Align(
        alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxWidth: isUser ? 520 : 760,
          ),
          child: Column(
            crossAxisAlignment:
                isUser ? CrossAxisAlignment.end : CrossAxisAlignment.start,
            children: [
              // Per-bot attributed speaker header + M5 team role/step badges (AC-13.9, AC-14.14)
              if (!isUser &&
                  ((showSpeakerHeader && effectiveSpeakerName != null) ||
                      isFinalAnswer ||
                      isLeaderPlan ||
                      isMemberContribution ||
                      stepLabel != null))
                Padding(
                  padding: const EdgeInsets.only(bottom: 5),
                  child: Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      if (showSpeakerHeader && effectiveSpeakerName != null) ...[
                        _BotBadgeAvatar(
                          name: effectiveSpeakerName,
                          avatarIcon: speakerAvatarIcon,
                          accent: effectiveAccent!,
                        ),
                        if (isLeader)
                          Icon(
                            Icons.workspace_premium,
                            key: Key('leader_crown_${message.id}'),
                            size: 15,
                            color: Colors.amber.shade700,
                          ),
                        Text(
                          effectiveSpeakerName,
                          style: theme.textTheme.labelMedium?.copyWith(
                            color: effectiveAccent.primary,
                            fontWeight: FontWeight.w700,
                          ),
                        ),
                      ],
                      if (isFinalAnswer)
                        _RolePill(
                          key: Key('final_answer_badge_${message.id}'),
                          icon: Icons.check_circle_outline,
                          label: 'Final Answer',
                          color: finalAnswerColor,
                        ),
                      if (isLeaderPlan)
                        _RolePill(
                          key: Key('leader_plan_badge_${message.id}'),
                          icon: Icons.alt_route,
                          label: 'Leader Plan',
                          color: scheme.primary,
                        ),
                      if (isMemberContribution)
                        _RolePill(
                          key: Key('member_step_badge_${message.id}'),
                          icon: Icons.account_tree_outlined,
                          label: stepLabel ?? 'Member Contribution',
                          color: scheme.secondary,
                        ),
                      if (!isMemberContribution &&
                          !isFinalAnswer &&
                          !isLeaderPlan &&
                          stepLabel != null)
                        _RolePill(
                          key: Key('workflow_step_badge_${message.id}'),
                          icon: Icons.account_tree_outlined,
                          label: stepLabel,
                          color: scheme.onSurfaceVariant,
                        ),
                      if (showSpeakerHeader &&
                          message.modelId != null &&
                          message.modelId!.isNotEmpty)
                        Text(
                          message.modelId!,
                          style: theme.textTheme.labelSmall?.copyWith(
                            color: scheme.onSurfaceVariant,
                          ),
                          overflow: TextOverflow.ellipsis,
                        ),
                    ],
                  ),
                ),

              // Non-fatal inline notice (§15.4 #10)
              if (message.notice != null && message.notice!.isNotEmpty)
                Container(
                  margin: const EdgeInsets.only(bottom: 6),
                  padding:
                      const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                  decoration: BoxDecoration(
                    color: scheme.tertiaryContainer,
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(Icons.info_outline,
                          size: 14, color: scheme.onTertiaryContainer),
                      const SizedBox(width: 6),
                      Flexible(
                        child: Text(
                          message.notice!,
                          style: theme.textTheme.labelSmall?.copyWith(
                            color: scheme.onTertiaryContainer,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),

              // Attached files / vision thumbnails (AC-12.7)
              if (message.files.isNotEmpty)
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  alignment: isUser ? WrapAlignment.end : WrapAlignment.start,
                  children: message.files.map((f) {
                    if (f.isImage) {
                      return _AuthImageThumbnail(
                        file: f,
                        onDownload: onDownloadFile == null
                            ? null
                            : () => onDownloadFile!(f.id, f.displayName),
                      );
                    }
                    return ActionChip(
                      avatar:
                          const Icon(Icons.insert_drive_file_outlined, size: 16),
                      label: Text(
                        f.displayName,
                        overflow: TextOverflow.ellipsis,
                      ),
                      onPressed: onDownloadFile == null
                          ? null
                          : () => onDownloadFile!(f.id, f.displayName),
                    );
                  }).toList(),
                ),

              if (message.files.isNotEmpty && message.content.isNotEmpty)
                const SizedBox(height: 6),

              // Tool calls & delegation cards (AC-12.8, AC-13.4, AC-13.12)
              if (!isUser && message.toolCalls.isNotEmpty)
                ...message.toolCalls.map((tc) {
                  if (tc.isDelegation) {
                    final record = tc.delegationId != null
                        ? delegationsById[tc.delegationId!]
                        : null;
                    return DelegationCard(
                      toolCall: tc,
                      delegation: record,
                      botMap: botMap,
                      callerBotName:
                          showSpeakerHeader ? effectiveSpeakerName : tc.botName,
                      callerBotAccent: effectiveAccent,
                      onOpenConversation: onOpenConversation,
                    );
                  }
                  if (isManagementTool(tc.name)) {
                    return ManagementActionCard(
                      toolCall: tc,
                      isResolving: tc.approvalId != null &&
                          resolvingApprovalIds.contains(tc.approvalId),
                      onApprove: (tc.approvalId != null && onApproveTool != null)
                          ? () => onApproveTool!(tc.approvalId!)
                          : null,
                      onDeny: (tc.approvalId != null && onDenyTool != null)
                          ? () => onDenyTool!(tc.approvalId!)
                          : null,
                      callerBotName:
                          showSpeakerHeader ? effectiveSpeakerName : tc.botName,
                      callerBotAccent: effectiveAccent,
                    );
                  }
                  return ToolCallCard(
                    toolCall: tc,
                    isResolving: tc.approvalId != null &&
                        resolvingApprovalIds.contains(tc.approvalId),
                    onApprove: (tc.approvalId != null && onApproveTool != null)
                        ? () => onApproveTool!(tc.approvalId!)
                        : null,
                    onDeny: (tc.approvalId != null && onDenyTool != null)
                        ? () => onDenyTool!(tc.approvalId!)
                        : null,
                    onDownloadOutput: onDownloadFile == null
                        ? null
                        : (fileId) => onDownloadFile!(fileId, null),
                    callerBotName:
                        showSpeakerHeader ? effectiveSpeakerName : tc.botName,
                    callerBotAccent: effectiveAccent,
                  );
                }),

              // Main bubble content
              if (message.content.isNotEmpty ||
                  (!isUser && message.isStreaming && message.toolCalls.isEmpty))
                ClipRRect(
                  borderRadius: BorderRadius.circular(14),
                  child: Container(
                    decoration: BoxDecoration(
                      color: isUser
                          ? scheme.primaryContainer
                          : isFinalAnswer
                              ? Colors.green.withValues(
                                  alpha: theme.brightness == Brightness.dark
                                      ? 0.14
                                      : 0.08,
                                )
                              : scheme.surfaceContainerLow,
                      borderRadius: BorderRadius.circular(14),
                      border: isUser
                          ? null
                          : Border.all(
                              color: isFinalAnswer
                                  ? finalAnswerColor.withValues(alpha: 0.7)
                                  : effectiveAccent != null
                                      ? effectiveAccent.primary
                                          .withValues(alpha: 0.35)
                                      : scheme.outlineVariant,
                              width: isFinalAnswer ? 1.5 : 1,
                            ),
                    ),
                    child: Stack(
                      children: [
                        if (!isUser && (isFinalAnswer || effectiveAccent != null))
                          Positioned(
                            left: 0,
                            top: 0,
                            bottom: 0,
                            width: 4,
                            child: ColoredBox(
                              color: isFinalAnswer
                                  ? finalAnswerColor
                                  : effectiveAccent!.primary,
                            ),
                          ),
                        Padding(
                          padding: EdgeInsets.fromLTRB(
                            !isUser && (isFinalAnswer || effectiveAccent != null)
                                ? 16
                                : 14,
                            10,
                            14,
                            10,
                          ),
                          child: isUser
                      ? SelectableText(
                          message.content,
                          style: theme.textTheme.bodyMedium?.copyWith(
                            color: scheme.onPrimaryContainer,
                          ),
                        )
                      : message.content.isEmpty && message.isStreaming
                          ? Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                SizedBox(
                                  width: 14,
                                  height: 14,
                                  child: CircularProgressIndicator(
                                    strokeWidth: 2,
                                    color: effectiveAccent?.primary ??
                                        scheme.primary,
                                  ),
                                ),
                                const SizedBox(width: 8),
                                Text(
                                  showSpeakerHeader &&
                                          effectiveSpeakerName != null
                                      ? '$effectiveSpeakerName is thinking...'
                                      : 'Thinking...',
                                ),
                              ],
                            )
                          : MarkdownMessage(data: message.content),
                        ),
                      ],
                    ),
                  ),
                ),

              // Error or stopped status
              if (message.status == 'error' && message.error != null)
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    message.error!,
                    style: theme.textTheme.labelSmall?.copyWith(
                      color: scheme.error,
                    ),
                  ),
                ),
              if (message.status == 'stopped')
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: Text(
                    'Generation stopped',
                    style: theme.textTheme.labelSmall?.copyWith(
                      color: scheme.onSurfaceVariant,
                      fontStyle: FontStyle.italic,
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _BotBadgeAvatar extends StatelessWidget {
  const _BotBadgeAvatar({
    required this.name,
    this.avatarIcon,
    required this.accent,
  });

  final String name;
  final String? avatarIcon;
  final BotAccent accent;

  @override
  Widget build(BuildContext context) {
    final brightness = Theme.of(context).brightness;
    final showEmoji = isEmojiAvatar(avatarIcon);
    return CircleAvatar(
      radius: 12,
      backgroundColor: accent.backgroundFor(brightness),
      child: showEmoji
          ? Text(
              avatarIcon!.trim(),
              style: const TextStyle(fontSize: 12),
            )
          : Text(
              botInitials(name),
              style: TextStyle(
                fontSize: 10,
                fontWeight: FontWeight.w700,
                color: accent.primary,
              ),
            ),
    );
  }
}

class _AuthImageThumbnail extends ConsumerWidget {
  const _AuthImageThumbnail({
    required this.file,
    this.onDownload,
  });

  final FileRecordModel file;
  final VoidCallback? onDownload;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final asyncBytes = ref.watch(authenticatedFileBytesProvider(file.id));
    final scheme = Theme.of(context).colorScheme;

    return InkWell(
      onTap: onDownload,
      borderRadius: BorderRadius.circular(10),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(10),
        child: Container(
          width: 140,
          height: 110,
          color: scheme.surfaceContainerHighest,
          child: asyncBytes.when(
            data: (bytes) => Stack(
              fit: StackFit.expand,
              children: [
                Image.memory(bytes, fit: BoxFit.cover),
                Positioned(
                  right: 4,
                  bottom: 4,
                  child: CircleAvatar(
                    radius: 13,
                    backgroundColor: Colors.black54,
                    child:
                        const Icon(Icons.download, size: 14, color: Colors.white),
                  ),
                ),
              ],
            ),
            loading: () => const Center(
              child: SizedBox(
                width: 20,
                height: 20,
                child: CircularProgressIndicator(strokeWidth: 2),
              ),
            ),
            error: (_, _) => Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(Icons.broken_image_outlined,
                      color: scheme.onSurfaceVariant),
                  const SizedBox(height: 4),
                  Text(
                    file.displayName,
                    style: Theme.of(context).textTheme.labelSmall,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}


class _RolePill extends StatelessWidget {
  const _RolePill({
    super.key,
    required this.icon,
    required this.label,
    required this.color,
  });

  final IconData icon;
  final String label;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.13),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 12, color: color),
          const SizedBox(width: 4),
          Text(
            label,
            style: Theme.of(context).textTheme.labelSmall?.copyWith(
                  color: color,
                  fontWeight: FontWeight.w700,
                ),
          ),
        ],
      ),
    );
  }
}
