import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';

import '../../../core/api/api_error.dart';
import '../../../core/auth/auth_state.dart';
import '../../../core/connectivity/connectivity_provider.dart';
import '../../../core/sse/sse_event.dart';
import '../../bots/data/bots_repository.dart';
import '../../chat/data/chat_repository.dart';
import '../../chat/models/bot.dart';
import '../../chat/models/file_record.dart';
import '../../chat/models/message.dart';
import '../../chat/models/tool_approval.dart';
import '../data/rooms_repository.dart';
import '../models/room_models.dart';

const _uuid = Uuid();

class RoomSseApplyResult {
  const RoomSseApplyResult({
    required this.messages,
    required this.delegationsById,
    this.activeMessageId,
    this.activeTurn,
    this.clearActiveTurn = false,
    this.lastRunSeq,
    this.latestNotice,
    this.runEndStatus,
    this.runTurnsExecuted,
    this.finished = false,
    this.skippedDuplicate = false,
  });

  final List<MessageModel> messages;
  final Map<String, DelegationRecordModel> delegationsById;
  final String? activeMessageId;
  final ActiveTurnInfo? activeTurn;
  final bool clearActiveTurn;
  final int? lastRunSeq;
  final String? latestNotice;
  final RoomRunEndStatus? runEndStatus;
  final int? runTurnsExecuted;
  final bool finished;
  final bool skippedDuplicate;
}

