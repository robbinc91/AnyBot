import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import '../../../core/api/api_error.dart';
import '../../chat/data/chat_repository.dart';
import '../../chat/models/bot.dart';
import '../../chat/models/file_record.dart';
import '../models/room_models.dart';
import '../utils/room_helpers.dart';

/// Room chat composer with `@` mention autocomplete popup, file/image uploads,
/// desktop drag-and-drop support, Enter-to-send, and Stop button (AC-13.7, AC-13.12).
class RoomComposerWidget extends ConsumerStatefulWidget {
  const RoomComposerWidget({
    super.key,
    required this.roomId,
    required this.participants,
    required this.botMap,
    required this.isRunning,
    required this.onSend,
    required this.onStop,
    this.disabled = false,
  });

  final String roomId;
  final List<RoomParticipantModel> participants;
  final Map<String, BotModel> botMap;
  final bool isRunning;
  final bool disabled;
  final Future<void> Function(String text, List<FileRecordModel> attachments)
      onSend;
  final VoidCallback onStop;

  @override
  ConsumerState<RoomComposerWidget> createState() => RoomComposerWidgetState();
}

class RoomComposerWidgetState extends ConsumerState<RoomComposerWidget> {
  final _textCtrl = TextEditingController();
  late final FocusNode _focusNode;
  final List<FileRecordModel> _attachments = [];
  bool _uploading = false;
  MentionMatch? _activeMention;
  int _selectedSuggestion = 0;

  @override
  void initState() {
    super.initState();
    _focusNode = FocusNode(onKeyEvent: _handleKeyEvent);
    _textCtrl.addListener(_updateMentionMatch);
  }

  @override
  void dispose() {
    _textCtrl.removeListener(_updateMentionMatch);
    _focusNode.dispose();
    _textCtrl.dispose();
    super.dispose();
  }

  List<ResolvedParticipant> get _filteredMentions {
    final m = _activeMention;
    if (m == null) return const [];
    final q = m.query.toLowerCase();
    return widget.participants
        .map((p) => resolveParticipant(p, widget.botMap))
        .where((r) => q.isEmpty || r.name.toLowerCase().contains(q))
        .toList();
  }

  void _updateMentionMatch() {
    final sel = _textCtrl.selection;
    final cursor = sel.isValid ? sel.baseOffset : _textCtrl.text.length;
    final match = findActiveMention(_textCtrl.text, cursor);
    if (match?.start != _activeMention?.start ||
        match?.end != _activeMention?.end ||
        match?.query != _activeMention?.query) {
      setState(() {
        _activeMention = match;
        _selectedSuggestion = 0;
      });
    }
  }

  void _insertMention(ResolvedParticipant participant) {
    final match = _activeMention;
    if (match == null) return;
    final result = applyMentionInsertion(
      _textCtrl.text,
      match,
      participant.name,
    );
    _textCtrl.value = TextEditingValue(
      text: result.nextText,
      selection: TextSelection.collapsed(offset: result.nextCursor),
    );
    setState(() {
      _activeMention = null;
      _selectedSuggestion = 0;
    });
    _focusNode.requestFocus();
  }

  KeyEventResult _handleKeyEvent(FocusNode node, KeyEvent event) {
    if (event is! KeyDownEvent) return KeyEventResult.ignored;

    final suggestions = _filteredMentions;
    if (suggestions.isNotEmpty) {
      if (event.logicalKey == LogicalKeyboardKey.arrowDown) {
        setState(() {
          _selectedSuggestion = (_selectedSuggestion + 1) % suggestions.length;
        });
        return KeyEventResult.handled;
      }
      if (event.logicalKey == LogicalKeyboardKey.arrowUp) {
        setState(() {
          _selectedSuggestion =
              (_selectedSuggestion - 1 + suggestions.length) %
                  suggestions.length;
        });
        return KeyEventResult.handled;
      }
      if (event.logicalKey == LogicalKeyboardKey.tab ||
          event.logicalKey == LogicalKeyboardKey.enter ||
          event.logicalKey == LogicalKeyboardKey.numpadEnter) {
        _insertMention(suggestions[_selectedSuggestion.clamp(0, suggestions.length - 1)]);
        return KeyEventResult.handled;
      }
      if (event.logicalKey == LogicalKeyboardKey.escape) {
        setState(() => _activeMention = null);
        return KeyEventResult.handled;
      }
    }

    final isEnter = event.logicalKey == LogicalKeyboardKey.enter ||
        event.logicalKey == LogicalKeyboardKey.numpadEnter;
    if (!isEnter) return KeyEventResult.ignored;

    final isWide = mounted && MediaQuery.sizeOf(context).width >= 840;
    if (!isWide) return KeyEventResult.ignored;

    if (HardwareKeyboard.instance.isShiftPressed) {
      return KeyEventResult.ignored;
    }

    if (!widget.isRunning && !widget.disabled && !_uploading) {
      _handleSend();
      return KeyEventResult.handled;
    }
    return KeyEventResult.handled;
  }

