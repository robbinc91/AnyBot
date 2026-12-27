import 'dart:async';

import 'package:anybot_app/core/api/api_error.dart';
import 'package:anybot_app/core/auth/auth_models.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/core/sse/sse_event.dart';
import 'package:anybot_app/features/bots/bots_screen.dart';
import 'package:anybot_app/features/bots/data/bots_repository.dart';
import 'package:anybot_app/features/chat/data/chat_repository.dart';
import 'package:anybot_app/features/chat/models/bot.dart';
import 'package:anybot_app/features/chat/models/message.dart';
import 'package:anybot_app/features/chat/models/tool_approval.dart';
import 'package:anybot_app/features/chat/state/chat_controller.dart';
import 'package:anybot_app/features/chat/widgets/delegation_card.dart';
import 'package:anybot_app/features/mcp/data/mcp_repository.dart';
import 'package:anybot_app/features/mcp/models/mcp_model.dart';
import 'package:anybot_app/features/providers/data/providers_repository.dart';
import 'package:anybot_app/features/providers/models/provider_models.dart';
import 'package:anybot_app/features/rooms/data/rooms_repository.dart';
import 'package:anybot_app/features/rooms/models/room_models.dart';
import 'package:anybot_app/features/rooms/rooms_screen.dart';
import 'package:anybot_app/features/rooms/state/rooms_controller.dart';
import 'package:anybot_app/features/rooms/utils/room_helpers.dart';
import 'package:anybot_app/features/rooms/widgets/room_composer.dart';
import 'package:anybot_app/features/rooms/widgets/room_form_dialog.dart';
import 'package:anybot_app/features/rooms/widgets/room_settings_sheet.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

UserModel _user() => UserModel(
      id: 'u-1',
      email: 'alice@test.com',
      username: 'alice',
      role: 'user',
      isActive: true,
      mustChangePassword: false,
      timezone: 'UTC',
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
    );

class _StubAuth extends AuthController {
  @override
  AuthSessionState build() => AuthSessionState(
        phase: AuthPhase.authenticated,
        serverUrl: 'https://anybot.test',
        user: _user(),
      );
}

class _StubChat extends ChatController {
  @override
  ChatState build() => const ChatState();
  @override
  Future<void> refreshCatalog() async {}
}

final _testBots = <BotModel>[
  const BotModel(
    id: 'b-alpha',
    userId: 'u-1',
    name: 'Alpha',
    description: 'Generalist bot',
    systemPrompt: 'Help.',
    enabledTools: EnabledToolsModel(
      delegation: true,
      delegationAllowedBotIds: ['b-backend'],
    ),
  ),
  const BotModel(
    id: 'b-backend',
    userId: 'u-1',
    name: 'Backend Engineer',
    description: 'APIs and DBs',
    systemPrompt: 'Code.',
  ),
  const BotModel(
    id: 'b-qa',
    userId: 'u-1',
    name: 'QA Bot',
    description: 'Verification',
    systemPrompt: 'Test.',
  ),
];

RoomModel _makeRoom({
  String id = 'r-1',
  String title = 'Engineering Room',
  List<RoomParticipantModel>? participants,
  String routingMode = 'round_robin',
  String? coordinatorBotId,
  int maxBotTurns = 5,
}) =>
    RoomModel(
      id: id,
      userId: 'u-1',
      title: title,
      routingMode: routingMode,
      coordinatorBotId: coordinatorBotId,
      maxBotTurns: maxBotTurns,
      participants: participants ??
          const [
            RoomParticipantModel(
              botId: 'b-alpha',
              position: 0,
              botName: 'Alpha',
            ),
            RoomParticipantModel(
              botId: 'b-backend',
              position: 1,
              botName: 'Backend Engineer',
            ),
          ],
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
    );

class _FakeBotsRepo extends BotsRepository {
  _FakeBotsRepo(this.bots) : super(Dio());
  final List<BotModel> bots;
  EnabledToolsModel? lastUpdatedTools;

  @override
  Future<List<BotModel>> listBots() async => bots;