/// Pure SSE state reducer for multi-bot group rooms (§16.3, §16.4).
/// Tracks a monotonic per-room-run [lastRunSeq] across all bot turns and
/// deduplicates replayed frames on re-attach.
RoomSseApplyResult applyRoomSseEvent({
  required List<MessageModel> messages,
  required Map<String, DelegationRecordModel> delegationsById,
  required SseEvent event,
  required String roomId,
  required String userId,
  required String? activeMessageId,
  required ActiveTurnInfo? activeTurn,
  required int lastRunSeq,
  required bool isReattach,
}) {
  // Deduplicate replayed events using the monotonic per-room-run seq (§16.4 #10).
  if (isReattach && event.seq != null && event.seq! <= lastRunSeq) {
    return RoomSseApplyResult(
      messages: messages,
      delegationsById: delegationsById,
      activeMessageId: activeMessageId,
      activeTurn: activeTurn,
      lastRunSeq: lastRunSeq,
      skippedDuplicate: true,
    );
  }

  final nextSeq = (event.seq != null && event.seq! > lastRunSeq)
      ? event.seq!
      : lastRunSeq;
  final list = List<MessageModel>.from(messages);
  final delegations = Map<String, DelegationRecordModel>.from(delegationsById);

  int findIndexById(String id) => list.indexWhere((m) => m.id == id);

  MessageModel makeAssistant(
    String id, {
    String? botId,
    String? botName,
    String? modelId,
    String? providerId,
    String? notice,
    int? seq,
  }) {
    final now = DateTime.now();
    return MessageModel(
      id: id,
      conversationId: roomId,
      userId: userId,
      role: 'assistant',
      content: '',
      status: 'streaming',
      senderBotId: botId ?? activeTurn?.botId,
      senderBotName: botName ?? activeTurn?.botName,
      modelId: modelId,
      providerId: providerId,
      notice: notice,
      seq: seq ?? (list.isEmpty ? 1 : list.last.seq + 1),
      createdAt: now,
      updatedAt: now,
    );
  }

  switch (event) {
    case SseTurnStartEvent():
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: ActiveTurnInfo(
          botId: event.botId,
          botName: event.botName,
          avatarIcon: event.avatarIcon,
          turnIndex: event.turnIndex,
          maxTurns: event.maxTurns,
        ),
        lastRunSeq: nextSeq,
      );

    case SseMessageStartEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final existing = list[idx];
        list[idx] = existing.copyWith(
          content: isReattach && event.seq == null ? '' : existing.content,
          status: 'streaming',
          senderBotId: event.botId ?? existing.senderBotId ?? activeTurn?.botId,
          senderBotName:
              event.botName ?? existing.senderBotName ?? activeTurn?.botName,
          modelId: event.modelId ?? existing.modelId,
          providerId: event.providerId ?? existing.providerId,
          notice: event.notice ?? existing.notice,
          seq: event.seq ?? existing.seq,
          clearError: true,
        );
      } else {
        list.add(makeAssistant(
          event.messageId,
          botId: event.botId,
          botName: event.botName,
          modelId: event.modelId,
          providerId: event.providerId,
          notice: event.notice,
          seq: event.seq,
        ));
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: event.messageId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
        latestNotice: event.notice,
      );

    case SseTokenEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final msg = list[idx];
        list[idx] = msg.copyWith(
          content: msg.content + event.delta,
          status: msg.status == 'awaiting_approval'
              ? 'awaiting_approval'
              : 'streaming',
          senderBotId: msg.senderBotId ?? event.botId ?? activeTurn?.botId,
          senderBotName:
              msg.senderBotName ?? event.botName ?? activeTurn?.botName,
        );
      } else {
        list.add(
          makeAssistant(
            event.messageId,
            botId: event.botId,
            botName: event.botName,
          ).copyWith(content: event.delta),
        );
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: event.messageId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
      );

    case SseToolCallStartEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final msg = list[idx];
        final tools = List<ToolCallItem>.from(msg.toolCalls);
        final tcIdx = tools.indexWhere((t) => t.id == event.toolCallId);
        final item = ToolCallItem(
          id: event.toolCallId,
          name: event.name,
          arguments: event.arguments,
          status: 'running',
          startedAt: event.startedAt,
          botId: event.botId ?? msg.senderBotId ?? activeTurn?.botId,
          botName: event.botName ?? msg.senderBotName ?? activeTurn?.botName,
          delegationId: event.delegationId,
          targetBotId: event.targetBotId,
          targetBotName: event.targetBotName,
          mode: event.mode,
        );
        if (tcIdx >= 0) {
          tools[tcIdx] = item;
        } else {
          tools.add(item);
        }
        list[idx] = msg.copyWith(toolCalls: tools, status: 'streaming');
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: event.messageId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
      );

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
            botId: event.botId ?? tools[tcIdx].botId,
            botName: event.botName ?? tools[tcIdx].botName,
          );
        } else {
          tools.add(ToolCallItem(
            id: event.toolCallId,
            name: event.name,
            arguments: event.arguments,
            status: 'awaiting_approval',
            approvalId: event.approvalId,
            expiresAt: event.expiresAt,
            botId: event.botId ?? msg.senderBotId ?? activeTurn?.botId,
            botName: event.botName ?? msg.senderBotName ?? activeTurn?.botName,
          ));
        }
        list[idx] = msg.copyWith(toolCalls: tools, status: 'awaiting_approval');
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: event.messageId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
      );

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
            botId: event.botId ?? tools[tcIdx].botId,
            botName: event.botName ?? tools[tcIdx].botName,
            delegationId: event.delegationId ?? tools[tcIdx].delegationId,
            targetBotId: event.targetBotId ?? tools[tcIdx].targetBotId,
            targetBotName: event.targetBotName ?? tools[tcIdx].targetBotName,
            mode: event.mode ?? tools[tcIdx].mode,
            delegationStatus:
                event.delegationStatus ?? tools[tcIdx].delegationStatus,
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
            botId: event.botId ?? msg.senderBotId ?? activeTurn?.botId,
            botName: event.botName ?? msg.senderBotName ?? activeTurn?.botName,
            delegationId: event.delegationId,
            targetBotId: event.targetBotId,
            targetBotName: event.targetBotName,
            mode: event.mode,
            delegationStatus: event.delegationStatus,
          ));
        }
        list[idx] = msg.copyWith(toolCalls: tools, status: 'streaming');
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: event.messageId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
      );

    case SseDelegationUpdateEvent():
      final existing = delegations[event.delegationId];
      if (existing != null) {
        delegations[event.delegationId] = existing.copyWith(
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
        delegations[event.delegationId] = DelegationRecordModel(
          id: event.delegationId,
          parentConversationId: roomId,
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
      // Also mirror live delegation status onto the matching tool call card.
      for (var i = 0; i < list.length; i++) {
        final msg = list[i];
        final tcIdx = msg.toolCalls.indexWhere(
          (t) =>
              t.delegationId == event.delegationId ||
              (event.toolCallId != null && t.id == event.toolCallId),
        );
        if (tcIdx >= 0) {
          final nextTools = List<ToolCallItem>.from(msg.toolCalls);
          nextTools[tcIdx] = nextTools[tcIdx].copyWith(
            delegationId: event.delegationId,
            delegationStatus: event.status,
            targetBotId: event.targetBotId,
            targetBotName: event.targetBotName,
            mode: event.mode,
            durationMs: event.durationMs,
          );
          list[i] = msg.copyWith(toolCalls: nextTools);
          break;
        }
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
      );

    case SseNoticeEvent():
      final targetId = event.messageId ?? activeMessageId;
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
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
        latestNotice: event.message.isNotEmpty ? event.message : null,
      );

    case SseErrorEvent():
      final targetId = event.messageId ?? activeMessageId;
      if (targetId != null) {
        final idx = findIndexById(targetId);
        if (idx >= 0) {
          list[idx] = list[idx].copyWith(
            status: 'error',
            error: event.message,
          );
        }
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: targetId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
        latestNotice: event.message,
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
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: null,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
        latestNotice: event.notice,
      );

    case SseRoomRunEndEvent():
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: null,
        clearActiveTurn: true,
        lastRunSeq: nextSeq,
        runEndStatus: event.status,
        runTurnsExecuted: event.turnsExecuted,
        finished: true,
      );

    case SseUnknownEvent():
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        lastRunSeq: nextSeq,
      );
  }
}

