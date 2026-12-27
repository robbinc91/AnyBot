import 'package:anybot_app/core/auth/auth_models.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/core/sse/sse_event.dart';
import 'package:anybot_app/features/bots/bots_screen.dart';
import 'package:anybot_app/features/bots/data/bots_repository.dart';
import 'package:anybot_app/features/chat/data/chat_repository.dart';
import 'package:anybot_app/features/chat/models/bot.dart';
import 'package:anybot_app/features/chat/models/conversation.dart';
import 'package:anybot_app/features/chat/models/message.dart';
import 'package:anybot_app/features/chat/models/provider_info.dart';
import 'package:anybot_app/features/chat/models/tool_approval.dart';
import 'package:anybot_app/features/chat/widgets/management_action_card.dart';
import 'package:anybot_app/features/chat/widgets/message_bubble.dart';
import 'package:anybot_app/features/mcp/data/mcp_repository.dart';
import 'package:anybot_app/features/mcp/models/mcp_model.dart';
import 'package:anybot_app/features/providers/data/providers_repository.dart';
import 'package:anybot_app/features/providers/models/provider_models.dart';
import 'package:anybot_app/features/rooms/data/rooms_repository.dart';
import 'package:anybot_app/features/rooms/models/room_models.dart';
import 'package:anybot_app/features/rooms/rooms_screen.dart';
import 'package:anybot_app/features/rooms/state/rooms_controller.dart';
import 'package:anybot_app/features/rooms/utils/room_helpers.dart';
import 'package:anybot_app/features/rooms/widgets/room_form_dialog.dart';
import 'package:anybot_app/features/rooms/widgets/room_settings_sheet.dart';
import 'package:anybot_app/features/rooms/widgets/workflow_form_dialog.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

class _StubAuth extends AuthController {
  @override
  AuthSessionState build() => AuthSessionState(
        phase: AuthPhase.authenticated,
        serverUrl: 'http://192.168.1.10:8080',
        user: UserModel(
          id: 'u-1',
          email: 'user@example.com',
          username: 'user',
          role: 'user',
          isActive: true,
          mustChangePassword: false,
          timezone: 'UTC',
          createdAt: DateTime.utc(2026, 12, 27),
          updatedAt: DateTime.utc(2026, 12, 27),
        ),
      );
}

final _m5Bots = [
  const BotModel(
    id: 'b-default',
    userId: 'u-1',
    name: 'Main Bot',
    description: 'Default orchestrator',
    systemPrompt: 'Manage everything',
    isDefault: true,
  ),
  const BotModel(
    id: 'b-research',
    userId: 'u-1',
    name: 'Researcher',
    description: 'Finds facts',
    systemPrompt: 'Research',
    isDefault: false,
  ),
  const BotModel(
    id: 'b-writer',
    userId: 'u-1',
    name: 'Writer',
    description: 'Drafts docs',
    systemPrompt: 'Write',
    isDefault: false,
  ),
];

RoomModel _makeM5Room({
  String id = 'room-1',
  String title = 'Product Team',
  String? leaderBotId = 'b-default',
  int workflowMaxTurns = 20,
}) {
  final now = DateTime.utc(2026, 12, 27);
  return RoomModel(
    id: id,
    userId: 'u-1',
    title: title,
    routingMode: 'leader',
    leaderBotId: leaderBotId,
    workflowMaxTurns: workflowMaxTurns,
    participants: const [
      RoomParticipantModel(botId: 'b-default', position: 0, botName: 'Main Bot'),
      RoomParticipantModel(botId: 'b-research', position: 1, botName: 'Researcher'),
      RoomParticipantModel(botId: 'b-writer', position: 2, botName: 'Writer'),
    ],
    createdAt: now,
    updatedAt: now,
  );
}

WorkflowModel _makeWorkflow({
  String id = 'wf-1',
  String roomId = 'room-1',
  String name = 'Research Pipeline',
  bool isDefault = true,
}) {
  final now = DateTime.utc(2026, 12, 27);
  return WorkflowModel(
    id: id,
    userId: 'u-1',
    roomId: roomId,
    name: name,
    description: 'Research then draft',
    rules: 'Cite all sources',
    isDefault: isDefault,
    steps: const [
      WorkflowStepModel(
        id: 'step-uuid-1',
        title: 'Gather facts',
        botIds: ['b-research'],
        instructions: 'Find primary sources',
        mode: 'sequential',
      ),
      WorkflowStepModel(
        id: 'step-uuid-2',
        title: 'Draft report',
        botIds: ['b-research', 'b-writer'],
        instructions: 'Draft in parallel',
        mode: 'parallel',
      ),
    ],
    createdAt: now,
    updatedAt: now,
  );
}

