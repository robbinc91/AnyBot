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
import '../../chat/state/chat_controller.dart';
import '../data/rooms_repository.dart';
import '../models/room_models.dart';

const _uuid = Uuid();

class RoomSseApplyResult {
  const RoomSseApplyResult({
    required this.messages,
    required this.delegationsById,
    this.activeMessageId,
    this.activeTurn,
    this.activeTurns = const {},
    this.clearActiveTurn = false,
    this.activeWorkflow,
    this.roomNotices = const [],
    this.workspaceChanged,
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
  final Map<String, ActiveTurnInfo> activeTurns;
  final bool clearActiveTurn;
  final ActiveWorkflowState? activeWorkflow;
  final List<String> roomNotices;
  final SseWorkspaceChangedEvent? workspaceChanged;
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
  Map<String, ActiveTurnInfo> activeTurns = const {},
  ActiveWorkflowState? activeWorkflow,
  List<String> roomNotices = const [],
  required int lastRunSeq,
  required bool isReattach,
}) {
  final turns = Map<String, ActiveTurnInfo>.from(activeTurns);
  if (turns.isEmpty && activeTurn != null && activeTurn.botId.isNotEmpty) {
    turns[activeTurn.botId] = activeTurn;
  }

  // Deduplicate replayed events using the monotonic per-room-run seq (§16.4 #10).
  if (isReattach && event.seq != null && event.seq! <= lastRunSeq) {
    return RoomSseApplyResult(
      messages: messages,
      delegationsById: delegationsById,
      activeMessageId: activeMessageId,
      activeTurn: activeTurn,
      activeTurns: turns,
      activeWorkflow: activeWorkflow,
      roomNotices: roomNotices,
      lastRunSeq: lastRunSeq,
      skippedDuplicate: true,
    );
  }

  final nextSeq = (event.seq != null && event.seq! > lastRunSeq)
      ? event.seq!
      : lastRunSeq;
  final list = List<MessageModel>.from(messages);
  final delegations = Map<String, DelegationRecordModel>.from(delegationsById);
  final notices = List<String>.from(roomNotices);

  int findIndexById(String id) => list.indexWhere((m) => m.id == id);

  ActiveTurnInfo? matchTurn(String? botId) {
    if (botId != null && botId.isNotEmpty && turns.containsKey(botId)) {
      return turns[botId];
    }
    return activeTurn ?? (turns.isNotEmpty ? turns.values.last : null);
  }

  MessageModel makeAssistant(
    String id, {
    String? botId,
    String? botName,
    String? modelId,
    String? providerId,
    String? notice,
    int? seq,
    String? teamRole,
    String? workflowId,
    int? workflowStepIndex,
    String? workflowStepTitle,
  }) {
    final matched = matchTurn(botId);
    final now = DateTime.now();
    return MessageModel(
      id: id,
      conversationId: roomId,
      userId: userId,
      role: 'assistant',
      content: '',
      status: 'streaming',
      senderBotId: botId ?? matched?.botId,
      senderBotName: botName ?? matched?.botName,
      teamRole: teamRole ?? matched?.teamRole,
      workflowId: workflowId ?? matched?.workflowId,
      workflowStepIndex: workflowStepIndex ?? matched?.workflowStepIndex,
      workflowStepTitle: workflowStepTitle ?? matched?.workflowStepTitle,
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
      final info = ActiveTurnInfo(
        botId: event.botId,
        botName: event.botName,
        avatarIcon: event.avatarIcon,
        turnIndex: event.turnIndex,
        maxTurns: event.maxTurns,
        teamRole: event.teamRole,
        workflowId: event.workflowId,
        workflowStepIndex: event.workflowStepIndex,
        workflowStepTitle: event.workflowStepTitle,
      );
      if (event.botId.isNotEmpty) {
        turns[event.botId] = info;
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: info,
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
        lastRunSeq: nextSeq,
      );

    case SseWorkflowStartEvent():
      final wf = ActiveWorkflowState(
        workflowId: event.workflowId,
        workflowName: event.workflowName,
        totalSteps: event.totalSteps,
        steps: const [],
        finished: false,
      );
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        activeTurns: turns,
        activeWorkflow: wf,
        roomNotices: notices,
        lastRunSeq: nextSeq,
      );

    case SseWorkflowStepStartEvent():
      final base = activeWorkflow ??
          ActiveWorkflowState(
            workflowId: event.workflowId,
            workflowName: 'Workflow',
            totalSteps: event.stepIndex + 1,
          );
      final nextStep = ActiveWorkflowStepState(
        stepIndex: event.stepIndex,
        stepTitle: event.stepTitle,
        mode: event.mode,
        botIds: event.botIds,
        status: 'running',
      );
      final exists = base.steps.any((s) => s.stepIndex == event.stepIndex);
      final nextSteps = exists
          ? base.steps
              .map((s) => s.stepIndex == event.stepIndex ? nextStep : s)
              .toList()
          : ([...base.steps, nextStep]
            ..sort((a, b) => a.stepIndex.compareTo(b.stepIndex)));
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        activeTurns: turns,
        activeWorkflow: base.copyWith(steps: nextSteps),
        roomNotices: notices,
        lastRunSeq: nextSeq,
      );

    case SseWorkflowStepEndEvent():
      final nextWf = activeWorkflow?.copyWith(
              steps: activeWorkflow.steps
                  .map(
                    (s) => s.stepIndex == event.stepIndex
                        ? s.copyWith(status: event.status)
                        : s,
                  )
                  .toList(),
            );
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        activeTurns: turns,
        activeWorkflow: nextWf,
        roomNotices: notices,
        lastRunSeq: nextSeq,
      );