  /// Uploads files dropped onto the room chat pane via desktop_drop.
  Future<void> uploadDroppedFiles(List<DropItem> items) async {
    if (items.isEmpty) return;
    setState(() => _uploading = true);
    final repo = ref.read(chatRepositoryProvider);
    try {
      for (final item in items) {
        FileRecordModel record;
        if (item.path.isNotEmpty) {
          record = await repo.uploadFilePath(
            path: item.path,
            fileName: item.name,
            conversationId: widget.roomId,
          );
        } else {
          final bytes = await item.readAsBytes();
          record = await repo.uploadFileBytes(
            bytes: bytes,
            fileName: item.name,
            conversationId: widget.roomId,
          );
        }
        if (mounted) setState(() => _attachments.add(record));
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Drop upload failed: ${e.message}')),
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
      for (final f in files) {
        FileRecordModel record;
        final path = f.path;
        if (path != null && path.isNotEmpty) {
          record = await repo.uploadFilePath(
            path: path,
            fileName: f.name,
            conversationId: widget.roomId,
          );
        } else {
          final bytes = await f.xFile.readAsBytes();
          record = await repo.uploadFileBytes(
            bytes: bytes,
            fileName: f.name,
            conversationId: widget.roomId,
          );
        }
        if (mounted) setState(() => _attachments.add(record));
      }
    } on ApiException catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Upload failed: ${e.message}')),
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
    setState(() {
      _attachments.clear();
      _activeMention = null;
    });
    await widget.onSend(text, attached);
  }

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final theme = Theme.of(context);
    final isWide = MediaQuery.sizeOf(context).width >= 840;
    final suggestions = _filteredMentions;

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
            if (suggestions.isNotEmpty)
              Padding(
                padding: const EdgeInsets.only(bottom: 6),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxHeight: 200),
                  child: Material(
                    key: const Key('mention_autocomplete_popup'),
                    color: scheme.surfaceContainerHigh,
                    clipBehavior: Clip.antiAlias,
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(12),
                      side: BorderSide(color: scheme.outlineVariant),
                    ),
                    child: ListView.builder(
                  shrinkWrap: true,
                  itemCount: suggestions.length,
                  itemBuilder: (context, idx) {
                    final p = suggestions[idx];
                    final accent = getBotAccent(p.botId, index: idx);
                    final selected = idx == _selectedSuggestion;
                    return ListTile(
                      key: Key('mention_option_${p.botId}'),
                      dense: true,
                      selected: selected,
                      leading: CircleAvatar(
                        radius: 12,
                        backgroundColor:
                            accent.backgroundFor(theme.brightness),
                        child: Text(
                          botInitials(p.name),
                          style: TextStyle(
                            fontSize: 10,
                            fontWeight: FontWeight.w700,
                            color: accent.primary,
                          ),
                        ),
                      ),
                      title: Text(p.name),
                      trailing: Text(
                        formatBotMention(p.name),
                        style: theme.textTheme.labelSmall?.copyWith(
                          color: scheme.onSurfaceVariant,
                          fontFamily: 'monospace',
                        ),
                      ),
                      onTap: () => _insertMention(p),
                    );
                  },
                ),
                  ),
                ),
              ),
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
                        onDeleted: () => setState(
                          () => _attachments.removeWhere((x) => x.id == f.id),
                        ),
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
                  key: const Key('room_attach_button'),
                  tooltip: 'Attach file or image',
                  onPressed: (_uploading || widget.disabled)
                      ? null
                      : _showAttachmentMenu,
                  icon: const Icon(Icons.add_circle_outline),
                ),
                Expanded(
                  child: TextField(
                    key: const Key('room_composer_text_field'),
                    controller: _textCtrl,
                    focusNode: _focusNode,
                    enabled: !widget.disabled,
                    minLines: 1,
                    maxLines: 5,
                    textInputAction: TextInputAction.newline,
                    decoration: InputDecoration(
                      hintText: isWide
                          ? 'Message room... type @ to mention a bot (Enter send, Shift+Enter newline)'
                          : 'Message room... (@ to mention)',
                      isDense: true,
                    ),
                  ),
                ),
                const SizedBox(width: 6),
                if (widget.isRunning)
                  IconButton.filled(
                    key: const Key('room_stop_button'),
                    tooltip: 'Stop room run (Esc)',
                    onPressed: widget.onStop,
                    style: IconButton.styleFrom(
                      backgroundColor: scheme.error,
                      foregroundColor: scheme.onError,
                    ),
                    icon: const Icon(Icons.stop),
                  )
                else
                  IconButton.filled(
                    key: const Key('room_send_button'),
                    tooltip: 'Send message',
                    onPressed: (_uploading || widget.disabled)
                        ? null
                        : _handleSend,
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
