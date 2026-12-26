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
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

/// Live cookie-less M4 API integration test exercising real Flutter repositories
/// (BotsRepository, RoomsRepository, DelegationsRepository, SSE client).
///
/// Run with:
///   flutter test test/qa_m4_live_api_test.dart --dart-define=ANYBOT_LIVE_URL=http://127.0.0.1:18080
const _liveUrl = String.fromEnvironment('ANYBOT_LIVE_URL', defaultValue: '');
const _mockLlmInternal = String.fromEnvironment(
  'ANYBOT_MOCK_LLM_INTERNAL',
  defaultValue: 'http://mock-llm:18999/v1',
);
const _mockLlmHost = String.fromEnvironment(
  'ANYBOT_MOCK_LLM_HOST',
  defaultValue: 'http://127.0.0.1:18999',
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

  group('M4 L4 Live-API Integration (cookie-less Flutter client)', () {
    const adminEmail = 'm4-fl@example.com';
    const adminUser = 'm4_fl_admin';
    const adminPass = 'AdminStr0ng!Pass1';

    late MemoryTokenStore store;
    late Dio dio;
    late AuthRepository auth;
    late ProvidersRepository provRepo;
    late BotsRepository botsRepo;
    late ChatRepository chatRepo;
    late RoomsRepository roomsRepo;
    late DelegationsRepository delegRepo;

    String? provId;
    String? alphaId;
    String? betaId;
    String? gammaId;
    String? roomId;
    String? chatConvId;

    test('01. Setup admin & provider', () async {
      store = MemoryTokenStore();
      dio = createAnyBotDio(baseUrl: _liveUrl, tokenStore: store, onSessionExpired: () {});
      auth = AuthRepository(dio);
      provRepo = ProvidersRepository(dio);
      botsRepo = BotsRepository(dio);
      chatRepo = ChatRepository(dio);
      roomsRepo = RoomsRepository(dio);
      delegRepo = DelegationsRepository(dio);

      final tok = await auth.setupAdmin(
        email: adminEmail,
        username: adminUser,
        password: adminPass,
      );
      await store.saveTokens(
        accessToken: tok.accessToken,
        refreshToken: tok.refreshToken,
      );
      final prov = await provRepo.createProvider(
        name: 'FL M4 Mock',
        type: 'openai-compatible',
        scope: 'server',
        baseUrl: _mockLlmInternal,
        apiKey: 'sk-fl-m4-key',
      );
      provId = prov.id;
      expect(provId, isNotNull);
    }, skip: shouldSkip);

    test('02. BotsRepository delegation settings, PATCH merge & allowlist', () async {
      final beta = await botsRepo.createBot(
        name: 'FlBeta',
        systemPrompt: 'SYS_FL_BETA',
        providerId: provId,
        modelId: 'gpt-4o-mock',
        enabledTools: const EnabledToolsModel(),
        executionPolicy: 'safe_reads_auto',
      );
      betaId = beta.id;
      expect(beta.enabledTools.delegation, isFalse);

      final gamma = await botsRepo.createBot(
        name: 'FlGamma',
        systemPrompt: 'SYS_FL_GAMMA',
        providerId: provId,
        modelId: 'gpt-4o-mock',
        enabledTools: const EnabledToolsModel(),
        executionPolicy: 'safe_reads_auto',
      );
      gammaId = gamma.id;

      final alpha = await botsRepo.createBot(
        name: 'FlAlpha',
        systemPrompt: 'SYS_FL_ALPHA',
        providerId: provId,
        modelId: 'gpt-4o-mock',
        enabledTools: EnabledToolsModel(
          delegation: true,
          delegationAllowedBotIds: [beta.id],
        ),
        executionPolicy: 'safe_reads_auto',
      );
      alphaId = alpha.id;
      expect(alpha.enabledTools.delegation, isTrue);
      expect(alpha.enabledTools.delegationAllowedBotIds, [beta.id]);

      // PATCH unrelated field preserves delegation settings
      final patched = await botsRepo.updateBot(alpha.id, description: 'Updated desc');
      expect(patched.enabledTools.delegation, isTrue);
      expect(patched.enabledTools.delegationAllowedBotIds, [beta.id]);
    }, skip: shouldSkip);

    test('03. Live 1:1 delegation + DelegationsRepository audit', () async {
      await _postMock('/_qa/reset', {});
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_ALPHA',
        'match': 'FL_DELEGATE',
        'steps': [
          {
            'tool_calls': [
              {
                'id': 'fld1',
                'name': 'delegate_to_bot',
                'arguments': {'target_bot': betaId, 'task': 'FL_SUB', 'mode': 'sync'},
              },
            ],
          },
          {'text': 'FL_FINAL: {{TOOL_RESULTS}}'},
        ],
      });
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_BETA',
        'match': 'FL_SUB',
        'steps': [
          {'text': 'FL_BETA_ANSWER_77'},
        ],
      });

      final conv = await chatRepo.createConversation(botId: alphaId!);
      chatConvId = conv.id;
      final events = await chatRepo
          .sendMessageStream(conversationId: conv.id, content: 'FL_DELEGATE')
          .toList();
      final text = events
          .whereType<SseTokenEvent>()
          .map((e) => e.delta)
          .join();
      expect(text, contains('FL_BETA_ANSWER_77'));

      final records = await delegRepo.listDelegations(conv.id);
      expect(records, isNotEmpty);
      expect(records.first.status, 'completed');
      expect(records.first.targetBotName, 'FlBeta');
      expect(records.first.responseText, contains('FL_BETA_ANSWER_77'));
    }, skip: shouldSkip);

    test('04. RoomsRepository CRUD, participants & >=2 guard', () async {
      final room = await roomsRepo.createRoom(
        title: 'Flutter QA Room',
        botIds: [alphaId!, betaId!],
        routingMode: 'round_robin',
        maxBotTurns: 4,
      );
      roomId = room.id;
      expect(room.participants.length, 2);

      // Removing below 2 rejected with 422
      await expectLater(
        roomsRepo.removeParticipant(roomId: room.id, botId: betaId!),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 'status', 422)),
      );

      final added = await roomsRepo.addParticipant(roomId: room.id, botId: gammaId!);
      expect(added.participants.length, 3);

      final updated = await roomsRepo.updateRoom(
        room.id,
        routingMode: 'coordinator',
        coordinatorBotId: betaId,
        maxBotTurns: 3,
      );
      expect(updated.routingMode, 'coordinator');
      expect(updated.coordinatorBotId, betaId);
      expect(updated.maxBotTurns, 3);
    }, skip: shouldSkip);

    test('05. RoomsRepository live @mention streaming, attribution & Stop', () async {
      await _postMock('/_qa/reset', {});
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_BETA',
        'steps': [
          {'text': 'FL_ROOM_BETA_OK'},
        ],
      });
      await _postMock('/_qa/rules', {
        'system_match': 'SYS_FL_ALPHA',
        'steps': [
          {'text': 'FL_ROOM_ALPHA_OK'},
        ],
      });

      final events = await roomsRepo
          .sendRoomMessageStream(roomId: roomId!, content: '@FlBeta check in')
          .toList();
      final starts = events.whereType<SseTurnStartEvent>().toList();
      expect(starts.map((s) => s.botName).toList(), ['FlBeta']);
      final runEnd = events.whereType<SseRoomRunEndEvent>().last;
      expect(runEnd.status, 'completed');
      expect(runEnd.stopped, isFalse);

      final msgs = await roomsRepo.listRoomMessages(roomId!);
      final botMsgs = msgs.where((m) => m.role == 'assistant').toList();
      expect(botMsgs, isNotEmpty);
      expect(botMsgs.last.senderBotName, 'FlBeta');
      expect(botMsgs.last.senderBotId, betaId);

      // Stop when idle returns stopped: true, activeMessageId: null
      final stopRes = await roomsRepo.stopRoom(roomId!);
      expect(stopRes.stopped, isTrue);
      expect(stopRes.roomId, roomId);
    }, skip: shouldSkip);

    test('06. RoomsRepository deleteRoom cleanup & Delegations check', () async {
      final list = await roomsRepo.listRooms();
      expect(list.any((r) => r.id == roomId), isTrue);
      await roomsRepo.deleteRoom(roomId!);
      final after = await roomsRepo.listRooms();
      expect(after.any((r) => r.id == roomId), isFalse);
      // Verify chatConvId still accessible
      final d = await roomsRepo.listConversationDelegations(chatConvId!);
      expect(d, isNotEmpty);
    }, skip: shouldSkip);
  });
}
