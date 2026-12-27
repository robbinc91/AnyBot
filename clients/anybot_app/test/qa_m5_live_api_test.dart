import 'dart:io';

import 'package:anybot_app/core/api/api_client.dart';
import 'package:anybot_app/core/api/api_error.dart';
import 'package:anybot_app/core/auth/auth_repository.dart';
import 'package:anybot_app/core/sse/sse_event.dart';
import 'package:anybot_app/core/storage/secure_token_store.dart';
import 'package:anybot_app/features/bots/data/bots_repository.dart';
import 'package:anybot_app/features/chat/data/chat_repository.dart';
import 'package:anybot_app/features/chat/models/bot.dart';
import 'package:anybot_app/features/providers/data/providers_repository.dart';
import 'package:anybot_app/features/rooms/data/rooms_repository.dart';
import 'package:anybot_app/features/rooms/models/room_models.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

/// Layer 4 — Flutter Live API & SSE Verification Suite for Milestone 5 (AC-14.1–14.14).
///
/// Run against a fresh AnyBot M5 stack:
///   flutter test test/qa_m5_live_api_test.dart \
///     --dart-define=ANYBOT_LIVE_URL=http://127.0.0.1:18085 \
///     --dart-define=ANYBOT_MOCK_LLM_HOST=http://127.0.0.1:18995 \
///     --dart-define=ANYBOT_MOCK_LLM_INTERNAL=http://mock-llm:18999/v1
const _liveUrl = String.fromEnvironment('ANYBOT_LIVE_URL', defaultValue: '');
const _mockLlmInternal = String.fromEnvironment(
  'ANYBOT_MOCK_LLM_INTERNAL',
  defaultValue: 'http://mock-llm:18999/v1',
);
const _mockLlmHost = String.fromEnvironment(
  'ANYBOT_MOCK_LLM_HOST',
  defaultValue: 'http://127.0.0.1:18995',
);

Future<void> _postMock(String path, Map<String, dynamic> body) async {
  final dio = Dio();
  await dio.post('$_mockLlmHost$path', data: body);
  dio.close();
}