class RoomsState {
  const RoomsState({
    this.rooms = const [],
    this.bots = const [],
    this.selectedRoomId,
    this.messages = const [],
    this.delegationsById = const {},
    this.pendingApprovals = const [],
    this.resolvingApprovalIds = const {},
    this.isLoadingRooms = false,
    this.isLoadingMessages = false,
    this.isRunning = false,
    this.isStopping = false,
    this.activeMessageId,
    this.activeTurn,
    this.lastRunSeq = 0,
    this.lastRunEndStatus,
    this.lastRunTurnsExecuted,
    this.activeRunConflict = false,
    this.needsMoreParticipants = false,
    this.error,
    this.notice,
    this.noticeSeq = 0,
  });

  final List<RoomModel> rooms;
  final List<BotModel> bots;
  final String? selectedRoomId;
  final List<MessageModel> messages;
  final Map<String, DelegationRecordModel> delegationsById;
  final List<ToolApprovalModel> pendingApprovals;
  final Set<String> resolvingApprovalIds;
  final bool isLoadingRooms;
  final bool isLoadingMessages;
  final bool isRunning;
  final bool isStopping;
  final String? activeMessageId;
  final ActiveTurnInfo? activeTurn;
  final int lastRunSeq;
  final RoomRunEndStatus? lastRunEndStatus;
  final int? lastRunTurnsExecuted;
  /// True after a 409 Conflict ("Room run already in progress").
  final bool activeRunConflict;
  /// True after a 400 error because bot deletion left <2 participants.
  final bool needsMoreParticipants;
  final String? error;
  final String? notice;
  final int noticeSeq;

  Map<String, BotModel> get botMap => {for (final b in bots) b.id: b};

