import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';

import '../../../core/api/api_error.dart';
import '../../../core/auth/auth_state.dart';
import '../../../core/connectivity/connectivity_provider.dart';
import '../../../core/sse/sse_event.dart';
import '../data/chat_repository.dart';
import '../models/bot.dart';
import '../models/conversation.dart';
import '../models/file_record.dart';
import '../models/message.dart';
import '../models/provider_info.dart';
import '../../rooms/data/rooms_repository.dart';
import '../../rooms/models/room_models.dart';
import '../../rooms/state/rooms_controller.dart';
import '../models/tool_approval.dart';

const _uuid = Uuid();

/// Pure SSE state reducer used by [ChatController] and unit tests.
/// Handles re-attach replacement semantics (§15.4 #9), notices (§15.4 #10),
/// and ignores unknown events safely.
class SseApplyResult {
  const SseApplyResult({
    required this.messages,
    this.activeMessageId,
    this.latestNotice,
    this.finished = false,
  });

  final List<MessageModel> messages;
  final String? activeMessageId;
  final String? latestNotice;
  final bool finished;
}

SseApplyResult applySseEventToMessages({
  required List<MessageModel> messages,
  required SseEvent event,
  required String conversationId,
  required String userId,
  required String? currentPlaceholderId,
  required bool isReattach,
}) {
  final list = List<MessageModel>.from(messages);

  int findIndexById(String id) => list.indexWhere((m) => m.id == id);

  MessageModel makeAssistant(String id, {String? modelId, String? providerId, String? notice, int? seq}) {
    final now = DateTime.now();
    return MessageModel(
      id: id,
      conversationId: conversationId,
      userId: userId,
      role: 'assistant',
      content: '',
      status: 'streaming',
      modelId: modelId,
      providerId: providerId,
      notice: notice,
      seq: seq ?? (list.isEmpty ? 1 : list.last.seq + 1),
      createdAt: now,
      updatedAt: now,
    );
  }

  switch (event) {
    case SseMessageStartEvent():
      final existingIdx = findIndexById(event.messageId);
      if (existingIdx >= 0) {
        final existing = list[existingIdx];
        // On re-attach, reset content so replayed tokens replace instead of duplicating (§15.4 #9).
        list[existingIdx] = existing.copyWith(
          content: isReattach ? '' : existing.content,
          status: 'streaming',
          modelId: event.modelId ?? existing.modelId,
          providerId: event.providerId ?? existing.providerId,
          senderBotId: event.botId ?? existing.senderBotId,
          senderBotName: event.botName ?? existing.senderBotName,
          notice: event.notice ?? existing.notice,
          seq: event.seq ?? existing.seq,
          clearError: true,
        );
      } else if (currentPlaceholderId != null) {
        final phIdx = findIndexById(currentPlaceholderId);
        if (phIdx >= 0) {
          final ph = list[phIdx];
          list[phIdx] = ph.copyWith(
            id: event.messageId,
            content: isReattach ? '' : ph.content,
            status: 'streaming',
            modelId: event.modelId ?? ph.modelId,
            providerId: event.providerId ?? ph.providerId,
            notice: event.notice ?? ph.notice,
            seq: event.seq ?? ph.seq,
            clearError: true,
          );
        } else {
          list.add(makeAssistant(
            event.messageId,
            modelId: event.modelId,
            providerId: event.providerId,
            notice: event.notice,
            seq: event.seq,
          ));
        }
      } else {
        list.add(makeAssistant(
          event.messageId,
          modelId: event.modelId,
          providerId: event.providerId,
          notice: event.notice,
          seq: event.seq,
        ));
      }
      return SseApplyResult(
        messages: list,
        activeMessageId: event.messageId,
        latestNotice: event.notice,
      );

    case SseTokenEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final msg = list[idx];
        list[idx] = msg.copyWith(
          content: msg.content + event.delta,
          status: msg.status == 'awaiting_approval' ? 'awaiting_approval' : 'streaming',
        );
      } else {
        list.add(makeAssistant(event.messageId).copyWith(content: event.delta));
      }
      return SseApplyResult(messages: list, activeMessageId: event.messageId);

    case SseToolCallStartEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final msg = list[idx];
        final tools = List<ToolCallItem>.from(msg.toolCalls);
        final tcIdx = tools.indexWhere((t) => t.id == event.toolCallId);
        final newItem = ToolCallItem(
          id: event.toolCallId,
          name: event.name,
          arguments: event.arguments,
          status: 'running',
          startedAt: event.startedAt,
          botId: event.botId,
          botName: event.botName,
          delegationId: event.delegationId,
          targetBotId: event.targetBotId,
          targetBotName: event.targetBotName,
          mode: event.mode,
        );
        if (tcIdx >= 0) {
          tools[tcIdx] = newItem;
        } else {
          tools.add(newItem);
        }
        list[idx] = msg.copyWith(toolCalls: tools, status: 'streaming');
      }
      return SseApplyResult(messages: list, activeMessageId: event.messageId);

    case SseToolApprovalRequiredEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final msg = list[idx];
        final tools = List<ToolCallItem>.from(msg.toolCalls);
        final tcIdx = tools.indexWhere((t) => t.id == event.toolCallId);
        if (tcIdx >= 0) {
          tools[tcIdx] = tools[tcIdx].copyWith(
            status: 'awaiting_approval',
            approvalId: event.approvalId,
            expiresAt: event.expiresAt,
            arguments: event.arguments ?? tools[tcIdx].arguments,
          );
        } else {
          tools.add(ToolCallItem(
            id: event.toolCallId,
            name: event.name,
            arguments: event.arguments,
            status: 'awaiting_approval',
            approvalId: event.approvalId,
            expiresAt: event.expiresAt,
          ));
        }
        list[idx] = msg.copyWith(toolCalls: tools, status: 'awaiting_approval');
      }
      return SseApplyResult(messages: list, activeMessageId: event.messageId);

    case SseToolCallResultEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final msg = list[idx];
        final tools = List<ToolCallItem>.from(msg.toolCalls);
        final tcIdx = tools.indexWhere((t) => t.id == event.toolCallId);
        if (tcIdx >= 0) {
          tools[tcIdx] = tools[tcIdx].copyWith(
            status: event.status,
            output: event.output,
            error: event.error,
            truncated: event.truncated,
            outputFileId: event.outputFileId,
            durationMs: event.durationMs,
            finishedAt: event.finishedAt,
            botId: event.botId,
            botName: event.botName,
            delegationId: event.delegationId,
            targetBotId: event.targetBotId,
            targetBotName: event.targetBotName,
            mode: event.mode,
            delegationStatus: event.delegationStatus,
          );
        } else {
          tools.add(ToolCallItem(
            id: event.toolCallId,
            name: event.name,
            status: event.status,
            output: event.output,
            error: event.error,
            truncated: event.truncated,
            outputFileId: event.outputFileId,
            durationMs: event.durationMs,
            finishedAt: event.finishedAt,
            botId: event.botId,
            botName: event.botName,
            delegationId: event.delegationId,
            targetBotId: event.targetBotId,
            targetBotName: event.targetBotName,
            mode: event.mode,
            delegationStatus: event.delegationStatus,
          ));
        }
        list[idx] = msg.copyWith(toolCalls: tools, status: 'streaming');
      }
      return SseApplyResult(messages: list, activeMessageId: event.messageId);

    case SseNoticeEvent():
      final targetId = event.messageId ?? currentPlaceholderId;
      if (targetId != null) {
        final idx = findIndexById(targetId);
        if (idx >= 0) {
          final existing = list[idx].notice;
          final combined = (existing != null && existing.isNotEmpty)
              ? '$existing ${event.message}'
              : event.message;
          list[idx] = list[idx].copyWith(notice: combined);
        }
      }
      return SseApplyResult(
        messages: list,
        activeMessageId: currentPlaceholderId,
        latestNotice: event.message.isNotEmpty ? event.message : null,
      );

    case SseErrorEvent():
      final targetId = event.messageId ?? currentPlaceholderId;
      if (targetId != null) {
        final idx = findIndexById(targetId);
        if (idx >= 0) {
          list[idx] = list[idx].copyWith(
            status: 'error',
            error: event.message,
          );
        }
      }
      return SseApplyResult(
        messages: list,
        activeMessageId: targetId,
      );

    case SseMessageEndEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final finalStatus = switch (event.finishReason) {
          'stopped' => 'stopped',
          'error' => 'error',
          _ => 'complete',
        };
        list[idx] = list[idx].copyWith(
          status: finalStatus,
          usage: event.usage ?? list[idx].usage,
          notice: event.notice ?? list[idx].notice,
        );
      }
      return SseApplyResult(
        messages: list,
        activeMessageId: null,
        latestNotice: event.notice,
        finished: true,
      );

    case SseTurnStartEvent():
    case SseDelegationUpdateEvent():
    case SseRoomRunEndEvent():
    case SseWorkflowStartEvent():
    case SseWorkflowStepStartEvent():
    case SseWorkflowStepEndEvent():
    case SseTeamRoleUpdateEvent():
    case SseWorkspaceChangedEvent():
      // Handled by RoomsController, delegation, and workspace listeners.
      return SseApplyResult(
        messages: list,
        activeMessageId: currentPlaceholderId,
      );

    case SseUnknownEvent():
      // Safely ignore unknown SSE events (§15.4 #10).
      return SseApplyResult(
        messages: list,
        activeMessageId: currentPlaceholderId,
      );
  }
}