    case SseTeamRoleUpdateEvent():
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        list[idx] = list[idx].copyWith(teamRole: event.teamRole);
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
        lastRunSeq: nextSeq,
      );

    case SseWorkspaceChangedEvent():
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
        workspaceChanged: event,
        lastRunSeq: nextSeq,
      );

    case SseMessageStartEvent():
      final matched = matchTurn(event.botId);
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final existing = list[idx];
        list[idx] = existing.copyWith(
          content: isReattach && event.seq == null ? '' : existing.content,
          status: 'streaming',
          senderBotId: event.botId ?? existing.senderBotId ?? matched?.botId,
          senderBotName:
              event.botName ?? existing.senderBotName ?? matched?.botName,
          teamRole: event.teamRole ?? matched?.teamRole ?? existing.teamRole,
          workflowId:
              event.workflowId ?? matched?.workflowId ?? existing.workflowId,
          workflowStepIndex: event.workflowStepIndex ??
              matched?.workflowStepIndex ??
              existing.workflowStepIndex,
          workflowStepTitle: event.workflowStepTitle ??
              matched?.workflowStepTitle ??
              existing.workflowStepTitle,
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
          teamRole: event.teamRole,
          workflowId: event.workflowId,
          workflowStepIndex: event.workflowStepIndex,
          workflowStepTitle: event.workflowStepTitle,
        ));
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: event.messageId,
        activeTurn: activeTurn,
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
        lastRunSeq: nextSeq,
        latestNotice: event.notice,
      );

    case SseTokenEvent():
      final matched = matchTurn(event.botId);
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final msg = list[idx];
        list[idx] = msg.copyWith(
          content: msg.content + event.delta,
          status: msg.status == 'awaiting_approval'
              ? 'awaiting_approval'
              : 'streaming',
          senderBotId: msg.senderBotId ?? event.botId ?? matched?.botId,
          senderBotName:
              msg.senderBotName ?? event.botName ?? matched?.botName,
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
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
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
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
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
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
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
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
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
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
        lastRunSeq: nextSeq,
      );

    case SseNoticeEvent():
      if (event.messageId != null && event.messageId!.isNotEmpty) {
        final idx = findIndexById(event.messageId!);
        if (idx >= 0) {
          final existing = list[idx].notice;
          final combined = (existing != null && existing.isNotEmpty)
              ? '$existing ${event.message}'
              : event.message;
          list[idx] = list[idx].copyWith(notice: combined);
        }
      } else if (event.message.isNotEmpty && !notices.contains(event.message)) {
        notices.add(event.message);
      }
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: activeMessageId,
        activeTurn: activeTurn,
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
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
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
        lastRunSeq: nextSeq,
        latestNotice: event.message,
      );

    case SseMessageEndEvent():
      String? endedBotId = event.botId;
      final idx = findIndexById(event.messageId);
      if (idx >= 0) {
        final finalStatus = switch (event.finishReason) {
          'stopped' => 'stopped',
          'error' => 'error',
          _ => 'complete',
        };
        endedBotId ??= list[idx].senderBotId;
        list[idx] = list[idx].copyWith(
          status: finalStatus,
          usage: event.usage ?? list[idx].usage,
          notice: event.notice ?? list[idx].notice,
          teamRole: event.teamRole ?? list[idx].teamRole,
          workflowId: event.workflowId ?? list[idx].workflowId,
          workflowStepIndex:
              event.workflowStepIndex ?? list[idx].workflowStepIndex,
          workflowStepTitle:
              event.workflowStepTitle ?? list[idx].workflowStepTitle,
        );
      }
      if (endedBotId != null && endedBotId.isNotEmpty) {
        turns.remove(endedBotId);
      }
      final nextActiveTurn = turns.isNotEmpty ? turns.values.last : null;
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId:
            activeMessageId == event.messageId ? null : activeMessageId,
        activeTurn: nextActiveTurn,
        activeTurns: turns,
        clearActiveTurn: turns.isEmpty,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
        lastRunSeq: nextSeq,
        latestNotice: event.notice,
      );

    case SseRoomRunEndEvent():
      return RoomSseApplyResult(
        messages: list,
        delegationsById: delegations,
        activeMessageId: null,
        activeTurns: const {},
        clearActiveTurn: true,
        activeWorkflow: activeWorkflow?.copyWith(finished: true),
        roomNotices: notices,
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
        activeTurns: turns,
        activeWorkflow: activeWorkflow,
        roomNotices: notices,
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
    this.workflows = const [],
    this.isLoadingWorkflows = false,
    this.delegationsById = const {},
    this.pendingApprovals = const [],
    this.resolvingApprovalIds = const {},
    this.isLoadingRooms = false,
    this.isLoadingMessages = false,
    this.isRunning = false,
    this.isStopping = false,
    this.activeMessageId,
    this.activeTurn,
    this.activeTurns = const {},
    this.activeWorkflow,
    this.roomNotices = const [],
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
  final List<WorkflowModel> workflows;
  final bool isLoadingWorkflows;
  final Map<String, DelegationRecordModel> delegationsById;
  final List<ToolApprovalModel> pendingApprovals;
  final Set<String> resolvingApprovalIds;
  final bool isLoadingRooms;
  final bool isLoadingMessages;
  final bool isRunning;
  final bool isStopping;
  final String? activeMessageId;
  final ActiveTurnInfo? activeTurn;
  final Map<String, ActiveTurnInfo> activeTurns;
  final ActiveWorkflowState? activeWorkflow;
  final List<String> roomNotices;
  final int lastRunSeq;

  List<ActiveTurnInfo> get activeTurnList {
    if (activeTurns.isNotEmpty) return activeTurns.values.toList();
    if (activeTurn != null) return [activeTurn!];
    return const [];
  }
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
    List<WorkflowModel>? workflows,
    bool? isLoadingWorkflows,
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
    Map<String, ActiveTurnInfo>? activeTurns,
    bool clearActiveTurn = false,
    ActiveWorkflowState? activeWorkflow,
    bool clearActiveWorkflow = false,
    List<String>? roomNotices,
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
      workflows: workflows ?? this.workflows,
      isLoadingWorkflows: isLoadingWorkflows ?? this.isLoadingWorkflows,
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
      activeTurns: clearActiveTurn ? const {} : (activeTurns ?? this.activeTurns),
      activeWorkflow: clearActiveWorkflow
          ? null
          : (activeWorkflow ?? this.activeWorkflow),
      roomNotices: roomNotices ?? this.roomNotices,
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
    RoomRoutingMode routingMode = 'leader',
    String? leaderBotId,
    String? coordinatorBotId,
    int? maxBotTurns,
    int workflowMaxTurns = 20,
  }) async {
    final created = await _roomsRepo.createRoom(
      title: title,
      botIds: botIds,
      roomInstructions: roomInstructions,
      routingMode: routingMode,
      leaderBotId: leaderBotId,
      coordinatorBotId: coordinatorBotId,
      maxBotTurns: maxBotTurns,
      workflowMaxTurns: workflowMaxTurns,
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
    String? leaderBotId,
    bool clearLeaderBotId = false,
    String? coordinatorBotId,
    bool clearCoordinatorBotId = false,
    int? maxBotTurns,
    int? workflowMaxTurns,
  }) async {
    final updated = await _roomsRepo.updateRoom(
      roomId,
      title: title,
      roomInstructions: roomInstructions,
      clearRoomInstructions: clearRoomInstructions,
      routingMode: routingMode,
      leaderBotId: leaderBotId,
      clearLeaderBotId: clearLeaderBotId,
      coordinatorBotId: coordinatorBotId,
      clearCoordinatorBotId: clearCoordinatorBotId,
      maxBotTurns: maxBotTurns,
      workflowMaxTurns: workflowMaxTurns,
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

  void dismissWorkflowProgress() {
    state = state.copyWith(clearActiveWorkflow: true);
  }

  void dismissRoomNotice(String message) {
    state = state.copyWith(
      roomNotices: state.roomNotices.where((n) => n != message).toList(),
    );
  }

  Future<void> loadWorkflows(String roomId) async {
    state = state.copyWith(isLoadingWorkflows: true);
    try {
      final wfs = await _roomsRepo.listWorkflows(roomId);
      if (state.selectedRoomId == roomId) {
        state = state.copyWith(workflows: wfs, isLoadingWorkflows: false);
      }
    } catch (_) {
      if (state.selectedRoomId == roomId) {
        state = state.copyWith(isLoadingWorkflows: false);
      }
    }
  }

  Future<WorkflowModel> createWorkflow(
    String roomId, {
    required String name,
    String description = '',
    String rules = '',
    bool isDefault = false,
    required List<WorkflowStepModel> steps,
  }) async {
    final created = await _roomsRepo.createWorkflow(
      roomId,
      name: name,
      description: description,
      rules: rules,
      isDefault: isDefault,
      steps: steps,
    );
    await loadWorkflows(roomId);
    return created;
  }

  Future<WorkflowModel> updateWorkflow(
    String roomId,
    String workflowId, {
    String? name,
    String? description,
    String? rules,
    bool? isDefault,
    List<WorkflowStepModel>? steps,
  }) async {
    final updated = await _roomsRepo.updateWorkflow(
      workflowId,
      name: name,
      description: description,
      rules: rules,
      isDefault: isDefault,
      steps: steps,
    );
    await loadWorkflows(roomId);
    return updated;
  }

  Future<void> deleteWorkflow(String roomId, String workflowId) async {
    await _roomsRepo.deleteWorkflow(workflowId);
    await loadWorkflows(roomId);
  }

  /// Refreshes bots, rooms, and workflows on `workspace_changed` SSE events (§17.4–17.5).
  Future<void> handleWorkspaceChanged(
    SseWorkspaceChangedEvent event, {
    bool refreshChatCatalog = true,
  }) async {
    try {
      if (event.entity == 'bot') {
        final results = await Future.wait([
          _botsRepo.listBots(),
          _roomsRepo.listRooms(),
        ]);
        state = state.copyWith(
          bots: results[0] as List<BotModel>,
          rooms: results[1] as List<RoomModel>,
        );
        if (refreshChatCatalog) {
          try {
            await ref.read(chatControllerProvider.notifier).refreshCatalog();
          } catch (_) {}
        }
      } else if (event.entity == 'room') {
        final rooms = await _roomsRepo.listRooms();
        state = state.copyWith(rooms: rooms);
      } else if (event.entity == 'workflow') {
        final rooms = await _roomsRepo.listRooms();
        state = state.copyWith(rooms: rooms);
        final rid = state.selectedRoomId;
        if (rid != null) {
          await loadWorkflows(rid);
        }
      }
    } catch (_) {
      // Best-effort refresh; keep current UI state on transient failure.
    }
  }

  Future<void> selectRoom(String roomId) async {
    _streamCancel?.cancel('switch_room');
    _streamCancel = null;
    _streamingRoomId = null;

    state = state.copyWith(
      selectedRoomId: roomId,
      isLoadingMessages: true,
      isLoadingWorkflows: true,
      workflows: const [],
      isRunning: false,
      clearActiveMessageId: true,
      clearActiveTurn: true,
      clearActiveWorkflow: true,
      roomNotices: const [],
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

      List<WorkflowModel> workflows = state.workflows;
      try {
        workflows = await _roomsRepo.listWorkflows(roomId);
      } catch (_) {
        // Older servers or empty rooms safely keep workflow list empty.
      }

      if (state.selectedRoomId != roomId) return;

      final rooms = state.rooms.any((r) => r.id == roomId)
          ? state.rooms.map((r) => r.id == roomId ? room : r).toList()
          : [room, ...state.rooms];

      state = state.copyWith(
        rooms: rooms,
        messages: messages,
        workflows: workflows,
        isLoadingWorkflows: false,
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
          activeTurns: state.activeTurns,
          activeWorkflow: state.activeWorkflow,
          roomNotices: state.roomNotices,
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
          activeTurns: applied.activeTurns,
          clearActiveTurn: applied.clearActiveTurn,
          activeWorkflow: applied.activeWorkflow,
          roomNotices: applied.roomNotices,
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
        if (applied.workspaceChanged != null) {
          unawaited(handleWorkspaceChanged(applied.workspaceChanged!));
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
      clearActiveWorkflow: true,
      roomNotices: const [],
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
          activeTurns: state.activeTurns,
          activeWorkflow: state.activeWorkflow,
          roomNotices: state.roomNotices,
          lastRunSeq: state.lastRunSeq,
          isReattach: false,
        );
        state = state.copyWith(
          messages: applied.messages,
          delegationsById: applied.delegationsById,
          activeMessageId: applied.activeMessageId,
          clearActiveMessageId: applied.finished,
          activeTurn: applied.activeTurn,
          activeTurns: applied.activeTurns,
          clearActiveTurn: applied.clearActiveTurn,
          activeWorkflow: applied.activeWorkflow,
          roomNotices: applied.roomNotices,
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
        if (applied.workspaceChanged != null) {
          unawaited(handleWorkspaceChanged(applied.workspaceChanged!));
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
    state = state.copyWith(
      messages: state.messages
          .map(
            (m) => (m.id == activeId || (m.isAssistant && m.isStreaming))
                ? m.copyWith(status: 'stopped')
                : m,
          )
          .toList(),
    );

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
