import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_error.dart';
import '../../../core/share/pending_share.dart';
import '../data/chat_repository.dart';
import '../models/file_record.dart';
import '../state/chat_controller.dart';

class ComposerWidget extends ConsumerStatefulWidget {
  const ComposerWidget({
    super.key,
    required this.isStreaming,
    required this.onSend,
    required this.onStop,
  });

  final bool isStreaming;
  final Future<void> Function(String text, List<FileRecordModel> attachments) onSend;
  final VoidCallback onStop;

  @override
  ConsumerState<ComposerWidget> createState() => ComposerWidgetState();
}

class ComposerWidgetState extends ConsumerState<ComposerWidget> {
  final _textCtrl = TextEditingController();
  late final FocusNode _focusNode;
  final List<FileRecordModel> _attachments = [];
  bool _uploading = false;

  @override
  void initState() {
    super.initState();
    _focusNode = FocusNode(onKeyEvent: _handleKeyEvent);
    Future.microtask(_consumePendingShareIfAny);
  }

  @override
  void dispose() {
    _focusNode.dispose();
    _textCtrl.dispose();
    super.dispose();
  }

  /// Desktop keyboard shortcut inside composer (AC-12.13):
  /// - Enter sends message (on >=840dp desktop layout)
  /// - Shift+Enter inserts a newline
  KeyEventResult _handleKeyEvent(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent) return KeyEventResult.ignored;
    final isEnter = event.logicalKey == LogicalKeyboardKey.enter ||
        event.logicalKey == LogicalKeyboardKey.numpadEnter;
    if (!isEnter) return KeyEventResult.ignored;

    final isWide = mounted && MediaQuery.sizeOf(context).width >= 840;
    if (!isWide) return KeyEventResult.ignored;

    final isShift = HardwareKeyboard.instance.isShiftPressed;
    if (isShift) {
      return KeyEventResult.ignored; // Insert newline natively.
    }