class ChatState {
  const ChatState({
    this.bots = const [],
    this.providers = const [],
    this.modelsByProvider = const {},
    this.conversations = const [],
    this.selectedConversationId,
    this.selectedBotId,
    this.messages = const [],
    this.pendingApprovals = const [],
    this.delegationsById = const {},
    this.resolvingApprovalIds = const {},
    this.searchQuery = '',
    this.isLoadingInitial = false,
    this.isLoadingMessages = false,
    this.isStreaming = false,
    this.activeMessageId,
    this.stopRequested = false,
    this.error,
    this.notice,
    this.noticeSeq = 0,
  });

  final List<BotModel> bots;
  final List<ProviderSummary> providers;
  final Map<String, List<ModelInfo>> modelsByProvider;
  final List<ConversationModel> conversations;
  final String? selectedConversationId;
  final String? selectedBotId;
  final List<MessageModel> messages;
  final List<ToolApprovalModel> pendingApprovals;
  final Map<String, DelegationRecordModel> delegationsById;
  final Set<String> resolvingApprovalIds;
  final String searchQuery;
  final bool isLoadingInitial;
  final bool isLoadingMessages;
  final bool isStreaming;
  final String? activeMessageId;
  final bool stopRequested;
  final String? error;
  final String? notice;
  final int noticeSeq;