class _M5FakeBotsRepo extends BotsRepository {
  _M5FakeBotsRepo(this.bots) : super(Dio());
  List<BotModel> bots;
  int listBotsCalls = 0;

  @override
  Future<List<BotModel>> listBots() async {
    listBotsCalls++;
    return bots;
  }
}

class _M5FakeProvidersRepo extends ProvidersRepository {
  _M5FakeProvidersRepo() : super(Dio());

  @override
  Future<List<ProviderModel>> listProviders() async => const [];
}

class _M5FakeMcpRepo extends McpRepository {
  _M5FakeMcpRepo() : super(Dio());

  @override
  Future<List<McpServerModel>> listServers() async => const [];
}

class _M5FakeChatRepo extends ChatRepository {
  _M5FakeChatRepo({this.bots = const []}) : super(Dio());
  List<BotModel> bots;
  int listBotsCalls = 0;

  @override
  Future<List<BotModel>> listBots() async {
    listBotsCalls++;
    return bots;
  }

  @override
  Future<List<ProviderSummary>> listProviders() async => const [];

  @override
  Future<List<ConversationModel>> listConversations({
    String? botId,
    String? query,
    int limit = 50,
  }) async =>
      const [];

  @override
  Future<List<ToolApprovalModel>> listApprovals({String? status}) async =>
      const [];
}

class _M5FakeRoomsRepo extends RoomsRepository {
  _M5FakeRoomsRepo({
    List<RoomModel>? initialRooms,
    List<WorkflowModel>? initialWorkflows,
  })  : rooms = initialRooms ?? [_makeM5Room()],
        workflows = initialWorkflows ?? [_makeWorkflow()],
        super(Dio());

  List<RoomModel> rooms;
  List<WorkflowModel> workflows;

  int listRoomsCalls = 0;
  int listWorkflowsCalls = 0;
  String? lastCreatedLeaderBotId;
  int? lastCreatedWorkflowMaxTurns;
  WorkflowModel? lastCreatedWorkflow;
  WorkflowModel? lastUpdatedWorkflow;
  String? lastDeletedWorkflowId;

  @override
  Future<List<RoomModel>> listRooms() async {
    listRoomsCalls++;
    return rooms;
  }

  @override
  Future<RoomModel> getRoom(String roomId) async =>
      rooms.firstWhere((r) => r.id == roomId, orElse: () => rooms.first);

  @override
  Future<List<MessageModel>> listRoomMessages(
    String roomId, {
    int? afterSeq,
    int limit = 100,
  }) async =>
      const [];

  @override
  Future<List<DelegationRecordModel>> listConversationDelegations(
    String conversationId,
  ) async =>
      const [];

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
    lastCreatedLeaderBotId = leaderBotId;
    lastCreatedWorkflowMaxTurns = workflowMaxTurns;
    final created = _makeM5Room(
      id: 'room-created',
      title: title,
      leaderBotId: leaderBotId,
      workflowMaxTurns: workflowMaxTurns,
    );
    rooms = [created, ...rooms];
    return created;
  }

  @override
  Future<List<WorkflowModel>> listWorkflows(String roomId) async {
    listWorkflowsCalls++;
    return workflows.where((w) => w.roomId == roomId).toList();
  }

  @override
  Future<WorkflowModel> createWorkflow(
    String roomId, {
    required String name,
    String description = '',
    String rules = '',
    bool isDefault = false,
    required List<WorkflowStepModel> steps,
  }) async {
    final now = DateTime.utc(2026, 12, 27);
    final created = WorkflowModel(
      id: 'wf-new',
      userId: 'u-1',
      roomId: roomId,
      name: name,
      description: description,
      rules: rules,
      isDefault: isDefault,
      steps: steps,
      createdAt: now,
      updatedAt: now,
    );
    lastCreatedWorkflow = created;
    workflows = [
      ...workflows.map((w) => isDefault ? w.copyWith(isDefault: false) : w),
      created,
    ];
    return created;
  }

  @override
  Future<WorkflowModel> updateWorkflow(
    String workflowId, {
    String? name,
    String? description,
    String? rules,
    bool? isDefault,
    List<WorkflowStepModel>? steps,
  }) async {
    final existing = workflows.firstWhere((w) => w.id == workflowId);
    final updated = existing.copyWith(
      name: name,
      description: description,
      rules: rules,
      isDefault: isDefault,
      steps: steps,
    );
    lastUpdatedWorkflow = updated;
    workflows = workflows
        .map((w) => w.id == workflowId ? updated : w)
        .toList();
    return updated;
  }

  @override
  Future<void> deleteWorkflow(String workflowId) async {
    lastDeletedWorkflowId = workflowId;
    workflows = workflows.where((w) => w.id != workflowId).toList();
  }


}

