import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/auth/auth_state.dart';
import 'data/file_download_service.dart';
import 'state/chat_controller.dart';
import 'widgets/composer.dart';
import 'widgets/conversation_drawer.dart';
import 'widgets/message_bubble.dart';
import 'widgets/model_override_sheet.dart';
import 'widgets/reconnect_banner.dart';

/// Adaptive chat workspace:
/// - under 840dp mobile layout (NavigationDrawer, bottom sheets, keyboard-safe composer)
/// - 840dp and wider multi-pane layout (persistent sidebar + chat pane)
class ChatScreen extends ConsumerStatefulWidget {
  const ChatScreen({super.key});

  @override
  ConsumerState<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends ConsumerState<ChatScreen>
    with WidgetsBindingObserver {
  final _scrollCtrl = ScrollController();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _scrollCtrl.dispose();
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      ref.read(chatControllerProvider.notifier).reattachActiveConversation();
    }
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollCtrl.hasClients) {
        _scrollCtrl.animateTo(
          _scrollCtrl.position.maxScrollExtent,
          duration: const Duration(milliseconds: 180),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _downloadFile(String fileId, String? fileName) async {
    try {
      final out = await ref
          .read(fileDownloadServiceProvider)
          .downloadAndShare(fileId: fileId, fileName: fileName);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Saved ${out.uri.pathSegments.last}')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Download failed: $e')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<ChatState>(chatControllerProvider, (prev, next) {
      if (next.notice != null && next.noticeSeq != (prev?.noticeSeq ?? 0)) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(next.notice!)),
        );
      }
      if (next.messages.length != (prev?.messages.length ?? 0) ||
          (next.isStreaming &&
              next.messages.isNotEmpty &&
              next.messages.last.content != (prev?.messages.lastOrNull?.content ?? ''))) {
        _scrollToBottom();
      }
    });

    ref.listen<String?>(
      authControllerProvider.select((s) => s.adminNotice),
      (_, notice) {
        if (notice != null && notice.isNotEmpty) {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(notice)),
          );
          ref.read(authControllerProvider.notifier).clearAdminNotice();
        }
      },
    );

    final chat = ref.watch(chatControllerProvider);
    final conv = chat.selectedConversation;
    final bot = chat.activeBot;
    final isWide = MediaQuery.sizeOf(context).width >= 840;

    final chatPane = Column(
      children: [
        ReconnectBanner(
          onRetry: () =>
              ref.read(chatControllerProvider.notifier).reattachActiveConversation(),
        ),
        if (chat.error != null)
          Material(
            color: Theme.of(context).colorScheme.errorContainer,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      chat.error!,
                      style: TextStyle(
                        color: Theme.of(context).colorScheme.onErrorContainer,
                        fontSize: 12,
                      ),
                    ),
                  ),
                  IconButton(
                    icon: const Icon(Icons.close, size: 16),
                    onPressed: () =>
                        ref.read(chatControllerProvider.notifier).clearError(),
                  ),
                ],
              ),
            ),
          ),
        Expanded(
          child: chat.isLoadingInitial || chat.isLoadingMessages
              ? const Center(child: CircularProgressIndicator())
              : chat.messages.isEmpty
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.chat_bubble_outline,
                              size: 44,
                              color: Theme.of(context).colorScheme.primary,
                            ),
                            const SizedBox(height: 12),
                            Text(
                              bot != null
                                  ? 'Chat with ${bot.name}'
                                  : 'Start a conversation',
                              style: Theme.of(context).textTheme.titleMedium,
                            ),
                            const SizedBox(height: 6),
                            Text(
                              'Send a message or attach files to begin.',
                              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                                    color: Theme.of(context)
                                        .colorScheme
                                        .onSurfaceVariant,
                                  ),
                            ),
                          ],
                        ),
                      ),
                    )
                  : ListView.builder(
                      controller: _scrollCtrl,
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      itemCount: chat.messages.length,
                      itemBuilder: (context, index) {
                        final msg = chat.messages[index];
                        return MessageBubble(
                          message: msg,
                          resolvingApprovalIds: chat.resolvingApprovalIds,
                          onApproveTool: (id) => ref
                              .read(chatControllerProvider.notifier)
                              .resolveApproval(approvalId: id, approve: true),
                          onDenyTool: (id) => ref
                              .read(chatControllerProvider.notifier)
                              .resolveApproval(approvalId: id, approve: false),
                          onDownloadFile: _downloadFile,
                        );
                      },
                    ),
        ),
        ComposerWidget(
          isStreaming: chat.isStreaming,
          onSend: (text, attachments) => ref
              .read(chatControllerProvider.notifier)
              .sendMessage(content: text, attachments: attachments),
          onStop: () =>
              ref.read(chatControllerProvider.notifier).stopGeneration(),
        ),
      ],
    );

    return Scaffold(
      drawer: isWide
          ? null
          : const Drawer(
              child: ConversationSidebar(closeOnSelect: true),
            ),
      appBar: AppBar(
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              conv?.title ?? (bot?.name ?? 'AnyBot'),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            if (conv != null)
              Text(
                conv.hasOverride
                    ? (conv.modelIdOverride ?? 'Custom model override')
                    : (bot?.modelId ?? bot?.name ?? 'Default model'),
                style: Theme.of(context).textTheme.labelSmall?.copyWith(
                      color: Theme.of(context).colorScheme.onSurfaceVariant,
                    ),
              ),
          ],
        ),
        actions: [
          if (conv != null)
            IconButton(
              key: const Key('model_override_button'),
              tooltip: 'Override model for this chat',
              onPressed: () {
                showModalBottomSheet<void>(
                  context: context,
                  isScrollControlled: true,
                  builder: (_) => ModelOverrideSheet(conversation: conv),
                );
              },
              icon: Icon(
                Icons.tune,
                color: conv.hasOverride
                    ? Theme.of(context).colorScheme.primary
                    : null,
              ),
            ),
          IconButton(
            tooltip: 'New chat',
            onPressed: () =>
                ref.read(chatControllerProvider.notifier).createNewConversation(),
            icon: const Icon(Icons.add),
          ),
        ],
      ),
      body: isWide
          ? Row(
              children: [
                SizedBox(
                  width: 280,
                  child: DecoratedBox(
                    decoration: BoxDecoration(
                      border: Border(
                        right: BorderSide(
                          color: Theme.of(context).colorScheme.outlineVariant,
                        ),
                      ),
                    ),
                    child: const ConversationSidebar(closeOnSelect: false),
                  ),
                ),
                Expanded(child: chatPane),
              ],
            )
          : chatPane,
    );
  }
}