  ConversationModel? get selectedConversation {
    if (selectedConversationId == null) return null;
    for (final c in conversations) {
      if (c.id == selectedConversationId) return c;
    }
    return null;
  }

  BotModel? get activeBot {
    final targetId = selectedConversation?.botId ?? selectedBotId;
    if (targetId != null) {
      for (final b in bots) {
        if (b.id == targetId) return b;
      }
    }
    if (bots.isEmpty) return null;
    return bots.firstWhere((b) => b.isDefault, orElse: () => bots.first);
  }

  ChatState copyWith({
    List<BotModel>? bots,
    List<ProviderSummary>? providers,
    Map<String, List<ModelInfo>>? modelsByProvider,
    List<ConversationModel>? conversations,
    String? selectedConversationId,
    bool clearSelectedConversation = false,
    String? selectedBotId,
    List<MessageModel>? messages,
    List<ToolApprovalModel>? pendingApprovals,
    Map<String, DelegationRecordModel>? delegationsById,
    Set<String>? resolvingApprovalIds,
    String? searchQuery,
    bool? isLoadingInitial,
    bool? isLoadingMessages,
    bool? isStreaming,
    String? activeMessageId,
    bool clearActiveMessageId = false,
    bool? stopRequested,
    String? error,
    bool clearError = false,
    String? notice,
    bool clearNotice = false,
    int? noticeSeq,
  }) {
    return ChatState(
      bots: bots ?? this.bots,
      providers: providers ?? this.providers,
      modelsByProvider: modelsByProvider ?? this.modelsByProvider,
      conversations: conversations ?? this.conversations,
      selectedConversationId: clearSelectedConversation
          ? null
          : (selectedConversationId ?? this.selectedConversationId),
      selectedBotId: selectedBotId ?? this.selectedBotId,
      messages: messages ?? this.messages,
      pendingApprovals: pendingApprovals ?? this.pendingApprovals,
      delegationsById: delegationsById ?? this.delegationsById,
      resolvingApprovalIds: resolvingApprovalIds ?? this.resolvingApprovalIds,
      searchQuery: searchQuery ?? this.searchQuery,
      isLoadingInitial: isLoadingInitial ?? this.isLoadingInitial,
      isLoadingMessages: isLoadingMessages ?? this.isLoadingMessages,
      isStreaming: isStreaming ?? this.isStreaming,
      activeMessageId:
          clearActiveMessageId ? null : (activeMessageId ?? this.activeMessageId),
      stopRequested: stopRequested ?? this.stopRequested,
      error: clearError ? null : (error ?? this.error),
      notice: clearNotice ? null : (notice ?? this.notice),
      noticeSeq: noticeSeq ?? this.noticeSeq,
    );
  }
}