void main() {
  final shouldSkip = _liveUrl.isEmpty;

  setUpAll(() {
    HttpOverrides.global = null;
  });

  group('M5 L4 Live-API & SSE Integration (Flutter client)', () {
    late MemoryTokenStore store;
    late Dio dio;
    late AuthRepository auth;
    late ProvidersRepository provRepo;
    late BotsRepository botsRepo;
    late ChatRepository chatRepo;
    late RoomsRepository roomsRepo;

    String? provId;
    String? defaultBotId;
    String? leaderId;
    String? devId;
    String? revId;
    String? roomId;
    String? wfId;

    test('01. Setup admin, provider, default bot 409 guard & duplicate', () async {
      await _postMock('/_qa/reset', {});
      store = MemoryTokenStore();
      dio = createAnyBotDio(baseUrl: _liveUrl, tokenStore: store, onSessionExpired: () {});
      auth = AuthRepository(dio);
      provRepo = ProvidersRepository(dio);
      botsRepo = BotsRepository(dio);
      chatRepo = ChatRepository(dio);
      roomsRepo = RoomsRepository(dio);

      final tok = await auth.setupAdmin(
        email: 'fl-m5-qa@example.com',
        username: 'fl_m5_qa_admin',
        password: 'AdminStr0ng!Pass5',
      );
      await store.saveTokens(
        accessToken: tok.accessToken,
        refreshToken: tok.refreshToken,
      );

      final prov = await provRepo.createProvider(
        name: 'FL M5 Mock',
        type: 'openai-compatible',
        scope: 'server',
        baseUrl: _mockLlmInternal,
        apiKey: 'sk-fl-m5-key',
      );
      provId = prov.id;

      final bots = await botsRepo.listBots();
      final defBot = bots.firstWhere((b) => b.isDefault);
      defaultBotId = defBot.id;

      // Default bot cannot be deleted -> 409
      await expectLater(
        botsRepo.deleteBot(defBot.id),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 'status', 409)),
      );

      // Duplicating default bot creates ordinary bot
      final dup = await botsRepo.duplicateBot(defBot.id);
      expect(dup.isDefault, isFalse);
      await botsRepo.deleteBot(dup.id);

      await botsRepo.updateBot(
        defBot.id,
        providerId: provId,
        modelId: 'gpt-4o-mock',
        systemPrompt: 'SYS_FL_M5_DEF',
        executionPolicy: 'auto_all',
      );
    }, skip: shouldSkip);

    test('02. Default bot create_bot emits SseWorkspaceChangedEvent', () async {
      await _postMock('/_qa/reset', {});
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_M5_DEF',
        'match': 'FL_CREATE_BOT',
        'steps': [
          {
            'tool_calls': [
              {
                'id': 'flcb1',
                'name': 'create_bot',
                'arguments': {'name': 'FlCreatedBot', 'system_prompt': 'SYS_FL_CREATED'},
              },
            ],
          },
          {'text': 'FL_CREATED_DONE'},
        ],
      });

      final conv = await chatRepo.createConversation(botId: defaultBotId!);
      final events = await chatRepo
          .sendMessageStream(conversationId: conv.id, content: 'FL_CREATE_BOT')
          .toList();
      final wsEvents = events.whereType<SseWorkspaceChangedEvent>().toList();
      expect(wsEvents, isNotEmpty);
      expect(wsEvents.any((e) => e.entity == 'bot' && e.action == 'created'), isTrue);

      final bots = await botsRepo.listBots();
      expect(bots.any((b) => b.name == 'FlCreatedBot'), isTrue);
    }, skip: shouldSkip);

    test('03. RoomsRepository leader routing & Workflow CRUD', () async {
      final leader = await botsRepo.createBot(
        name: 'FlM5Leader',
        systemPrompt: 'SYS_FL_M5_LEAD',
        providerId: provId,
        modelId: 'gpt-4o-mock',
        enabledTools: const EnabledToolsModel(),
        executionPolicy: 'safe_reads_auto',
      );
      final dev = await botsRepo.createBot(
        name: 'FlM5Dev',
        systemPrompt: 'SYS_FL_M5_DEV',
        providerId: provId,
        modelId: 'gpt-4o-mock',
        enabledTools: const EnabledToolsModel(),
        executionPolicy: 'safe_reads_auto',
      );
      final rev = await botsRepo.createBot(
        name: 'FlM5Rev',
        systemPrompt: 'SYS_FL_M5_REV',
        providerId: provId,
        modelId: 'gpt-4o-mock',
        enabledTools: const EnabledToolsModel(),
        executionPolicy: 'safe_reads_auto',
      );
      leaderId = leader.id;
      devId = dev.id;
      revId = rev.id;

      final room = await roomsRepo.createRoom(
        title: 'Flutter M5 Team',
        botIds: [leaderId!, devId!, revId!],
        leaderBotId: leaderId,
        workflowMaxTurns: 12,
      );
      roomId = room.id;
      expect(room.routingMode, 'leader');
      expect(room.leaderBotId, leaderId);
      expect(room.workflowMaxTurns, 12);

      final wf = await roomsRepo.createWorkflow(
        roomId!,
        name: 'Flutter Pipeline',
        description: 'Build then review',
        rules: 'Be concise',
        isDefault: true,
        steps: [
          WorkflowStepModel(
            id: '11111111-1111-4111-8111-111111111111',
            title: 'Implement',
            botIds: [devId!],
            instructions: 'Code it',
            mode: 'sequential',
          ),
          WorkflowStepModel(
            id: '22222222-2222-4222-8222-222222222222',
            title: 'Parallel Check',
            botIds: [devId!, revId!],
            instructions: 'Check it',
            mode: 'parallel',
          ),
        ],
      );
      wfId = wf.id;
      expect(wf.isDefault, isTrue);
      expect(wf.steps.length, 2);

      final listed = await roomsRepo.listWorkflows(roomId!);
      expect(listed.any((w) => w.id == wfId), isTrue);

      final updated = await roomsRepo.updateWorkflow(wfId!, description: 'Updated desc');
      expect(updated.description, 'Updated desc');
    }, skip: shouldSkip);

    test('04. Live workflow execution SSE events & message attribution', () async {
      await _postMock('/_qa/reset', {});
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_M5_LEAD',
        'has_tool': 'run_workflow',
        'steps': [
          {'text': 'FL_PLAN_START'},
        ],
      });
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_M5_DEV',
        'steps': [
          {'text': 'FL_DEV_OUT'},
        ],
      });
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_M5_REV',
        'steps': [
          {'text': 'FL_REV_OUT'},
        ],
      });
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_M5_LEAD',
        'not_has_tool': 'run_workflow',
        'steps': [
          {'text': 'FL_FINAL_SYNTHESIS'},
        ],
      });

      final events = await roomsRepo
          .sendRoomMessageStream(roomId: roomId!, content: 'Run Flutter workflow')
          .toList();

      final wfStarts = events.whereType<SseWorkflowStartEvent>().toList();
      final stepStarts = events.whereType<SseWorkflowStepStartEvent>().toList();
      final stepEnds = events.whereType<SseWorkflowStepEndEvent>().toList();
      final runEnd = events.whereType<SseRoomRunEndEvent>().last;

      expect(wfStarts.length, 1);
      expect(wfStarts.first.workflowId, wfId);
      expect(stepStarts.map((s) => s.stepIndex).toList(), [0, 1]);
      expect(stepEnds.map((s) => s.status).toList(), ['completed', 'completed']);
      expect(runEnd.status, 'completed');

      final msgs = await roomsRepo.listRoomMessages(roomId!);
      final memberMsgs = msgs.where((m) => m.teamRole == 'member').toList();
      final finalMsgs = msgs.where((m) => m.teamRole == 'final_answer').toList();
      expect(memberMsgs.length, 3);
      expect(finalMsgs, isNotEmpty);
      expect(finalMsgs.last.content, contains('FL_FINAL_SYNTHESIS'));
    }, skip: shouldSkip);

    test('05. Direct leader answer emits SseTeamRoleUpdateEvent & cleanup', () async {
      await roomsRepo.deleteWorkflow(wfId!);
      final remaining = await roomsRepo.listWorkflows(roomId!);
      expect(remaining, isEmpty);

      await _postMock('/_qa/reset', {});
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_M5_LEAD',
        'steps': [
          {'text': 'FL_DIRECT_LEADER_ANSWER'},
        ],
      });

      final events = await roomsRepo
          .sendRoomMessageStream(roomId: roomId!, content: 'Quick question')
          .toList();
      final roleUpdates = events.whereType<SseTeamRoleUpdateEvent>().toList();
      expect(roleUpdates, isNotEmpty);
      expect(roleUpdates.last.teamRole, 'final_answer');

      await roomsRepo.deleteRoom(roomId!);
    }, skip: shouldSkip);
  });
}
