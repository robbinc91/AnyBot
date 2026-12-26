import 'package:desktop_drop/desktop_drop.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/auth/auth_state.dart';
import '../../core/widgets/adaptive_shell.dart';
import '../../core/widgets/quick_switch_dialog.dart';
import 'data/file_download_service.dart';
import 'state/chat_controller.dart';
import 'widgets/chat_inspector_panel.dart';
import 'widgets/composer.dart';
import 'widgets/conversation_drawer.dart';
import 'widgets/message_bubble.dart';
import 'widgets/model_override_sheet.dart';
import 'widgets/reconnect_banner.dart';

/// Adaptive chat workspace:
/// - under 840dp mobile layout (NavigationDrawer, bottom sheets, keyboard-safe composer)
/// - 840dp and wider desktop layout (NavigationRail + persistent sidebar + chat pane
///   with drag-and-drop upload + collapsible right inspector panel + keyboard shortcuts)
class ChatScreen extends ConsumerStatefulWidget {
  const ChatScreen({super.key, this.initialConversationId});

  final String? initialConversationId;

  @override
  ConsumerState<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends ConsumerState<ChatScreen>
    with WidgetsBindingObserver {
  final _scrollCtrl = ScrollController();
  final _composerKey = GlobalKey<ComposerWidgetState>();
  bool _showInspector = true;
  bool _draggingOver = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    if (widget.initialConversationId != null &&
        widget.initialConversationId!.isNotEmpty) {
      Future.microtask(() {
        ref
            .read(chatControllerProvider.notifier)
            .selectConversation(widget.initialConversationId!);
      });
    }
  }

  @override
  void didUpdateWidget(covariant ChatScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.initialConversationId != null &&
        widget.initialConversationId!.isNotEmpty &&
        widget.initialConversationId != oldWidget.initialConversationId) {
      Future.microtask(() {
        ref
            .read(chatControllerProvider.notifier)
            .selectConversation(widget.initialConversationId!);
      });
    }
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

  void _handleEscape() {
    final chat = ref.read(chatControllerProvider);
    if (chat.isStreaming) {
      ref.read(chatControllerProvider.notifier).stopGeneration();
      return;
    }
    if (Navigator.of(context).canPop()) {
      Navigator.of(context).pop();
      return;
    }
    if (_showInspector && MediaQuery.sizeOf(context).width >= 840) {
      setState(() => _showInspector = false);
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
              next.messages.last.content !=
                  (prev?.messages.lastOrNull?.content ?? ''))) {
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
    final scheme = Theme.of(context).colorScheme;

    final rawChatPane = Column(
      children: [
        ReconnectBanner(
          onRetry: () => ref
              .read(chatControllerProvider.notifier)
              .reattachActiveConversation(),
        ),
        if (chat.error != null)
          Material(
            color: scheme.errorContainer,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      chat.error!,
                      style: TextStyle(
                        color: scheme.onErrorContainer,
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
                              color: scheme.primary,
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
                              isWide
                                  ? 'Send a message, drop files here, or press Ctrl+K to jump.'
                                  : 'Send a message or attach files to begin.',
                              style: Theme.of(context)
                                  .textTheme
                                  .bodySmall
                                  ?.copyWith(color: scheme.onSurfaceVariant),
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
                        final botMap = {for (final b in chat.bots) b.id: b};
                        return MessageBubble(
                          message: msg,
                          resolvingApprovalIds: chat.resolvingApprovalIds,
                          delegationsById: chat.delegationsById,
                          botMap: botMap,
                          onApproveTool: (id) => ref
                              .read(chatControllerProvider.notifier)
                              .resolveApproval(approvalId: id, approve: true),
                          onDenyTool: (id) => ref
                              .read(chatControllerProvider.notifier)
                              .resolveApproval(approvalId: id, approve: false),
                          onDownloadFile: _downloadFile,
                          onOpenConversation: (convId) => ref
                              .read(chatControllerProvider.notifier)
                              .selectConversation(convId),
                        );
                      },
                    ),
        ),
        ComposerWidget(
          key: _composerKey,
          isStreaming: chat.isStreaming,
          onSend: (text, attachments) => ref
              .read(chatControllerProvider.notifier)
              .sendMessage(content: text, attachments: attachments),
          onStop: () =>
              ref.read(chatControllerProvider.notifier).stopGeneration(),
        ),
      ],
    );

    final chatPane = DropTarget(
      onDragEntered: (_) {
        if (mounted) setState(() => _draggingOver = true);
      },
      onDragExited: (_) {
        if (mounted) setState(() => _draggingOver = false);
      },
      onDragDone: (details) {
        if (mounted) setState(() => _draggingOver = false);
        _composerKey.currentState?.uploadDroppedFiles(details.files);
      },
      child: Stack(
        children: [
          rawChatPane,
          if (_draggingOver)
            Positioned.fill(
              child: IgnorePointer(
                child: Container(
                  color: scheme.primary.withValues(alpha: 0.12),
                  alignment: Alignment.center,
                  child: Card(
                    elevation: 4,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 24,
                        vertical: 16,
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.upload_file, color: scheme.primary),
                          const SizedBox(width: 10),
                          const Text('Drop files to attach to message'),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );

    return AppShortcutsScope(
      onEscape: _handleEscape,
      child: Scaffold(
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
                        color: scheme.onSurfaceVariant,
                      ),
                ),
            ],
          ),
          actions: [
            if (isWide)
              IconButton(
                key: const Key('quick_switch_button'),
                tooltip: 'Quick switch (Ctrl+K)',
                onPressed: () => showQuickSwitchDialog(context),
                icon: const Icon(Icons.search),
              ),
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
                  color: conv.hasOverride ? scheme.primary : null,
                ),
              ),
            IconButton(
              tooltip: 'New chat (Ctrl+N)',
              onPressed: () => ref
                  .read(chatControllerProvider.notifier)
                  .createNewConversation(),
              icon: const Icon(Icons.add),
            ),
            if (isWide)
              IconButton(
                key: const Key('toggle_inspector_button'),
                tooltip: _showInspector ? 'Hide details' : 'Show details',
                onPressed: () =>
                    setState(() => _showInspector = !_showInspector),
                icon: Icon(
                  _showInspector
                      ? Icons.view_sidebar
                      : Icons.view_sidebar_outlined,
                ),
              ),
          ],
        ),
        body: isWide
            ? Row(
                children: [
                  const DesktopNavRail(currentRoute: '/chat'),
                  SizedBox(
                    width: 280,
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        border: Border(
                          right: BorderSide(color: scheme.outlineVariant),
                        ),
                      ),
                      child: const ConversationSidebar(closeOnSelect: false),
                    ),
                  ),
                  Expanded(child: chatPane),
                  if (_showInspector)
                    ChatInspectorPanel(
                      onClose: () => setState(() => _showInspector = false),
                      onDownloadFile: _downloadFile,
                    ),
                ],
              )
            : chatPane,
      ),
    );
  }
}