class ChatController extends Notifier<ChatState> {
  CancelToken? _streamCancel;
  String? _streamingConversationId;
  bool _stopFiredForActive = false;

  @override
  ChatState build() {
    ref.watch(sessionEpochProvider);
    ref.onDispose(() {
      _streamCancel?.cancel('disposed');
    });
    final auth = ref.read(authControllerProvider);
    if (auth.phase == AuthPhase.authenticated && !auth.mustChangePassword) {
      Future.microtask(loadInitial);
    }
    return const ChatState();
  }

  ChatRepository get _repo => ref.read(chatRepositoryProvider);

  void _emitNotice(String message) {
    state = state.copyWith(notice: message, noticeSeq: state.noticeSeq + 1);
  }

  void clearError() => state = state.copyWith(clearError: true);

  Future<void> loadInitial() async {
    state = state.copyWith(isLoadingInitial: true, clearError: true);
    try {
      final results = await Future.wait([
        _repo.listBots(),
        _repo.listProviders(),
        _repo.listConversations(),
        _repo.listApprovals(status: 'pending'),
      ]);
      final bots = results[0] as List<BotModel>;
      final providers = results[1] as List<ProviderSummary>;
      final conversations = results[2] as List<ConversationModel>;
      final approvals = results[3] as List<ToolApprovalModel>;

      final defaultBot = bots.isEmpty
          ? null
          : bots.firstWhere((b) => b.isDefault, orElse: () => bots.first);

      final keepId = state.selectedConversationId;
      final selectedId = (keepId != null && conversations.any((c) => c.id == keepId))
          ? keepId
          : (conversations.isNotEmpty ? conversations.first.id : null);

      state = state.copyWith(
        bots: bots,
        providers: providers,
        conversations: conversations,
        pendingApprovals: approvals,
        selectedBotId: state.selectedBotId ?? defaultBot?.id,
        selectedConversationId: selectedId,
        isLoadingInitial: false,
      );
      ref.read(connectivityStateProvider.notifier).markOnline();

      if (selectedId != null) {
        await selectConversation(selectedId);
      }
    } on ApiException catch (e) {
      state = state.copyWith(isLoadingInitial: false, error: e.message);
      if (e.isNetworkError) {
        ref.read(connectivityStateProvider.notifier).markOffline();
      }
    }
  }

  Future<void> refreshCatalog() async {
    try {
      final results = await Future.wait([
        _repo.listBots(),
        _repo.listProviders(),
        _repo.listConversations(query: state.searchQuery),
      ]);
      final bots = results[0] as List<BotModel>;
      final providers = results[1] as List<ProviderSummary>;
      final conversations = results[2] as List<ConversationModel>;
      final selectedBotId =
          bots.any((b) => b.id == state.selectedBotId)
              ? state.selectedBotId
              : (bots.firstWhere(
                    (b) => b.isDefault,
                    orElse: () => bots.isNotEmpty
                        ? bots.first
                        : const BotModel(
                            id: '',
                            userId: '',
                            name: '',
                            systemPrompt: '',
                          ),
                  ).id);
      state = state.copyWith(
        bots: bots,
        providers: providers,
        conversations: conversations,
        selectedBotId: (selectedBotId == null || selectedBotId.isEmpty) ? null : selectedBotId,
      );
    } catch (_) {
      // Best-effort catalog refresh.
    }
  }

  Future<void> refreshConversations({String? query}) async {
    final q = query ?? state.searchQuery;
    state = state.copyWith(searchQuery: q);
    try {
      final convs = await _repo.listConversations(query: q);
      state = state.copyWith(conversations: convs);
    } on ApiException catch (e) {
      state = state.copyWith(error: e.message);
    }
  }