  RoomModel? get selectedRoom {
    if (selectedRoomId == null) return null;
    for (final r in rooms) {
      if (r.id == selectedRoomId) return r;
    }
    return null;
  }

  List<ToolApprovalModel> get roomPendingApprovals {
    final rid = selectedRoomId;
    if (rid == null) return const [];
    return pendingApprovals
        .where((a) => a.isPending && a.conversationId == rid)
        .toList();
  }

  RoomsState copyWith({
    List<RoomModel>? rooms,
    List<BotModel>? bots,
    String? selectedRoomId,
    bool clearSelectedRoom = false,
    List<MessageModel>? messages,
    Map<String, DelegationRecordModel>? delegationsById,
    List<ToolApprovalModel>? pendingApprovals,
    Set<String>? resolvingApprovalIds,
    bool? isLoadingRooms,
    bool? isLoadingMessages,
    bool? isRunning,
    bool? isStopping,
    String? activeMessageId,
    bool clearActiveMessageId = false,
    ActiveTurnInfo? activeTurn,
    bool clearActiveTurn = false,
    int? lastRunSeq,
    RoomRunEndStatus? lastRunEndStatus,
    bool clearRunEndStatus = false,
    int? lastRunTurnsExecuted,
    bool? activeRunConflict,
    bool? needsMoreParticipants,
    String? error,
    bool clearError = false,
    String? notice,
    int? noticeSeq,
  }) {
    return RoomsState(
      rooms: rooms ?? this.rooms,
      bots: bots ?? this.bots,
      selectedRoomId:
          clearSelectedRoom ? null : (selectedRoomId ?? this.selectedRoomId),
      messages: messages ?? this.messages,
      delegationsById: delegationsById ?? this.delegationsById,
      pendingApprovals: pendingApprovals ?? this.pendingApprovals,
      resolvingApprovalIds: resolvingApprovalIds ?? this.resolvingApprovalIds,
      isLoadingRooms: isLoadingRooms ?? this.isLoadingRooms,
      isLoadingMessages: isLoadingMessages ?? this.isLoadingMessages,
      isRunning: isRunning ?? this.isRunning,
      isStopping: isStopping ?? this.isStopping,
      activeMessageId: clearActiveMessageId
          ? null
          : (activeMessageId ?? this.activeMessageId),
      activeTurn: clearActiveTurn ? null : (activeTurn ?? this.activeTurn),
      lastRunSeq: lastRunSeq ?? this.lastRunSeq,
      lastRunEndStatus: clearRunEndStatus
          ? null
          : (lastRunEndStatus ?? this.lastRunEndStatus),
      lastRunTurnsExecuted: clearRunEndStatus
          ? null
          : (lastRunTurnsExecuted ?? this.lastRunTurnsExecuted),
      activeRunConflict: activeRunConflict ?? this.activeRunConflict,
      needsMoreParticipants:
          needsMoreParticipants ?? this.needsMoreParticipants,
      error: clearError ? null : (error ?? this.error),
      notice: notice ?? this.notice,
      noticeSeq: noticeSeq ?? this.noticeSeq,
    );
  }
}

class RoomsController extends Notifier<RoomsState> {
  CancelToken? _streamCancel;
  String? _streamingRoomId;

  @override
  RoomsState build() {
    ref.watch(sessionEpochProvider);
    ref.onDispose(() {
      _streamCancel?.cancel('disposed');
    });
    return const RoomsState();
  }

  RoomsRepository get _roomsRepo => ref.read(roomsRepositoryProvider);
  BotsRepository get _botsRepo => ref.read(botsRepositoryProvider);
  ChatRepository get _chatRepo => ref.read(chatRepositoryProvider);

  void _emitNotice(String message) {
    state = state.copyWith(notice: message, noticeSeq: state.noticeSeq + 1);
  }

  void clearError() {
    state = state.copyWith(
      clearError: true,
      activeRunConflict: false,
    );
  }