    if (!widget.isStreaming && !_uploading) {
      _handleSend();
      return KeyEventResult.handled;
    }
    return KeyEventResult.handled;
  }

  /// Uploads files dropped onto the chat pane via desktop_drop (AC-12.13).
  Future<void> uploadDroppedFiles(List<DropItem> items) async {
    if (items.isEmpty) return;
    setState(() => _uploading = true);
    final repo = ref.read(chatRepositoryProvider);
    final chat = ref.read(chatControllerProvider);
    try {
      for (final item in items) {
        FileRecordModel record;
        if (item.path.isNotEmpty) {
          record = await repo.uploadFilePath(
            path: item.path,
            fileName: item.name,
            conversationId: chat.selectedConversationId,
            botId: chat.activeBot?.id,
          );
        } else {
          final bytes = await item.readAsBytes();
          record = await repo.uploadFileBytes(
            bytes: bytes,
            fileName: item.name,
            conversationId: chat.selectedConversationId,
            botId: chat.activeBot?.id,
          );
        }
        if (mounted) {
          setState(() => _attachments.add(record));
        }
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Drop upload failed: ${e.message}')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not upload dropped file: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  Future<void> _consumePendingShareIfAny() async {
    final payload = ref.read(pendingShareProvider);
    if (payload == null || payload.isEmpty) return;
    final consumed = ref.read(pendingShareProvider.notifier).consume();
    if (consumed == null) return;

    if (consumed.text != null && consumed.text!.isNotEmpty) {
      final existing = _textCtrl.text;
      _textCtrl.text =
          existing.isEmpty ? consumed.text! : '$existing\n${consumed.text!}';
      _textCtrl.selection = TextSelection.fromPosition(
        TextPosition(offset: _textCtrl.text.length),
      );
      if (mounted) setState(() {});
    }

    if (consumed.files.isNotEmpty) {
      await _uploadSharedFiles(consumed.files);
    }
  }

  Future<void> _uploadSharedFiles(List<PendingShareFile> files) async {
    setState(() => _uploading = true);
    final repo = ref.read(chatRepositoryProvider);
    final chat = ref.read(chatControllerProvider);
    try {
      for (final sf in files) {
        final record = await repo.uploadFilePath(
          path: sf.path,
          fileName: sf.name,
          mimeType: sf.mimeType,
          conversationId: chat.selectedConversationId,
          botId: chat.activeBot?.id,
        );
        if (mounted) {
          setState(() => _attachments.add(record));
        }
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Share upload failed: ${e.message}')),
        );
      }
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  Future<void> _pickAttachments({required bool imagesOnly}) async {
    try {
      final files = await FilePicker.pickFiles(
        type: imagesOnly ? FileType.image : FileType.any,
      );
      if (files.isEmpty) return;
      setState(() => _uploading = true);
      final repo = ref.read(chatRepositoryProvider);
      final chat = ref.read(chatControllerProvider);

      for (final f in files) {
        final path = f.path;
        FileRecordModel record;
        if (path != null && path.isNotEmpty) {
          record = await repo.uploadFilePath(
            path: path,
            fileName: f.name,
            conversationId: chat.selectedConversationId,
            botId: chat.activeBot?.id,
          );
        } else {
          final bytes = await f.xFile.readAsBytes();
          record = await repo.uploadFileBytes(
            bytes: bytes,
            fileName: f.name,
            conversationId: chat.selectedConversationId,
            botId: chat.activeBot?.id,
          );
        }
        if (mounted) {
          setState(() => _attachments.add(record));
        }
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Upload failed: ${e.message}')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not pick file: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  void _showAttachmentMenu() {
    showModalBottomSheet<void>(
      context: context,
      builder: (ctx) => SafeArea(
        child: Wrap(
          children: [
            ListTile(
              leading: const Icon(Icons.image_outlined),
              title: const Text('Attach image'),
              onTap: () {
                Navigator.pop(ctx);
                _pickAttachments(imagesOnly: true);
              },
            ),
            ListTile(
              leading: const Icon(Icons.attach_file),
              title: const Text('Attach file'),
              onTap: () {
                Navigator.pop(ctx);
                _pickAttachments(imagesOnly: false);
              },
            ),
          ],
        ),
      ),
    );
  }

  Future<void> _handleSend() async {
    final text = _textCtrl.text;
    if (text.trim().isEmpty && _attachments.isEmpty) return;
    final attached = List<FileRecordModel>.from(_attachments);
    _textCtrl.clear();
    setState(() => _attachments.clear());
    await widget.onSend(text, attached);
  }

  @override
  Widget build(BuildContext context) {
    // React if a new Android ACTION_SEND arrives while ChatScreen is already mounted.
    ref.listen<PendingSharePayload?>(pendingShareProvider, (prev, next) {
      if (next != null && !next.isEmpty) {
        Future.microtask(_consumePendingShareIfAny);
      }
    });

    final scheme = Theme.of(context).colorScheme;
    final isWide = MediaQuery.sizeOf(context).width >= 840;

    return SafeArea(
      top: false,
      child: Container(
        padding: const EdgeInsets.fromLTRB(10, 6, 10, 8),
        decoration: BoxDecoration(
          color: scheme.surface,
          border: Border(top: BorderSide(color: scheme.outlineVariant)),
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (_attachments.isNotEmpty || _uploading)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    ..._attachments.map(
                      (f) => InputChip(
                        avatar: Icon(
                          f.isImage
                              ? Icons.image_outlined
                              : Icons.insert_drive_file_outlined,
                          size: 16,
                        ),
                        label: Text(
                          f.displayName,
                          overflow: TextOverflow.ellipsis,
                        ),
                        onDeleted: () {
                          setState(
                            () => _attachments.removeWhere((x) => x.id == f.id),
                          );
                        },
                      ),
                    ),
                    if (_uploading)
                      const Chip(
                        avatar: SizedBox(
                          width: 14,
                          height: 14,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        ),
                        label: Text('Uploading...'),
                      ),
                  ],
                ),
              ),
            Row(
              crossAxisAlignment: CrossAxisAlignment.end,
              children: [
                IconButton(
                  key: const Key('attach_button'),
                  tooltip: 'Attach file or image',
                  onPressed: _uploading ? null : _showAttachmentMenu,
                  icon: const Icon(Icons.add_circle_outline),
                ),
                Expanded(
                  child: TextField(
                    key: const Key('composer_text_field'),
                    controller: _textCtrl,
                    focusNode: _focusNode,
                    minLines: 1,
                    maxLines: 5,
                    textInputAction: TextInputAction.newline,
                    decoration: InputDecoration(
                      hintText: isWide
                          ? 'Message AnyBot... (Enter send, Shift+Enter newline)'
                          : 'Message AnyBot...',
                      isDense: true,
                    ),
                  ),
                ),
                const SizedBox(width: 6),
                if (widget.isStreaming)
                  IconButton.filled(
                    key: const Key('stop_generation_button'),
                    tooltip: 'Stop generating (Esc)',
                    onPressed: widget.onStop,
                    style: IconButton.styleFrom(
                      backgroundColor: scheme.error,
                      foregroundColor: scheme.onError,
                    ),
                    icon: const Icon(Icons.stop),
                  )
                else
                  IconButton.filled(
                    key: const Key('send_message_button'),
                    tooltip: 'Send message',
                    onPressed: _uploading ? null : _handleSend,
                    icon: const Icon(Icons.arrow_upward),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}