  Future<void> loadModelsForProvider(String providerId) async {
    if (state.modelsByProvider.containsKey(providerId)) return;
    try {
      final models = await _repo.listProviderModels(providerId);
      state = state.copyWith(
        modelsByProvider: {...state.modelsByProvider, providerId: models},
      );
    } on ApiException catch (e) {
      _emitNotice('Could not load models: ${e.message}');
    }
  }

  void setSelectedBot(String botId) {
    state = state.copyWith(selectedBotId: botId);
  }

  Future<ConversationModel?> createNewConversation({String? botId}) async {
    final chosenBotId = botId ?? state.activeBot?.id;
    if (chosenBotId == null) {
      _emitNotice('Create a bot before starting a conversation.');
      return null;
    }
    try {
      final conv = await _repo.createConversation(botId: chosenBotId);
      _cancelLocalStream();
      state = state.copyWith(
        conversations: [conv, ...state.conversations],
        selectedConversationId: conv.id,
        selectedBotId: chosenBotId,
        messages: const [],
        delegationsById: const {},
        isStreaming: false,
        clearActiveMessageId: true,
        stopRequested: false,
        clearError: true,
      );
      return conv;
    } on ApiException catch (e) {
      state = state.copyWith(error: e.message);
      return null;
    }
  }

  Future<void> renameConversation(String conversationId, String newTitle) async {
    final trimmed = newTitle.trim();
    if (trimmed.isEmpty) return;
    try {
      final updated =
          await _repo.updateConversation(conversationId, title: trimmed);
      state = state.copyWith(
        conversations: state.conversations
            .map((c) => c.id == conversationId ? updated : c)
            .toList(),
      );
    } on ApiException catch (e) {
      state = state.copyWith(error: e.message);
    }
  }

  Future<void> deleteConversation(String conversationId) async {
    try {
      await _repo.deleteConversation(conversationId);
      if (state.selectedConversationId == conversationId) {
        _cancelLocalStream();
      }
      final remaining =
          state.conversations.where((c) => c.id != conversationId).toList();
      final nextSelected = state.selectedConversationId == conversationId
          ? (remaining.isNotEmpty ? remaining.first.id : null)
          : state.selectedConversationId;
      state = state.copyWith(
        conversations: remaining,
        selectedConversationId: nextSelected,
        clearSelectedConversation: nextSelected == null,
        messages: state.selectedConversationId == conversationId
            ? const []
            : state.messages,
        isStreaming: state.selectedConversationId == conversationId
            ? false
            : state.isStreaming,
      );
      if (nextSelected != null && nextSelected != state.selectedConversationId) {
        await selectConversation(nextSelected);
      } else if (nextSelected != null && state.messages.isEmpty) {
        await selectConversation(nextSelected);
      }
    } on ApiException catch (e) {
      state = state.copyWith(error: e.message);
    }
  }

  Future<void> updateModelOverride({
    required String conversationId,
    required String? providerId,
    required String? modelId,
  }) async {
    try {
      final updated = await _repo.updateConversation(
        conversationId,
        updateOverrides: true,
        providerIdOverride: providerId,
        modelIdOverride: modelId,
      );
      state = state.copyWith(
        conversations: state.conversations
            .map((c) => c.id == conversationId ? updated : c)
            .toList(),
      );
      _emitNotice(
        updated.hasOverride
            ? 'Model override updated for this chat.'
            : 'Using bot default model.',
      );
    } on ApiException catch (e) {
      state = state.copyWith(error: e.message);
    }
  }

  /// Opens a conversation, reloads persisted messages + tool_calls + pending approvals,
  /// and re-attaches to any active SSE stream (§15.4 #9, #11).
  Future<void> selectConversation(String conversationId) async {
    _cancelLocalStream();
    state = state.copyWith(
      selectedConversationId: conversationId,
      isLoadingMessages: true,
      isStreaming: false,
      clearActiveMessageId: true,
      stopRequested: false,
      clearError: true,
    );

    await _reloadMessagesAndApprovals(conversationId, attachIfActive: true);
  }

  /// Called on app resume/foreground to re-sync tool calls, approvals, and any live stream.
  Future<void> reattachActiveConversation() async {
    final convId = state.selectedConversationId;
    if (convId == null || state.isStreaming) return;
    await _reloadMessagesAndApprovals(convId, attachIfActive: true);
  }