  Future<void> loadRooms({String? selectRoomId}) async {
    state = state.copyWith(isLoadingRooms: true, clearError: true);
    try {
      final results = await Future.wait([
        _roomsRepo.listRooms(),
        _botsRepo.listBots(),
      ]);
      final rooms = results[0] as List<RoomModel>;
      final bots = results[1] as List<BotModel>;
      state = state.copyWith(
        rooms: rooms,
        bots: bots,
        isLoadingRooms: false,
      );
      if (selectRoomId != null && selectRoomId.isNotEmpty) {
        await selectRoom(selectRoomId);
      }
    } on ApiException catch (e) {
      state = state.copyWith(isLoadingRooms: false, error: e.message);
      if (e.isNetworkError) {
        ref.read(connectivityStateProvider.notifier).markOffline();
      }
    }
  }

  Future<RoomModel?> createRoom({
    required String title,
    required List<String> botIds,
    String? roomInstructions,
    RoomRoutingMode routingMode = 'round_robin',
    String? coordinatorBotId,
    int maxBotTurns = 5,
  }) async {
    final created = await _roomsRepo.createRoom(
      title: title,
      botIds: botIds,
      roomInstructions: roomInstructions,
      routingMode: routingMode,
      coordinatorBotId: coordinatorBotId,
      maxBotTurns: maxBotTurns,
    );
    state = state.copyWith(
      rooms: [created, ...state.rooms.where((r) => r.id != created.id)],
    );
    await selectRoom(created.id);
    return created;
  }

  Future<RoomModel> updateRoom(
    String roomId, {
    String? title,
    String? roomInstructions,
    bool clearRoomInstructions = false,
    RoomRoutingMode? routingMode,
    String? coordinatorBotId,
    bool clearCoordinatorBotId = false,
    int? maxBotTurns,
  }) async {
    final updated = await _roomsRepo.updateRoom(
      roomId,
      title: title,
      roomInstructions: roomInstructions,
      clearRoomInstructions: clearRoomInstructions,
      routingMode: routingMode,
      coordinatorBotId: coordinatorBotId,
      clearCoordinatorBotId: clearCoordinatorBotId,
      maxBotTurns: maxBotTurns,
    );
    state = state.copyWith(
      rooms: state.rooms.map((r) => r.id == roomId ? updated : r).toList(),
    );
    return updated;
  }

  Future<void> deleteRoom(String roomId) async {
    if (_streamingRoomId == roomId) {
      _streamCancel?.cancel('room_deleted');
      _streamCancel = null;
      _streamingRoomId = null;
    }
    await _roomsRepo.deleteRoom(roomId);
    final remaining = state.rooms.where((r) => r.id != roomId).toList();
    state = state.copyWith(
      rooms: remaining,
      clearSelectedRoom: state.selectedRoomId == roomId,
      messages: state.selectedRoomId == roomId ? const [] : state.messages,
      isRunning: state.selectedRoomId == roomId ? false : state.isRunning,
      clearActiveTurn: state.selectedRoomId == roomId,
      clearActiveMessageId: state.selectedRoomId == roomId,
    );
  }

  Future<RoomModel> addParticipant(String roomId, String botId) async {
    final updated = await _roomsRepo.addParticipant(
      roomId: roomId,
      botId: botId,
    );
    state = state.copyWith(
      rooms: state.rooms.map((r) => r.id == roomId ? updated : r).toList(),
      needsMoreParticipants: !updated.hasEnoughParticipants,
      clearError: updated.hasEnoughParticipants,
    );
    return updated;
  }

  Future<RoomModel> removeParticipant(String roomId, String botId) async {
    final updated = await _roomsRepo.removeParticipant(
      roomId: roomId,
      botId: botId,
    );
    state = state.copyWith(
      rooms: state.rooms.map((r) => r.id == roomId ? updated : r).toList(),
      needsMoreParticipants: !updated.hasEnoughParticipants,
    );
    return updated;
  }