  @override
  Future<BotModel> updateBot(
    String botId, {
    String? name,
    String? description,
    String? avatarIcon,
    String? systemPrompt,
    String? providerId,
    String? modelId,
    double? temperature,
    EnabledToolsModel? enabledTools,
    String? executionPolicy,
    bool clearDescription = false,
    bool clearProviderId = false,
    bool clearModelId = false,
  }) async {
    lastUpdatedTools = enabledTools;
    return bots.firstWhere((b) => b.id == botId);
  }
}

class _FakeProvidersRepo extends ProvidersRepository {
  _FakeProvidersRepo() : super(Dio());
  @override
  Future<List<ProviderModel>> listProviders() async => const [];
}

class _FakeMcpRepo extends McpRepository {
  _FakeMcpRepo() : super(Dio());
  @override
  Future<List<McpServerModel>> listServers() async => const [];
}

class _FakeChatRepo extends ChatRepository {
  _FakeChatRepo() : super(Dio());
  @override
  Future<List<ToolApprovalModel>> listApprovals({String? status}) async =>
      const [];
}

class _FakeRoomsRepo extends RoomsRepository {
  _FakeRoomsRepo({
    List<RoomModel>? rooms,
    Map<String, List<MessageModel>>? messagesByRoom,
  })  : rooms = rooms ?? [_makeRoom()],
        messagesByRoom = messagesByRoom ?? {},
        super(Dio());

  List<RoomModel> rooms;
  Map<String, List<MessageModel>> messagesByRoom;
  ApiException? nextSendError;
  Stream<SseEvent> Function()? streamFactory;
  int stopCalls = 0;
  StopRoomResponseModel stopResponse = const StopRoomResponseModel(
    stopped: true,
    roomId: 'r-1',
    activeMessageId: null,
  );
  int? lastAttachAfterSeq;
  String? lastRemovedBotId;

  @override
  Future<List<RoomModel>> listRooms() async => rooms;

  @override
  Future<RoomModel> getRoom(String roomId) async =>
      rooms.firstWhere((r) => r.id == roomId);

  @override
  Future<List<MessageModel>> listRoomMessages(
    String roomId, {
    int? afterSeq,
  }) async =>
      messagesByRoom[roomId] ?? const [];

  @override
  Future<List<DelegationRecordModel>> listConversationDelegations(
    String conversationId,
  ) async =>
      const [];

  @override
  Stream<SseEvent> sendRoomMessageStream({
    required String roomId,
    required String content,
    List<String> fileIds = const [],
    CancelToken? cancelToken,
  }) async* {
    if (nextSendError != null) {
      final err = nextSendError!;
      nextSendError = null;
      throw err;
    }
    if (streamFactory != null) {
      yield* streamFactory!();
    }
  }

  @override
  Stream<SseEvent> attachRoomStream({
    required String roomId,
    int? afterSeq,
    CancelToken? cancelToken,
  }) async* {
    lastAttachAfterSeq = afterSeq;
    if (streamFactory != null) {
      yield* streamFactory!();
    }
  }

  @override
  Future<StopRoomResponseModel> stopRoom(String roomId) async {
    stopCalls++;
    return stopResponse;
  }

  @override
  Future<RoomModel> removeParticipant({
    required String roomId,
    required String botId,
  }) async {
    lastRemovedBotId = botId;
    final current = rooms.firstWhere((r) => r.id == roomId);
    final updated = current.copyWith(
      participants:
          current.participants.where((p) => p.botId != botId).toList(),
    );
    rooms = rooms.map((r) => r.id == roomId ? updated : r).toList();
    return updated;
  }

  @override
  Future<List<WorkflowModel>> listWorkflows(String roomId) async => const [];

  @override
  Future<RoomModel> createRoom({
    required String title,
    required List<String> botIds,
    String? roomInstructions,
    RoomRoutingMode routingMode = 'leader',
    String? leaderBotId,
    String? coordinatorBotId,
    int? maxBotTurns,
    int workflowMaxTurns = 20,
  }) async {
    final created = _makeRoom(
      id: 'r-new',
      title: title,
      routingMode: routingMode,
      coordinatorBotId: coordinatorBotId,
      maxBotTurns: maxBotTurns ?? 5,
      participants: [
        for (var i = 0; i < botIds.length; i++)
          RoomParticipantModel(
            botId: botIds[i],
            position: i,
            botName: _testBots.firstWhere((b) => b.id == botIds[i]).name,
          ),
      ],
    ).copyWith(
      leaderBotId: leaderBotId,
      workflowMaxTurns: workflowMaxTurns,
    );
    rooms = [created, ...rooms];
    return created;
  }
}