  Future<void> _reloadMessagesAndApprovals(
    String conversationId, {
    required bool attachIfActive,
  }) async {
    try {
      final results = await Future.wait([
        _repo.listMessages(conversationId),
        _repo.listApprovals(status: 'pending'),
      ]);
      final messages = results[0] as List<MessageModel>;
      final approvals = results[1] as List<ToolApprovalModel>;
      final delegationsById = <String, DelegationRecordModel>{};
      try {
        final delegations = await ref
            .read(roomsRepositoryProvider)
            .listConversationDelegations(conversationId);
        for (final d in delegations) {
          if (d.id.isNotEmpty) delegationsById[d.id] = d;
        }
      } catch (_) {
        // Older servers or empty chats safely keep delegation map empty.
      }

      if (state.selectedConversationId != conversationId) return;

      state = state.copyWith(
        messages: messages,
        pendingApprovals: approvals,
        delegationsById: delegationsById,
        isLoadingMessages: false,
      );

      if (attachIfActive && messages.isNotEmpty) {
        final lastAssistant = messages.reversed.firstWhere(
          (m) => m.isAssistant,
          orElse: () => messages.last,
        );
        if (lastAssistant.isAssistant && lastAssistant.isStreaming) {
          await _attachToStream(conversationId, lastAssistant.id);
        }
      }
    } on ApiException catch (e) {
      if (state.selectedConversationId != conversationId) return;
      state = state.copyWith(isLoadingMessages: false, error: e.message);
      if (e.isNetworkError) {
        ref.read(connectivityStateProvider.notifier).markOffline();
      }
    }
  }

  Future<void> _attachToStream(String conversationId, String assistantId) async {
    final cancelToken = CancelToken();
    _streamCancel = cancelToken;
    _streamingConversationId = conversationId;
    _stopFiredForActive = false;
    final userId = ref.read(authControllerProvider).user?.id ?? '';

    ref.read(connectivityStateProvider.notifier).markReconnecting();
    state = state.copyWith(
      isStreaming: true,
      activeMessageId: assistantId,
      stopRequested: false,
    );

    try {
      String? activeId = assistantId;
      await for (final event in _repo.attachStream(
        conversationId: conversationId,
        cancelToken: cancelToken,
      )) {
        if (state.selectedConversationId != conversationId) break;
        ref.read(connectivityStateProvider.notifier).markRecovered();

        final applied = applySseEventToMessages(
          messages: state.messages,
          event: event,
          conversationId: conversationId,
          userId: userId,
          currentPlaceholderId: activeId,
          isReattach: true,
        );
        activeId = applied.activeMessageId ?? activeId;
        state = state.copyWith(
          messages: applied.messages,
          activeMessageId: applied.activeMessageId,
          clearActiveMessageId: applied.finished,
        );
        if (applied.latestNotice != null && applied.latestNotice!.isNotEmpty) {
          _emitNotice(applied.latestNotice!);
        }
        if (event is SseMessageStartEvent &&
            state.stopRequested &&
            !_stopFiredForActive) {
          _fireStopEndpoint(conversationId, event.messageId);
        }
        if (event is SseToolApprovalRequiredEvent) {
          unawaited(_refreshPendingApprovals());
        }
        if (event is SseDelegationUpdateEvent) {
          _handleDelegationUpdate(event);
        }
        if (event is SseWorkspaceChangedEvent) {
          unawaited(_handleWorkspaceChanged(event));
        }
        if (applied.finished) break;
      }
    } on ApiException catch (e) {
      if (e.isNetworkError) {
        ref.read(connectivityStateProvider.notifier).markOffline();
      }
      _emitNotice('Stream disconnected: ${e.message}');
    } finally {
      if (_streamCancel == cancelToken) {
        _streamCancel = null;
        _streamingConversationId = null;
        state = state.copyWith(isStreaming: false, clearActiveMessageId: true);
        unawaited(_reloadMessagesAndApprovals(conversationId, attachIfActive: false));
      }
    }
  }