  Future<void> selectRoom(String roomId) async {
    _streamCancel?.cancel('switch_room');
    _streamCancel = null;
    _streamingRoomId = null;

    state = state.copyWith(
      selectedRoomId: roomId,
      isLoadingMessages: true,
      isRunning: false,
      clearActiveMessageId: true,
      clearActiveTurn: true,
      clearRunEndStatus: true,
      lastRunSeq: 0,
      activeRunConflict: false,
      needsMoreParticipants: false,
      clearError: true,
    );

    await _reloadRoomData(roomId, attachIfActive: true);
  }

  Future<void> _reloadRoomData(
    String roomId, {
    required bool attachIfActive,
  }) async {
    try {
      final results = await Future.wait([
        _roomsRepo.getRoom(roomId),
        _roomsRepo.listRoomMessages(roomId),
        _chatRepo.listApprovals(status: 'pending'),
      ]);
      final room = results[0] as RoomModel;
      final messages = results[1] as List<MessageModel>;
      final approvals = results[2] as List<ToolApprovalModel>;

      final delegationsById = <String, DelegationRecordModel>{};
      try {
        final delegations = await _roomsRepo.listConversationDelegations(roomId);
        for (final d in delegations) {
          if (d.id.isNotEmpty) delegationsById[d.id] = d;
        }
      } catch (_) {
        // Older servers or empty rooms safely keep delegation map empty.
      }

      if (state.selectedRoomId != roomId) return;

      final rooms = state.rooms.any((r) => r.id == roomId)
          ? state.rooms.map((r) => r.id == roomId ? room : r).toList()
          : [room, ...state.rooms];

      state = state.copyWith(
        rooms: rooms,
        messages: messages,
        delegationsById: delegationsById,
        pendingApprovals: approvals,
        isLoadingMessages: false,
        needsMoreParticipants: !room.hasEnoughParticipants,
      );

      if (attachIfActive && messages.any((m) => m.isAssistant && m.isStreaming)) {
        unawaited(reattachStream());
      }
    } on ApiException catch (e) {
      if (state.selectedRoomId != roomId) return;
      state = state.copyWith(isLoadingMessages: false, error: e.message);
      if (e.isNetworkError) {
        ref.read(connectivityStateProvider.notifier).markOffline();
      }
    }
  }

  Future<void> reattachStream({int? afterSeq}) async {
    final roomId = state.selectedRoomId;
    if (roomId == null) return;

    _streamCancel?.cancel('reattach');
    final cancelToken = CancelToken();
    _streamCancel = cancelToken;
    _streamingRoomId = roomId;
    final userId = ref.read(authControllerProvider).user?.id ?? '';

    ref.read(connectivityStateProvider.notifier).markReconnecting();
    state = state.copyWith(isRunning: true, clearError: true);

    final startSeq = afterSeq ?? (state.lastRunSeq > 0 ? state.lastRunSeq : null);

    try {
      await for (final event in _roomsRepo.attachRoomStream(
        roomId: roomId,
        afterSeq: startSeq,
        cancelToken: cancelToken,
      )) {
        if (state.selectedRoomId != roomId) break;
        ref.read(connectivityStateProvider.notifier).markRecovered();

        final applied = applyRoomSseEvent(
          messages: state.messages,
          delegationsById: state.delegationsById,
          event: event,
          roomId: roomId,
          userId: userId,
          activeMessageId: state.activeMessageId,
          activeTurn: state.activeTurn,
          lastRunSeq: state.lastRunSeq,
          isReattach: true,
        );
        if (applied.skippedDuplicate) continue;

        state = state.copyWith(
          messages: applied.messages,
          delegationsById: applied.delegationsById,
          activeMessageId: applied.activeMessageId,
          clearActiveMessageId: applied.finished,
          activeTurn: applied.activeTurn,
          clearActiveTurn: applied.clearActiveTurn,
          lastRunSeq: applied.lastRunSeq,
          lastRunEndStatus: applied.runEndStatus,
          lastRunTurnsExecuted: applied.runTurnsExecuted,
        );
        if (applied.latestNotice != null && applied.latestNotice!.isNotEmpty) {
          _emitNotice(applied.latestNotice!);
        }
        if (event is SseToolApprovalRequiredEvent) {
          unawaited(_refreshApprovals());
        }
        if (applied.finished) break;
      }
    } on ApiException catch (e) {
      if (e.isNetworkError) {
        ref.read(connectivityStateProvider.notifier).markOffline();
      }
      _emitNotice('Room stream disconnected: ${e.message}');
    } finally {
      if (_streamCancel == cancelToken) {
        _streamCancel = null;
        _streamingRoomId = null;
        state = state.copyWith(
          isRunning: false,
          clearActiveMessageId: true,
          clearActiveTurn: true,
        );
        unawaited(_reloadRoomData(roomId, attachIfActive: false));
      }
    }
  }