class _FixedRoomsController extends RoomsController {
  _FixedRoomsController(this._initial);
  final RoomsState _initial;

  @override
  RoomsState build() => _initial;

  @override
  Future<void> loadRooms({String? selectRoomId}) async {}
}

void main() {
  group('M5 models, helpers & SSE parsing', () {
    test('all 16 management tools including update_group have metadata and summaries', () {
      const expectedTools = [
        'list_bots',
        'inspect_bot',
        'list_groups',
        'inspect_group',
        'list_workflows',
        'create_bot',
        'update_bot',
        'delete_bot',
        'create_group',
        'update_group',
        'add_group_member',
        'remove_group_member',
        'set_group_leader',
        'create_workflow',
        'update_workflow',
        'delete_workflow',
      ];
      expect(kManagementToolMeta.length, 16);
      for (final tool in expectedTools) {
        expect(isManagementTool(tool), isTrue, reason: 'Missing $tool');
        expect(getManagementToolMeta(tool)?.label.isNotEmpty, isTrue);
      }
      expect(isManagementTool('web_search'), isFalse);

      expect(
        summarizeManagementAction('update_group', {'title': 'Core Team'}),
        'Group: Core Team',
      );
      expect(
        summarizeManagementAction('set_group_leader', {
          'group': 'Core Team',
          'leader': 'Researcher',
        }),
        'Researcher → Core Team',
      );
      expect(
        summarizeManagementAction('create_workflow', {
          'name': 'Sprint',
          'steps': [
            {'title': 'Plan'},
            {'title': 'Build'},
          ],
        }),
        'Workflow: Sprint (2 steps)',
      );
    });

    test('formatStepLabel converts 0-based step index to 1-based display (§17.6 #17)', () {
      expect(formatStepLabel(0, 'Research'), 'Step 1 · Research');
      expect(formatStepLabel(2, ''), 'Step 3');
      expect(formatStepLabel(null, 'Ad-hoc'), 'Ad-hoc');
      expect(formatStepLabel(null, null), isNull);
    });

    test('RoomModel effectiveLeaderBotId falls back leader -> coordinator -> first participant', () {
      final r1 = RoomModel.fromJson({
        'id': 'r-1',
        'user_id': 'u-1',
        'title': 'T1',
        'routing_mode': 'leader',
        'leader_bot_id': 'b-writer',
        'coordinator_bot_id': 'b-research',
        'workflow_max_turns': 35,
        'participants': [
          {'bot_id': 'b-default', 'position': 0},
          {'bot_id': 'b-writer', 'position': 1},
        ],
      });
      expect(getRoomLeaderBotId(r1), 'b-writer');
      expect(r1.workflowMaxTurns, 35);

      final r2 = RoomModel.fromJson({
        'id': 'r-2',
        'user_id': 'u-1',
        'title': 'T2',
        'coordinator_bot_id': 'b-research',
        'participants': [
          {'bot_id': 'b-default', 'position': 0},
          {'bot_id': 'b-research', 'position': 1},
        ],
      });
      expect(getRoomLeaderBotId(r2), 'b-research');

      final r3 = RoomModel.fromJson({
        'id': 'r-3',
        'user_id': 'u-1',
        'title': 'T3',
        'participants': [
          {'bot_id': 'b-writer', 'position': 2},
          {'bot_id': 'b-research', 'position': 0},
        ],
      });
      expect(getRoomLeaderBotId(r3), 'b-research');
    });

    test('parses workflow_start, workflow_step_start/end, team_role_update, workspace_changed', () {
      final wfStart = SseEvent.parse(
        eventType: 'workflow_start',
        id: '10',
        data: '{"workflow_id":"wf-1","workflow_name":"Pipeline","total_steps":2}',
      );
      expect(wfStart, isA<SseWorkflowStartEvent>());
      expect((wfStart as SseWorkflowStartEvent).totalSteps, 2);

      final stepStart = SseEvent.parse(
        eventType: 'workflow_step_start',
        id: '11',
        data: '{"workflow_id":"wf-1","step_index":0,"step_title":"Research","mode":"parallel","bot_ids":["b-research","b-writer"]}',
      );
      expect(stepStart, isA<SseWorkflowStepStartEvent>());
      expect((stepStart as SseWorkflowStepStartEvent).mode, 'parallel');
      expect(stepStart.botIds, ['b-research', 'b-writer']);

      final stepEnd = SseEvent.parse(
        eventType: 'workflow_step_end',
        id: '12',
        data: '{"workflow_id":"wf-1","step_index":0,"status":"completed"}',
      );
      expect(stepEnd, isA<SseWorkflowStepEndEvent>());
      expect((stepEnd as SseWorkflowStepEndEvent).status, 'completed');

      final roleUpd = SseEvent.parse(
        eventType: 'team_role_update',
        id: '13',
        data: '{"message_id":"m-1","team_role":"final_answer"}',
      );
      expect(roleUpd, isA<SseTeamRoleUpdateEvent>());
      expect((roleUpd as SseTeamRoleUpdateEvent).teamRole, 'final_answer');

      final wsChanged = SseEvent.parse(
        eventType: 'workspace_changed',
        id: '14',
        data: '{"entity":"workflow","action":"created","id":"wf-2"}',
      );
      expect(wsChanged, isA<SseWorkspaceChangedEvent>());
      expect((wsChanged as SseWorkspaceChangedEvent).entity, 'workflow');
      expect(wsChanged.targetId, 'wf-2');
    });

    test('applyRoomSseEvent handles parallel streams keyed by message_id, workflow progress, team_role_update, and room-level notices', () {
      var messages = <MessageModel>[];
      var delegations = <String, DelegationRecordModel>{};
      String? activeMsgId;
      ActiveTurnInfo? activeTurn;
      var activeTurns = <String, ActiveTurnInfo>{};
      ActiveWorkflowState? activeWorkflow;
      var roomNotices = <String>[];
      var seq = 0;

      void dispatch(SseEvent evt) {
        final r = applyRoomSseEvent(
          messages: messages,
          delegationsById: delegations,
          event: evt,
          roomId: 'room-1',
          userId: 'u-1',
          activeMessageId: activeMsgId,
          activeTurn: activeTurn,
          activeTurns: activeTurns,
          activeWorkflow: activeWorkflow,
          roomNotices: roomNotices,
          lastRunSeq: seq,
          isReattach: false,
        );
        messages = r.messages;
        delegations = r.delegationsById;
        activeMsgId = r.activeMessageId;
        activeTurn = r.clearActiveTurn ? null : (r.activeTurn ?? activeTurn);
        activeTurns = r.clearActiveTurn ? const {} : r.activeTurns;
        activeWorkflow = r.activeWorkflow;
        roomNotices = r.roomNotices;
        seq = r.lastRunSeq ?? seq;
      }

      // Leader plan turn that gets relabeled to final_answer
      dispatch(const SseTurnStartEvent(
        seq: 1,
        botId: 'b-default',
        botName: 'Main Bot',
        turnIndex: 1,
        maxTurns: 20,
        teamRole: 'leader_plan',
      ));
      dispatch(const SseMessageStartEvent(
        seq: 2,
        conversationId: 'room-1',
        messageId: 'm-plan',
        botId: 'b-default',
        botName: 'Main Bot',
        teamRole: 'leader_plan',
      ));
      dispatch(const SseTokenEvent(seq: 3, messageId: 'm-plan', delta: 'Plan...'));
      dispatch(const SseMessageEndEvent(
        seq: 4,
        messageId: 'm-plan',
        finishReason: 'stop',
        botId: 'b-default',
      ));
      dispatch(const SseTeamRoleUpdateEvent(
        seq: 5,
        messageId: 'm-plan',
        teamRole: 'final_answer',
      ));
      expect(messages.first.teamRole, 'final_answer');

      // Workflow start + parallel step with two concurrent member streams
      dispatch(const SseWorkflowStartEvent(
        seq: 6,
        workflowId: 'wf-1',
        workflowName: 'Research Pipeline',
        totalSteps: 2,
      ));
      dispatch(const SseWorkflowStepStartEvent(
        seq: 7,
        workflowId: 'wf-1',
        stepIndex: 0,
        stepTitle: 'Parallel Research',
        mode: 'parallel',
        botIds: ['b-research', 'b-writer'],
      ));
      dispatch(const SseTurnStartEvent(
        seq: 8,
        botId: 'b-research',
        botName: 'Researcher',
        turnIndex: 2,
        maxTurns: 20,
        teamRole: 'member',
        workflowId: 'wf-1',
        workflowStepIndex: 0,
        workflowStepTitle: 'Parallel Research',
      ));
      dispatch(const SseTurnStartEvent(
        seq: 9,
        botId: 'b-writer',
        botName: 'Writer',
        turnIndex: 3,
        maxTurns: 20,
        teamRole: 'member',
        workflowId: 'wf-1',
        workflowStepIndex: 0,
        workflowStepTitle: 'Parallel Research',
      ));
      expect(activeTurns.length, 2);

      dispatch(const SseMessageStartEvent(
        seq: 10,
        conversationId: 'room-1',
        messageId: 'm-a',
        botId: 'b-research',
        botName: 'Researcher',
      ));
      dispatch(const SseMessageStartEvent(
        seq: 11,
        conversationId: 'room-1',
        messageId: 'm-b',
        botId: 'b-writer',
        botName: 'Writer',
      ));
      // Interleaved tokens keyed by message_id
      dispatch(const SseTokenEvent(seq: 12, messageId: 'm-a', delta: 'Facts '));
      dispatch(const SseTokenEvent(seq: 13, messageId: 'm-b', delta: 'Draft '));
      dispatch(const SseTokenEvent(seq: 14, messageId: 'm-a', delta: 'ready.'));
      dispatch(const SseTokenEvent(seq: 15, messageId: 'm-b', delta: 'done.'));

      // Room-level notice without message_id
      dispatch(const SseNoticeEvent(
        seq: 16,
        message: 'Skipped removed bot in step 2.',
      ));
      expect(roomNotices, ['Skipped removed bot in step 2.']);

      // Ending m-a keeps b-writer active
      dispatch(const SseMessageEndEvent(
        seq: 17,
        messageId: 'm-a',
        finishReason: 'stop',
        botId: 'b-research',
      ));
      expect(activeTurns.keys, ['b-writer']);

      dispatch(const SseMessageEndEvent(
        seq: 18,
        messageId: 'm-b',
        finishReason: 'stop',
        botId: 'b-writer',
      ));
      expect(activeTurns, isEmpty);

      dispatch(const SseWorkflowStepEndEvent(
        seq: 19,
        workflowId: 'wf-1',
        stepIndex: 0,
        status: 'completed',
      ));
      dispatch(const SseRoomRunEndEvent(
        seq: 20,
        roomId: 'room-1',
        turnsExecuted: 3,
        stopped: false,
        status: 'completed',
      ));

      final msgA = messages.firstWhere((m) => m.id == 'm-a');
      final msgB = messages.firstWhere((m) => m.id == 'm-b');
      expect(msgA.content, 'Facts ready.');
      expect(msgA.workflowStepIndex, 0);
      expect(msgA.workflowStepTitle, 'Parallel Research');
      expect(msgB.content, 'Draft done.');
      expect(activeWorkflow?.finished, isTrue);
      expect(activeWorkflow?.steps.first.status, 'completed');
    });

    test('workspace_changed refreshes bots, rooms, and workflows in RoomsController and ChatController', () async {
      final botsRepo = _M5FakeBotsRepo(_m5Bots);
      final roomsRepo = _M5FakeRoomsRepo();
      final chatRepo = _M5FakeChatRepo(bots: _m5Bots);

      final container = ProviderContainer(
        overrides: [
          authControllerProvider.overrideWith(_StubAuth.new),
          botsRepositoryProvider.overrideWithValue(botsRepo),
          roomsRepositoryProvider.overrideWithValue(roomsRepo),
          chatRepositoryProvider.overrideWithValue(chatRepo),
        ],
      );
      addTearDown(container.dispose);

      final roomsCtrl = container.read(roomsControllerProvider.notifier);
      await roomsCtrl.loadRooms(selectRoomId: 'room-1');
      final initialBotsCalls = botsRepo.listBotsCalls;
      final initialRoomsCalls = roomsRepo.listRoomsCalls;
      final initialWfCalls = roomsRepo.listWorkflowsCalls;

      await roomsCtrl.handleWorkspaceChanged(
        const SseWorkspaceChangedEvent(
          entity: 'bot',
          action: 'created',
          targetId: 'b-new',
        ),
      );
      expect(botsRepo.listBotsCalls, greaterThan(initialBotsCalls));
      expect(roomsRepo.listRoomsCalls, greaterThan(initialRoomsCalls));
      expect(chatRepo.listBotsCalls, greaterThan(0));

      await roomsCtrl.handleWorkspaceChanged(
        const SseWorkspaceChangedEvent(
          entity: 'workflow',
          action: 'created',
          targetId: 'wf-2',
        ),
      );
      expect(roomsRepo.listWorkflowsCalls, greaterThan(initialWfCalls));
    });
  });

  group('M5 widget tests', () {
    testWidgets('BotsScreen shows Default badge and hides delete for default bot', (tester) async {
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            botsRepositoryProvider.overrideWithValue(_M5FakeBotsRepo(_m5Bots)),
            providersRepositoryProvider.overrideWithValue(_M5FakeProvidersRepo()),
            mcpRepositoryProvider.overrideWithValue(_M5FakeMcpRepo()),
            chatRepositoryProvider.overrideWithValue(_M5FakeChatRepo(bots: _m5Bots)),
          ],
          child: const MaterialApp(home: BotsScreen()),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('default_bot_badge_b-default')), findsOneWidget);
      expect(find.byKey(const Key('delete_bot_b-default')), findsNothing);
      expect(find.byKey(const Key('delete_bot_b-research')), findsOneWidget);
    });

    testWidgets('MessageBubble renders leader crown, step label, leader_plan, highlighted final_answer, and ManagementActionCard Approve/Deny', (tester) async {
      String? approvedId;
      String? deniedId;
      final now = DateTime.utc(2026, 12, 27);

      final memberMsg = MessageModel(
        id: 'm-member',
        conversationId: 'room-1',
        userId: 'u-1',
        role: 'assistant',
        content: 'Research findings.',
        status: 'complete',
        senderBotId: 'b-research',
        senderBotName: 'Researcher',
        teamRole: 'member',
        workflowStepIndex: 0,
        workflowStepTitle: 'Gather facts',
        seq: 1,
        createdAt: now,
        updatedAt: now,
      );

      final finalMsg = MessageModel(
        id: 'm-final',
        conversationId: 'room-1',
        userId: 'u-1',
        role: 'assistant',
        content: 'Here is the final answer.',
        status: 'complete',
        senderBotId: 'b-default',
        senderBotName: 'Main Bot',
        teamRole: 'final_answer',
        toolCalls: const [
          ToolCallItem(
            id: 'tc-mgmt-1',
            name: 'update_group',
            arguments: {'title': 'Product Team'},
            status: 'awaiting_approval',
            approvalId: 'ap-mgmt-1',
          ),
        ],
        seq: 2,
        createdAt: now,
        updatedAt: now,
      );

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: ListView(
              children: [
                MessageBubble(
                  message: memberMsg,
                  showSpeakerHeader: true,
                  isLeader: false,
                ),
                MessageBubble(
                  message: finalMsg,
                  showSpeakerHeader: true,
                  isLeader: true,
                  onApproveTool: (id) => approvedId = id,
                  onDenyTool: (id) => deniedId = id,
                ),
              ],
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // 0-based index 0 rendered as Step 1
      expect(find.text('Step 1 · Gather facts'), findsOneWidget);
      expect(find.byKey(const Key('leader_crown_m-final')), findsOneWidget);
      expect(find.byKey(const Key('final_answer_badge_m-final')), findsOneWidget);
      expect(find.text('Final Answer'), findsOneWidget);

      // ManagementActionCard for update_group with Approve/Deny
      expect(find.byType(ManagementActionCard), findsOneWidget);
      expect(find.text('Update Group'), findsOneWidget);
      expect(find.text('Group: Product Team'), findsOneWidget);

      await tester.tap(find.byKey(const Key('mgmt_approve_ap-mgmt-1')));
      expect(approvedId, 'ap-mgmt-1');
      await tester.tap(find.byKey(const Key('mgmt_deny_ap-mgmt-1')));
      expect(deniedId, 'ap-mgmt-1');
    });

    testWidgets('RoomFormDialog submits leader_bot_id and workflow_max_turns', (tester) async {
      final roomsRepo = _M5FakeRoomsRepo();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            botsRepositoryProvider.overrideWithValue(_M5FakeBotsRepo(_m5Bots)),
            roomsRepositoryProvider.overrideWithValue(roomsRepo),
            chatRepositoryProvider.overrideWithValue(_M5FakeChatRepo(bots: _m5Bots)),
          ],
          child: MaterialApp(
            home: Scaffold(body: RoomFormDialog(bots: _m5Bots)),
          ),
        ),
      );

      await tester.enterText(find.byKey(const Key('room_title_field')), 'Ops Team');
      await tester.tap(find.byKey(const Key('room_bot_checkbox_b-default')));
      await tester.tap(find.byKey(const Key('room_bot_checkbox_b-research')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('room_leader_dropdown')), findsOneWidget);
      expect(find.byKey(const Key('room_workflow_max_turns_slider')), findsOneWidget);

      await tester.tap(find.byKey(const Key('save_room_button')));
      await tester.pumpAndSettle();

      expect(roomsRepo.lastCreatedLeaderBotId, 'b-default');
      expect(roomsRepo.lastCreatedWorkflowMaxTurns, 20);
    });

    testWidgets('WorkflowFormDialog validates and creates workflow with ordered steps and parallel mode', (tester) async {
      final roomsRepo = _M5FakeRoomsRepo();
      final participants = const [
        ResolvedParticipant(botId: 'b-default', name: 'Main Bot', position: 0),
        ResolvedParticipant(botId: 'b-research', name: 'Researcher', position: 1),
        ResolvedParticipant(botId: 'b-writer', name: 'Writer', position: 2),
      ];

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            botsRepositoryProvider.overrideWithValue(_M5FakeBotsRepo(_m5Bots)),
            roomsRepositoryProvider.overrideWithValue(roomsRepo),
            chatRepositoryProvider.overrideWithValue(_M5FakeChatRepo(bots: _m5Bots)),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: WorkflowFormDialog(
                roomId: 'room-1',
                participants: participants,
              ),
            ),
          ),
        ),
      );

      // Empty name validation
      await tester.tap(find.byKey(const Key('save_workflow_button')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('workflow_form_error')), findsOneWidget);

      // Fill name, step 1 title, switch to parallel, select second bot, set default
      await tester.enterText(
        find.byKey(const Key('workflow_name_field')),
        'Release Flow',
      );
      await tester.enterText(
        find.byKey(const Key('workflow_step_title_0')),
        'Parallel Check',
      );
      await tester.ensureVisible(find.byKey(const Key('workflow_step_mode_0')));
      await tester.tap(find.text('Parallel'));
      await tester.pumpAndSettle();
      await tester.ensureVisible(
        find.byKey(const Key('workflow_step_0_bot_b-research')),
      );
      await tester.tap(find.byKey(const Key('workflow_step_0_bot_b-research')));
      await tester.pumpAndSettle();
      await tester.ensureVisible(
        find.byKey(const Key('workflow_default_checkbox')),
      );
      await tester.tap(find.byKey(const Key('workflow_default_checkbox')));
      await tester.pumpAndSettle();

      await tester.tap(find.byKey(const Key('save_workflow_button')));
      await tester.pumpAndSettle();

      expect(roomsRepo.lastCreatedWorkflow, isNotNull);
      expect(roomsRepo.lastCreatedWorkflow!.name, 'Release Flow');
      expect(roomsRepo.lastCreatedWorkflow!.isDefault, isTrue);
      expect(roomsRepo.lastCreatedWorkflow!.steps.length, 1);
      expect(roomsRepo.lastCreatedWorkflow!.steps.first.mode, 'parallel');
      expect(roomsRepo.lastCreatedWorkflow!.steps.first.id.isNotEmpty, isTrue);
      expect(
        roomsRepo.lastCreatedWorkflow!.steps.first.botIds,
        containsAll(['b-default', 'b-research']),
      );
    });

    testWidgets('RoomSettingsSheet displays Leader badge and lists/deletes workflows', (tester) async {
      final roomsRepo = _M5FakeRoomsRepo();
      final room = _makeM5Room();
      final wf = _makeWorkflow();

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            botsRepositoryProvider.overrideWithValue(_M5FakeBotsRepo(_m5Bots)),
            roomsRepositoryProvider.overrideWithValue(roomsRepo),
            chatRepositoryProvider.overrideWithValue(_M5FakeChatRepo(bots: _m5Bots)),
            roomsControllerProvider.overrideWith(
              () => _FixedRoomsController(
                RoomsState(
                  rooms: [room],
                  bots: _m5Bots,
                  selectedRoomId: room.id,
                  workflows: [wf],
                ),
              ),
            ),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: RoomSettingsSheet(room: room, allBots: _m5Bots),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('participant_leader_badge_b-default')), findsOneWidget);
      expect(find.byKey(const Key('workflow_item_wf-1')), findsOneWidget);
      expect(find.text('Research Pipeline'), findsOneWidget);
      expect(find.byKey(const Key('new_workflow_button')), findsOneWidget);

      await tester.ensureVisible(find.byKey(const Key('delete_workflow_wf-1')));
      await tester.tap(find.byKey(const Key('delete_workflow_wf-1')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('confirm_delete_workflow_button')));
      await tester.pumpAndSettle();

      expect(roomsRepo.lastDeletedWorkflowId, 'wf-1');
    });

    testWidgets('RoomsScreen desktop >=840dp and mobile <840dp render workflow progress, parallel turns, room notices, and leader badge', (tester) async {
      final room = _makeM5Room();
      final wf = _makeWorkflow();
      final fixedState = RoomsState(
        rooms: [room],
        bots: _m5Bots,
        selectedRoomId: room.id,
        workflows: [wf],
        isRunning: true,
        activeTurns: const {
          'b-research': ActiveTurnInfo(
            botId: 'b-research',
            botName: 'Researcher',
            turnIndex: 2,
            maxTurns: 20,
          ),
          'b-writer': ActiveTurnInfo(
            botId: 'b-writer',
            botName: 'Writer',
            turnIndex: 3,
            maxTurns: 20,
          ),
        },
        activeWorkflow: const ActiveWorkflowState(
          workflowId: 'wf-1',
          workflowName: 'Research Pipeline',
          totalSteps: 2,
          steps: [
            ActiveWorkflowStepState(
              stepIndex: 0,
              stepTitle: 'Gather facts',
              mode: 'parallel',
              botIds: ['b-research', 'b-writer'],
              status: 'running',
            ),
          ],
        ),
        roomNotices: const ['Budget notice: 18 turns remaining.'],
      );

      // Desktop >=840dp
      tester.view.physicalSize = const Size(1280, 800);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuth.new),
            roomsControllerProvider.overrideWith(
              () => _FixedRoomsController(fixedState),
            ),
          ],
          child: const MaterialApp(home: RoomsScreen(initialRoomId: 'room-1')),
        ),
      );
      await tester.pump();

      expect(find.byKey(const Key('workflow_progress_banner')), findsOneWidget);
      expect(find.text('Step 1 · Gather facts'), findsOneWidget);
      expect(find.byKey(const Key('room_active_turn_banner')), findsOneWidget);
      expect(find.textContaining('are responding in parallel'), findsOneWidget);
      expect(find.byKey(const Key('room_notices_banner')), findsOneWidget);
      expect(find.text('Budget notice: 18 turns remaining.'), findsOneWidget);
      expect(find.byKey(const Key('room_inspector_panel')), findsOneWidget);
      expect(find.textContaining('Leader: Main Bot'), findsOneWidget);

      // Mobile <840dp
      tester.view.physicalSize = const Size(400, 800);
      await tester.pump();

      expect(find.byKey(const Key('room_inspector_panel')), findsNothing);
      expect(find.byKey(const Key('workflow_progress_banner')), findsOneWidget);
      expect(find.byKey(const Key('room_notices_banner')), findsOneWidget);
    });
  });
}