  Future<void> sendMessage({
    required String content,
    List<FileRecordModel> attachments = const [],
  }) async {
    final trimmed = content.trim();
    if (trimmed.isEmpty && attachments.isEmpty) return;

    String? convId = state.selectedConversationId;
    if (convId == null) {
      final created = await createNewConversation();
      if (created == null) return;
      convId = created.id;
    }

    _cancelLocalStream();

    final userId = ref.read(authControllerProvider).user?.id ?? '';
    final now = DateTime.now();
    final tempUserId = 'local-user-${_uuid.v4()}';
    final tempAssistantId = 'local-assistant-${_uuid.v4()}';
    final nextSeq = state.messages.isEmpty ? 1 : state.messages.last.seq + 1;

    final userMsg = MessageModel(
      id: tempUserId,
      conversationId: convId,
      userId: userId,
      role: 'user',
      content: trimmed,
      status: 'complete',
      seq: nextSeq,
      files: attachments,
      createdAt: now,
      updatedAt: now,
    );
    final assistantPlaceholder = MessageModel(
      id: tempAssistantId,
      conversationId: convId,
      userId: userId,
      role: 'assistant',
      content: '',
      status: 'pending',
      seq: nextSeq + 1,
      createdAt: now,
      updatedAt: now,
    );

    final cancelToken = CancelToken();
    _streamCancel = cancelToken;
    _streamingConversationId = convId;
    _stopFiredForActive = false;

    state = state.copyWith(
      messages: [...state.messages, userMsg, assistantPlaceholder],
      isStreaming: true,
      activeMessageId: null, // Not yet assigned by server until message_start
      stopRequested: false,
      clearError: true,
    );

    var currentPlaceholderId = tempAssistantId;
    String? serverMessageId;

    try {
      await for (final event in _repo.sendMessageStream(
        conversationId: convId,
        content: trimmed,
        fileIds: attachments.map((f) => f.id).toList(),
        cancelToken: cancelToken,
      )) {
        if (state.selectedConversationId != convId) break;
        ref.read(connectivityStateProvider.notifier).markOnline();

        if (event is SseMessageStartEvent) {
          serverMessageId = event.messageId;
        }

        final applied = applySseEventToMessages(
          messages: state.messages,
          event: event,
          conversationId: convId,
          userId: userId,
          currentPlaceholderId: currentPlaceholderId,
          isReattach: false,
        );
        if (event is SseMessageStartEvent) {
          currentPlaceholderId = event.messageId;
        }

        state = state.copyWith(
          messages: applied.messages,
          activeMessageId: serverMessageId,
          clearActiveMessageId: applied.finished,
        );

        if (applied.latestNotice != null && applied.latestNotice!.isNotEmpty) {
          _emitNotice(applied.latestNotice!);
        }

        // §15.4 #12: If Stop was clicked before message_start, fire stop immediately now.
        if (event is SseMessageStartEvent &&
            state.stopRequested &&
            !_stopFiredForActive) {
          _fireStopEndpoint(convId, event.messageId);
        }

        if (event is SseToolApprovalRequiredEvent) {
          unawaited(_refreshPendingApprovals());
        }
        if (event is SseDelegationUpdateEvent) {
          _handleDelegationUpdate(event);
        }
        if (event is SseWorkspaceChangedEvent) {
          unawaited(_handleWorkspaceChanged(event));
        }

        if (applied.finished) break;
      }
    } on ApiException catch (e) {
      if (e.isNetworkError) {
        ref.read(connectivityStateProvider.notifier).markOffline();
      }
      final updated = state.messages.map((m) {
        if (m.id == currentPlaceholderId) {
          return m.copyWith(status: 'error', error: e.message);
        }
        return m;
      }).toList();
      state = state.copyWith(messages: updated, error: e.message);
    } finally {
      if (_streamCancel == cancelToken) {
        _streamCancel = null;
        _streamingConversationId = null;
        state = state.copyWith(
          isStreaming: false,
          clearActiveMessageId: true,
          stopRequested: false,
        );
        unawaited(refreshConversations());
        unawaited(_refreshPendingApprovals());
      }
    }
  }