  Future<void> sendMessage({
    required String content,
    List<FileRecordModel> attachments = const [],
  }) async {
    final roomId = state.selectedRoomId;
    if (roomId == null) return;
    final trimmed = content.trim();
    if (trimmed.isEmpty && attachments.isEmpty) return;

    final room = state.selectedRoom;
    if (room != null && !room.hasEnoughParticipants) {
      state = state.copyWith(
        needsMoreParticipants: true,
        error: 'Room needs at least 2 participants to send messages.',
      );
      return;
    }

    final userId = ref.read(authControllerProvider).user?.id ?? '';
    final now = DateTime.now();
    final optimisticId = 'local-user-${_uuid.v4()}';
    final optimisticMsg = MessageModel(
      id: optimisticId,
      conversationId: roomId,
      userId: userId,
      role: 'user',
      content: trimmed,
      status: 'complete',
      seq: state.messages.isEmpty ? 1 : state.messages.last.seq + 1,
      files: attachments,
      createdAt: now,
      updatedAt: now,
    );

    _streamCancel?.cancel('new_room_run');
    final cancelToken = CancelToken();
    _streamCancel = cancelToken;
    _streamingRoomId = roomId;

    state = state.copyWith(
      messages: [...state.messages, optimisticMsg],
      isRunning: true,
      isStopping: false,
      lastRunSeq: 0,
      clearActiveMessageId: true,
      clearActiveTurn: true,
      clearRunEndStatus: true,
      activeRunConflict: false,
      needsMoreParticipants: false,
      clearError: true,
    );

    try {
      await for (final event in _roomsRepo.sendRoomMessageStream(
        roomId: roomId,
        content: trimmed,
        fileIds: attachments.map((f) => f.id).toList(),
        cancelToken: cancelToken,
      )) {
        if (state.selectedRoomId != roomId) break;
        ref.read(connectivityStateProvider.notifier).markRecovered();

        final applied = applyRoomSseEvent(
          messages: state.messages,
          delegationsById: state.delegationsById,
          event: event,
          roomId: roomId,
          userId: userId,
          activeMessageId: state.activeMessageId,
          activeTurn: state.activeTurn,
          lastRunSeq: state.lastRunSeq,
          isReattach: false,
        );
        state = state.copyWith(
          messages: applied.messages,
          delegationsById: applied.delegationsById,
          activeMessageId: applied.activeMessageId,
          clearActiveMessageId: applied.finished,
          activeTurn: applied.activeTurn,
          clearActiveTurn: applied.clearActiveTurn,
          lastRunSeq: applied.lastRunSeq,
          lastRunEndStatus: applied.runEndStatus,
          lastRunTurnsExecuted: applied.runTurnsExecuted,
        );
        if (applied.latestNotice != null && applied.latestNotice!.isNotEmpty) {
          _emitNotice(applied.latestNotice!);
        }
        if (event is SseToolApprovalRequiredEvent) {
          unawaited(_refreshApprovals());
        }
        if (applied.finished) break;
      }
    } on ApiException catch (e) {
      if (e.isNetworkError) {
        ref.read(connectivityStateProvider.notifier).markOffline();
      }
      if (e.statusCode == 409) {
        // Remove optimistic message so history stays accurate on conflict.
        state = state.copyWith(
          messages: state.messages.where((m) => m.id != optimisticId).toList(),
          activeRunConflict: true,
          error: 'Room run already in progress. Stop it before sending a new message.',
        );
      } else if (e.statusCode == 400) {
        state = state.copyWith(
          messages: state.messages.where((m) => m.id != optimisticId).toList(),
          needsMoreParticipants:
              e.message.toLowerCase().contains('participant') ||
              e.message.toLowerCase().contains('2'),
          error: e.message,
        );
      } else {
        state = state.copyWith(error: e.message);
      }
    } finally {
      if (_streamCancel == cancelToken) {
        _streamCancel = null;
        _streamingRoomId = null;
        state = state.copyWith(
          isRunning: false,
          isStopping: false,
          clearActiveMessageId: true,
          clearActiveTurn: true,
        );
        if (!state.activeRunConflict && !state.needsMoreParticipants) {
          unawaited(_reloadRoomData(roomId, attachIfActive: false));
        }
      }
    }
  }