void main() {
  group('M4 models & JSON parsing', () {
    test('EnabledToolsModel parses delegation fields and serializes them', () {
      final model = EnabledToolsModel.fromJson({
        'memory': true,
        'delegation': true,
        'delegation_allowed_bot_ids': ['b-2', 'b-3'],
      });
      expect(model.memory, isTrue);
      expect(model.delegation, isTrue);
      expect(model.delegationAllowedBotIds, ['b-2', 'b-3']);
      final json = model.toJson();
      expect(json['delegation'], isTrue);
      expect(json['delegation_allowed_bot_ids'], ['b-2', 'b-3']);
    });

    test('RoomModel sorts participants by position and checks >=2 invariant', () {
      final room = RoomModel.fromJson({
        'id': 'r-1',
        'user_id': 'u-1',
        'title': 'War Room',
        'routing_mode': 'coordinator',
        'coordinator_bot_id': 'b-2',
        'max_bot_turns': 7,
        'participants': [
          {'bot_id': 'b-2', 'position': 1, 'bot_name': 'Second'},
          {'bot_id': 'b-1', 'position': 0, 'bot_name': 'First'},
        ],
        'created_at': '2026-12-26T00:00:00Z',
        'updated_at': '2026-12-26T00:00:00Z',
      });
      expect(room.routingMode, 'coordinator');
      expect(room.maxBotTurns, 7);
      expect(room.hasEnoughParticipants, isTrue);
      expect(room.participants.map((p) => p.botId), ['b-1', 'b-2']);
    });

    test('StopRoomResponseModel handles nullable active_message_id', () {
      final betweenTurns = StopRoomResponseModel.fromJson({
        'stopped': true,
        'room_id': 'r-1',
        'active_message_id': null,
      });
      expect(betweenTurns.stopped, isTrue);
      expect(betweenTurns.activeMessageId, isNull);

      final midTurn = StopRoomResponseModel.fromJson({
        'stopped': true,
        'room_id': 'r-1',
        'active_message_id': 'msg-42',
      });
      expect(midTurn.activeMessageId, 'msg-42');
    });

    test('MessageModel and ToolApprovalModel parse bot attribution', () {
      final msg = MessageModel.fromJson({
        'id': 'm-1',
        'conversation_id': 'r-1',
        'user_id': 'u-1',
        'role': 'assistant',
        'content': 'Hello',
        'status': 'complete',
        'sender_bot_id': 'b-alpha',
        'sender_bot_name': 'Alpha',
        'seq': 1,
        'created_at': '2026-12-26T00:00:00Z',
        'updated_at': '2026-12-26T00:00:00Z',
      });
      expect(msg.senderBotId, 'b-alpha');
      expect(msg.senderBotName, 'Alpha');

      final approval = ToolApprovalModel.fromJson({
        'id': 'ap-1',
        'user_id': 'u-1',
        'conversation_id': 'r-1',
        'message_id': 'm-1',
        'tool_call_id': 'tc-1',
        'tool_name': 'shell_exec',
        'arguments': {'cmd': 'ls'},
        'status': 'pending',
        'bot_id': 'b-backend',
        'bot_name': 'Backend Engineer',
        'expires_at': '2026-12-26T01:00:00Z',
        'created_at': '2026-12-26T00:00:00Z',
      });
      expect(approval.botId, 'b-backend');
      expect(approval.botName, 'Backend Engineer');
    });
  });

  group('M4 mention helpers (§16.4 #10)', () {
    test('formatBotMention quotes multi-word names only', () {
      expect(formatBotMention('Alpha'), '@Alpha');
      expect(formatBotMention('Backend_Bot-1'), '@Backend_Bot-1');
      expect(formatBotMention('Backend Engineer'), '@"Backend Engineer"');
    });

    test('findActiveMention handles start/whitespace/quotes and ignores emails', () {
      expect(findActiveMention('bob@alpha.com', 9), isNull);
      final start = findActiveMention('@al', 3);
      expect(start?.query, 'al');
      expect(start?.start, 0);

      final afterSpace = findActiveMention('hey @"Back', 10);
      expect(afterSpace?.query, 'Back');
      expect(afterSpace?.start, 4);

      final applied = applyMentionInsertion(
        'hey @"Back',
        afterSpace!,
        'Backend Engineer',
      );
      expect(applied.nextText, 'hey @"Backend Engineer" ');
      expect(applied.nextCursor, applied.nextText.length);
    });
  });

  group('M4 SSE parsing & applyRoomSseEvent reducer', () {
    test('parses turn_start, delegation_update, and room_run_end events', () {
      final turn = SseEvent.parse(
        eventType: 'turn_start',
        id: '10',
        data: '{"bot_id":"b-alpha","bot_name":"Alpha","turn_index":2,"max_turns":5}',
      );
      expect(turn, isA<SseTurnStartEvent>());
      expect((turn as SseTurnStartEvent).turnIndex, 2);
      expect(turn.seq, 10);

      final deleg = SseEvent.parse(
        eventType: 'delegation_update',
        data: '{"seq":11,"delegation_id":"d-1","status":"completed","mode":"sync","target_bot_name":"QA Bot"}',
      );
      expect(deleg, isA<SseDelegationUpdateEvent>());
      expect((deleg as SseDelegationUpdateEvent).status, 'completed');
      expect(deleg.seq, 11);

      for (final st in ['completed', 'stopped', 'partial_error', 'failed']) {
        final end = SseEvent.parse(
          eventType: 'room_run_end',
          data: '{"seq":20,"room_id":"r-1","turns_executed":2,"stopped":${st == 'stopped'},"status":"$st"}',
        );
        expect(end, isA<SseRoomRunEndEvent>());
        expect((end as SseRoomRunEndEvent).status, st);
      }
    });

    test('deduplicates replayed events on re-attach using monotonic seq', () {
      var res = applyRoomSseEvent(
        messages: const [],
        delegationsById: const {},
        event: const SseTurnStartEvent(
          seq: 1,
          botId: 'b-alpha',
          botName: 'Alpha',
          turnIndex: 1,
          maxTurns: 5,
        ),
        roomId: 'r-1',
        userId: 'u-1',
        activeMessageId: null,
        activeTurn: null,
        lastRunSeq: 0,
        isReattach: false,
      );
      expect(res.lastRunSeq, 1);
      expect(res.activeTurn?.botName, 'Alpha');

      res = applyRoomSseEvent(
        messages: res.messages,
        delegationsById: res.delegationsById,
        event: const SseMessageStartEvent(
          seq: 2,
          conversationId: 'r-1',
          messageId: 'm-1',
          botId: 'b-alpha',
          botName: 'Alpha',
        ),
        roomId: 'r-1',
        userId: 'u-1',
        activeMessageId: res.activeMessageId,
        activeTurn: res.activeTurn,
        lastRunSeq: res.lastRunSeq!,
        isReattach: false,
      );

      res = applyRoomSseEvent(
        messages: res.messages,
        delegationsById: res.delegationsById,
        event: const SseTokenEvent(
          seq: 3,
          messageId: 'm-1',
          delta: 'Hello ',
          botId: 'b-alpha',
          botName: 'Alpha',
        ),
        roomId: 'r-1',
        userId: 'u-1',
        activeMessageId: res.activeMessageId,
        activeTurn: res.activeTurn,
        lastRunSeq: res.lastRunSeq!,
        isReattach: false,
      );

      // Replayed duplicate seq=3 should be skipped on re-attach!
      final dup = applyRoomSseEvent(
        messages: res.messages,
        delegationsById: res.delegationsById,
        event: const SseTokenEvent(
          seq: 3,
          messageId: 'm-1',
          delta: 'Hello ',
        ),
        roomId: 'r-1',
        userId: 'u-1',
        activeMessageId: res.activeMessageId,
        activeTurn: res.activeTurn,
        lastRunSeq: res.lastRunSeq!,
        isReattach: true,
      );
      expect(dup.skippedDuplicate, isTrue);
      expect(dup.messages.single.content, 'Hello ');

      // New seq=4 appends cleanly
      final next = applyRoomSseEvent(
        messages: dup.messages,
        delegationsById: dup.delegationsById,
        event: const SseTokenEvent(
          seq: 4,
          messageId: 'm-1',
          delta: 'world!',
        ),
        roomId: 'r-1',
        userId: 'u-1',
        activeMessageId: dup.activeMessageId,
        activeTurn: dup.activeTurn,
        lastRunSeq: dup.lastRunSeq!,
        isReattach: true,
      );
      expect(next.skippedDuplicate, isFalse);
      expect(next.messages.single.content, 'Hello world!');
    });

    test('delegation_update updates delegation map and mirrors onto tool call', () {
      final start = applyRoomSseEvent(
        messages: [
          MessageModel(
            id: 'm-1',
            conversationId: 'r-1',
            userId: 'u-1',
            role: 'assistant',
            content: '',
            status: 'streaming',
            senderBotId: 'b-alpha',
            senderBotName: 'Alpha',
            seq: 1,
            toolCalls: const [
              ToolCallItem(
                id: 'tc-d1',
                name: 'delegate_to_bot',
                status: 'running',
                delegationId: 'd-1',
              ),
            ],
            createdAt: DateTime(2026),
            updatedAt: DateTime(2026),
          ),
        ],
        delegationsById: const {},
        event: const SseDelegationUpdateEvent(
          seq: 5,
          delegationId: 'd-1',
          toolCallId: 'tc-d1',
          targetBotName: 'Backend Engineer',
          mode: 'sync',
          status: 'timed_out',
          error: 'Timed out after 120s',
        ),
        roomId: 'r-1',
        userId: 'u-1',
        activeMessageId: 'm-1',
        activeTurn: null,
        lastRunSeq: 4,
        isReattach: false,
      );

      expect(start.delegationsById['d-1']?.status, 'timed_out');
      expect(start.messages.single.toolCalls.single.delegationStatus, 'timed_out');
    });
  });

  group('M4 widget tests', () {
    testWidgets('DelegationCard renders all 6 statuses and handles malformed JSON',
        (tester) async {
      final statuses = [
        ('queued', 'Queued'),
        ('running', 'Running'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('timed_out', 'Timed out'),
        ('cancelled', 'Cancelled'),
      ];

      String? openedConvId;

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: Column(
                children: [
                  for (final (status, _) in statuses)
                    DelegationCard(
                      toolCall: ToolCallItem(
                        id: 'tc-$status',
                        name: 'delegate_to_bot',
                        status: status == 'completed' ? 'done' : 'running',
                        delegationStatus: status,
                        targetBotName: 'Backend Engineer',
                        mode: status == 'queued' ? 'async' : 'sync',
                        arguments: status == 'running'
                            ? '{malformed_partial_json'
                            : '{"target_bot":"Backend Engineer","task":"Verify API"}',
                        output: status == 'completed'
                            ? {'reply': 'Looks good!', 'target_conversation_id': 'c-target'}
                            : null,
                        error: status == 'failed' ? 'boom' : null,
                      ),
                      callerBotName: 'Alpha',
                      onOpenConversation: (id) => openedConvId = id,
                    ),
                ],
              ),
            ),
          ),
        ),
      );

      for (final (_, label) in statuses) {
        expect(find.text(label), findsOneWidget);
      }
      // Failed & timed_out auto-expand
      expect(find.text('boom'), findsOneWidget);

      // Expand running card with malformed JSON safely showing raw fallback
      await tester.tap(find.byKey(const Key('delegation_card_toggle_tc-running')));
      await tester.pumpAndSettle();
      expect(find.text('{malformed_partial_json'), findsOneWidget);

      // Expand completed card and tap Open target conversation
      await tester.tap(find.byKey(const Key('delegation_card_toggle_tc-completed')));
      await tester.pumpAndSettle();
      expect(find.text('Looks good!'), findsOneWidget);
      await tester.tap(find.byKey(const Key('open_delegation_conv_c-target')));
      expect(openedConvId, 'c-target');
    });

    testWidgets('BotsScreen shows collaboration badge and allowlist excluding self',
        (tester) async {
      final botsRepo = _FakeBotsRepo(_testBots);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            chatControllerProvider.overrideWith(_StubChat.new),
            botsRepositoryProvider.overrideWithValue(botsRepo),
            providersRepositoryProvider.overrideWithValue(_FakeProvidersRepo()),
            mcpRepositoryProvider.overrideWithValue(_FakeMcpRepo()),
          ],
          child: const MaterialApp(home: BotsScreen()),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('bot_collab_badge_b-alpha')), findsOneWidget);
      expect(find.byKey(const Key('bot_collab_badge_b-backend')), findsNothing);

      // Open Alpha's editor dialog
      await tester.tap(find.byIcon(Icons.edit_outlined).first);
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('bot_delegation_switch')), findsOneWidget);
      // Allowlist excludes self (b-alpha) and lists other bots
      expect(find.byKey(const Key('delegation_allow_b-alpha')), findsNothing);
      expect(find.byKey(const Key('delegation_allow_b-backend')), findsOneWidget);
      expect(find.byKey(const Key('delegation_allow_b-qa')), findsOneWidget);

      // Toggle QA Bot into allowlist and save
      await tester.ensureVisible(find.byKey(const Key('delegation_allow_b-qa')));
      await tester.tap(find.byKey(const Key('delegation_allow_b-qa')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('save_bot_button')));
      await tester.pumpAndSettle();

      expect(botsRepo.lastUpdatedTools?.delegation, isTrue);
      expect(
        botsRepo.lastUpdatedTools?.delegationAllowedBotIds,
        containsAll(['b-backend', 'b-qa']),
      );
    });

    testWidgets('RoomFormDialog enforces >=2 participants and leader selection',
        (tester) async {
      final roomsRepo = _FakeRoomsRepo();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            botsRepositoryProvider.overrideWithValue(_FakeBotsRepo(_testBots)),
            roomsRepositoryProvider.overrideWithValue(roomsRepo),
            chatRepositoryProvider.overrideWithValue(_FakeChatRepo()),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: RoomFormDialog(bots: _testBots),
            ),
          ),
        ),
      );

      await tester.enterText(find.byKey(const Key('room_title_field')), 'Design');
      await tester.ensureVisible(find.byKey(const Key('room_bot_checkbox_b-alpha')));
      await tester.tap(find.byKey(const Key('room_bot_checkbox_b-alpha')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('save_room_button')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('room_form_error')), findsOneWidget);
      expect(find.textContaining('at least 2 bots'), findsOneWidget);

      // Select second bot and verify leader picker & workflow turn budget replace routing selector
      await tester.ensureVisible(find.byKey(const Key('room_bot_checkbox_b-backend')));
      await tester.tap(find.byKey(const Key('room_bot_checkbox_b-backend')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('room_leader_dropdown')), findsOneWidget);
      expect(find.byKey(const Key('room_workflow_max_turns_slider')), findsOneWidget);
      expect(find.byKey(const Key('room_routing_mode_selector')), findsNothing);
    });

    testWidgets('RoomSettingsSheet enforces >=2 participants on remove',
        (tester) async {
      final roomsRepo = _FakeRoomsRepo();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            botsRepositoryProvider.overrideWithValue(_FakeBotsRepo(_testBots)),
            roomsRepositoryProvider.overrideWithValue(roomsRepo),
            chatRepositoryProvider.overrideWithValue(_FakeChatRepo()),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: RoomSettingsSheet(room: _makeRoom(), allBots: _testBots),
            ),
          ),
        ),
      );

      await tester.tap(find.byKey(const Key('remove_participant_b-alpha')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('room_settings_error')), findsOneWidget);
      expect(find.textContaining('at least 2 participants'), findsOneWidget);
      expect(roomsRepo.lastRemovedBotId, isNull);
    });

    testWidgets('RoomComposerWidget shows @mention autocomplete and quotes multi-word bot names',
        (tester) async {
      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            home: Scaffold(
              body: RoomComposerWidget(
                roomId: 'r-1',
                participants: _makeRoom().participants,
                botMap: {for (final b in _testBots) b.id: b},
                isRunning: false,
                onSend: (_, _) async {},
                onStop: () {},
              ),
            ),
          ),
        ),
      );

      await tester.enterText(
        find.byKey(const Key('room_composer_text_field')),
        'Hi @',
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('mention_autocomplete_popup')), findsOneWidget);
      await tester.tap(find.byKey(const Key('mention_option_b-backend')));
      await tester.pumpAndSettle();

      final field = tester.widget<TextField>(
        find.byKey(const Key('room_composer_text_field')),
      );
      expect(field.controller?.text, 'Hi @"Backend Engineer" ');
    });

    testWidgets('RoomsScreen desktop >=840dp shows multi-pane layout, 409/400 banners, and Stop',
        (tester) async {
      tester.view.physicalSize = const Size(1280, 800);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);

      final roomsRepo = _FakeRoomsRepo(
        rooms: [_makeRoom()],
        messagesByRoom: {
          'r-1': [
            MessageModel(
              id: 'm-1',
              conversationId: 'r-1',
              userId: 'u-1',
              role: 'assistant',
              content: 'Alpha reply',
              status: 'complete',
              senderBotId: 'b-alpha',
              senderBotName: 'Alpha',
              seq: 1,
              createdAt: DateTime(2026),
              updatedAt: DateTime(2026),
            ),
          ],
        },
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            chatControllerProvider.overrideWith(_StubChat.new),
            botsRepositoryProvider.overrideWithValue(_FakeBotsRepo(_testBots)),
            roomsRepositoryProvider.overrideWithValue(roomsRepo),
            chatRepositoryProvider.overrideWithValue(_FakeChatRepo()),
          ],
          child: const MaterialApp(
            home: RoomsScreen(initialRoomId: 'r-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Multi-pane desktop shell
      expect(find.byKey(const Key('desktop_navigation_rail')), findsOneWidget);
      expect(find.byKey(const Key('rooms_list_sidebar')), findsOneWidget);
      expect(find.byKey(const Key('room_inspector_panel')), findsOneWidget);
      expect(find.text('Alpha reply'), findsOneWidget);

      // Simulate 409 conflict on send -> inline recovery banner with Stop button
      roomsRepo.nextSendError = const ApiException(
        message: 'Room run already in progress',
        statusCode: 409,
      );
      await tester.enterText(
        find.byKey(const Key('room_composer_text_field')),
        'hello',
      );
      await tester.tap(find.byKey(const Key('room_send_button')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('room_409_banner')), findsOneWidget);
      await tester.tap(find.byKey(const Key('room_409_stop_button')));
      await tester.pumpAndSettle();
      expect(roomsRepo.stopCalls, 1);
      expect(find.byKey(const Key('room_409_banner')), findsNothing);
    });

    testWidgets('RoomsScreen shows 400 banner when room has <2 participants',
        (tester) async {
      tester.view.physicalSize = const Size(1280, 800);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);

      final roomsRepo = _FakeRoomsRepo(
        rooms: [
          _makeRoom(
            participants: const [
              RoomParticipantModel(
                botId: 'b-alpha',
                position: 0,
                botName: 'Alpha',
              ),
            ],
          ),
        ],
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            chatControllerProvider.overrideWith(_StubChat.new),
            botsRepositoryProvider.overrideWithValue(_FakeBotsRepo(_testBots)),
            roomsRepositoryProvider.overrideWithValue(roomsRepo),
            chatRepositoryProvider.overrideWithValue(_FakeChatRepo()),
          ],
          child: const MaterialApp(
            home: RoomsScreen(initialRoomId: 'r-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('room_400_banner')), findsOneWidget);
      expect(find.byKey(const Key('room_400_add_bots_button')), findsOneWidget);
    });

    testWidgets('RoomsScreen mobile <840dp hides NavigationRail and inspector',
        (tester) async {
      tester.view.physicalSize = const Size(420, 800);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);

      final roomsRepo = _FakeRoomsRepo();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            chatControllerProvider.overrideWith(_StubChat.new),
            botsRepositoryProvider.overrideWithValue(_FakeBotsRepo(_testBots)),
            roomsRepositoryProvider.overrideWithValue(roomsRepo),
            chatRepositoryProvider.overrideWithValue(_FakeChatRepo()),
          ],
          child: const MaterialApp(
            home: RoomsScreen(initialRoomId: 'r-1'),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('desktop_navigation_rail')), findsNothing);
      expect(find.byKey(const Key('room_inspector_panel')), findsNothing);
    });
  });
}