  /// §15.4 #12: Stop generation cleanly, even when clicked before message_start arrives.
  Future<void> stopGeneration() async {
    final convId = _streamingConversationId ?? state.selectedConversationId;
    if (convId == null || !state.isStreaming) return;

    state = state.copyWith(stopRequested: true);
    final msgId = state.activeMessageId;
    if (msgId != null && !msgId.startsWith('local-')) {
      _fireStopEndpoint(convId, msgId);
      _streamCancel?.cancel('stopped_by_user');
    } else {
      // No message_id yet: cancel the connecting HTTP request; if message_start slips in,
      // the loop checks state.stopRequested and fires POST .../stop immediately.
      _streamCancel?.cancel('stopped_before_start');
      state = state.copyWith(
        isStreaming: false,
        clearActiveMessageId: true,
        messages: state.messages.map((m) {
          if (m.isAssistant && m.isStreaming) {
            return m.copyWith(status: 'stopped');
          }
          return m;
        }).toList(),
      );
    }
  }

  void _fireStopEndpoint(String convId, String messageId) {
    if (_stopFiredForActive) return;
    _stopFiredForActive = true;
    unawaited(_repo.stopGeneration(conversationId: convId, messageId: messageId).catchError((_) {}));
  }

  void _cancelLocalStream() {
    _streamCancel?.cancel('conversation_changed');
    _streamCancel = null;
    _streamingConversationId = null;
  }

  Future<void> _handleWorkspaceChanged(SseWorkspaceChangedEvent event) async {
    if (event.entity == 'bot') {
      await refreshCatalog();
    }
    try {
      await ref
          .read(roomsControllerProvider.notifier)
          .handleWorkspaceChanged(event, refreshChatCatalog: false);
    } catch (_) {
      // Rooms controller may not be active in isolated unit tests.
    }
  }

  void _handleDelegationUpdate(SseDelegationUpdateEvent event) {
    final next = Map<String, DelegationRecordModel>.from(state.delegationsById);
    final existing = next[event.delegationId];
    if (existing != null) {
      next[event.delegationId] = existing.copyWith(
        callerBotId: event.callerBotId,
        targetBotId: event.targetBotId,
        targetBotName: event.targetBotName,
        targetConversationId: event.targetConversationId,
        mode: event.mode,
        status: event.status,
        responseText: event.responseText,
        error: event.error,
        durationMs: event.durationMs,
      );
    } else {
      next[event.delegationId] = DelegationRecordModel(
        id: event.delegationId,
        parentConversationId: state.selectedConversationId,
        parentMessageId: event.messageId,
        callerBotId: event.callerBotId,
        targetBotId: event.targetBotId,
        targetBotName: event.targetBotName,
        targetConversationId: event.targetConversationId,
        mode: event.mode ?? 'sync',
        status: event.status,
        responseText: event.responseText,
        error: event.error,
        durationMs: event.durationMs,
        createdAt: DateTime.now(),
      );
    }
    state = state.copyWith(delegationsById: next);
  }

  Future<void> _refreshPendingApprovals() async {
    try {
      final pending = await _repo.listApprovals(status: 'pending');
      state = state.copyWith(pendingApprovals: pending);
    } catch (_) {
      // Best-effort refresh.
    }
  }

  Future<void> resolveApproval({
    required String approvalId,
    required bool approve,
  }) async {
    if (state.resolvingApprovalIds.contains(approvalId)) return;
    state = state.copyWith(
      resolvingApprovalIds: {...state.resolvingApprovalIds, approvalId},
    );
    try {
      final resolved = approve
          ? await _repo.approveToolCall(approvalId)
          : await _repo.denyToolCall(approvalId);
      final updatedMessages = state.messages.map((msg) {
        final nextTools = msg.toolCalls.map((tc) {
          if (tc.approvalId == approvalId) {
            return tc.copyWith(
              status: resolved.status == 'approved' ? 'running' : resolved.status,
            );
          }
          return tc;
        }).toList();
        return msg.copyWith(toolCalls: nextTools);
      }).toList();
      final remainingPending =
          state.pendingApprovals.where((a) => a.id != approvalId).toList();
      state = state.copyWith(
        messages: updatedMessages,
        pendingApprovals: remainingPending,
      );
    } on ApiException catch (e) {
      // Handle already-decided or expired approvals cleanly (409 / 404).
      _emitNotice(e.message);
      await _refreshPendingApprovals();
    } finally {
      final next = Set<String>.from(state.resolvingApprovalIds)..remove(approvalId);
      state = state.copyWith(resolvingApprovalIds: next);
    }
  }
}

final chatControllerProvider =
    NotifierProvider<ChatController, ChatState>(ChatController.new);