  /// Calls POST /api/v1/rooms/{id}/stop (§16.4 #9), handling nullable active_message_id.
  Future<StopRoomResponseModel?> stopRun() async {
    final roomId = state.selectedRoomId;
    if (roomId == null) return null;

    state = state.copyWith(isStopping: true);
    _streamCancel?.cancel('stopped_by_user');
    _streamCancel = null;
    _streamingRoomId = null;

    final activeId = state.activeMessageId;
    if (activeId != null) {
      state = state.copyWith(
        messages: state.messages
            .map((m) => m.id == activeId ? m.copyWith(status: 'stopped') : m)
            .toList(),
      );
    }

    try {
      final res = await _roomsRepo.stopRoom(roomId);
      final stoppedMsgId = res.activeMessageId ?? activeId;
      state = state.copyWith(
        isRunning: false,
        isStopping: false,
        clearActiveMessageId: true,
        clearActiveTurn: true,
        activeRunConflict: false,
        clearError: state.activeRunConflict,
        lastRunEndStatus: 'stopped',
        messages: stoppedMsgId != null
            ? state.messages
                .map((m) =>
                    m.id == stoppedMsgId ? m.copyWith(status: 'stopped') : m)
                .toList()
            : state.messages,
      );
      return res;
    } on ApiException catch (e) {
      state = state.copyWith(
        isRunning: false,
        isStopping: false,
        clearActiveMessageId: true,
        clearActiveTurn: true,
        error: 'Failed to stop room run: ${e.message}',
      );
      return null;
    }
  }

  Future<void> _refreshApprovals() async {
    try {
      final list = await _chatRepo.listApprovals(status: 'pending');
      state = state.copyWith(pendingApprovals: list);
    } catch (_) {}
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
          ? await _chatRepo.approveToolCall(approvalId)
          : await _chatRepo.denyToolCall(approvalId);
      final nextMsgs = state.messages.map((msg) {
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
      final nextApprovals =
          state.pendingApprovals.where((a) => a.id != approvalId).toList();
      state = state.copyWith(
        messages: nextMsgs,
        pendingApprovals: nextApprovals,
      );
    } on ApiException catch (e) {
      _emitNotice('Approval update: ${e.message}');
      unawaited(_refreshApprovals());
    } finally {
      final next = Set<String>.from(state.resolvingApprovalIds)
        ..remove(approvalId);
      state = state.copyWith(resolvingApprovalIds: next);
    }
  }
}

final roomsControllerProvider =
    NotifierProvider<RoomsController, RoomsState>(RoomsController.new);
