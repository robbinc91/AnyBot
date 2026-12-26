import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../data/chat_repository.dart';
import '../models/file_record.dart';
import '../models/message.dart';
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
  });

  final MessageModel message;
  final Set<String> resolvingApprovalIds;
  final void Function(String approvalId)? onApproveTool;
  final void Function(String approvalId)? onDenyTool;
  final void Function(String fileId, String? fileName)? onDownloadFile;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isUser = message.isUser;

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
              // Non-fatal inline notice (§15.4 #10)
              if (message.notice != null && message.notice!.isNotEmpty)
                Container(
                  margin: const EdgeInsets.only(bottom: 6),
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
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
                      avatar: const Icon(Icons.insert_drive_file_outlined, size: 16),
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

              // Tool calls (AC-12.8)
              if (!isUser && message.toolCalls.isNotEmpty)
                ...message.toolCalls.map((tc) => ToolCallCard(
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
                    )),

              // Main bubble content
              if (message.content.isNotEmpty || (isUser == false && message.isStreaming && message.toolCalls.isEmpty))
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                  decoration: BoxDecoration(
                    color: isUser
                        ? scheme.primaryContainer
                        : scheme.surfaceContainerLow,
                    borderRadius: BorderRadius.circular(14),
                    border: isUser
                        ? null
                        : Border.all(color: scheme.outlineVariant),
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
                                    color: scheme.primary,
                                  ),
                                ),
                                const SizedBox(width: 8),
                                const Text('Thinking...'),
                              ],
                            )
                          : MarkdownMessage(data: message.content),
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
                    child: const Icon(Icons.download, size: 14, color: Colors.white),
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
                  Icon(Icons.broken_image_outlined, color: scheme.onSurfaceVariant),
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
