import 'dart:io';

import 'package:anybot_app/core/api/api_client.dart';
import 'package:anybot_app/core/auth/auth_repository.dart';
import 'package:anybot_app/core/storage/secure_token_store.dart';
import 'package:anybot_app/features/chat/data/chat_repository.dart';
import 'package:anybot_app/features/rooms/data/rooms_repository.dart';
import 'package:anybot_app/features/routines/data/routines_repository.dart';
import 'package:flutter_test/flutter_test.dart';

/// REG-M4-06 (Flutter): after an M4 database snapshot is upgraded to 0005,
/// existing 1:1 chats, rooms and routines remain readable through the Flutter
/// repositories, and a new 1:1 message still works.
///
///   flutter test test/qa_m5_reg_m4_06_live_test.dart \
///     --dart-define=ANYBOT_LIVE_URL=http://127.0.0.1:18085 \
///     --dart-define=QA_SNAP_CHAT=CHAT_ID \
///     --dart-define=QA_SNAP_ROOM=ROOM_ID \
///     --dart-define=QA_SNAP_ROUTINE=ROUTINE_ID
const _liveUrl = String.fromEnvironment('ANYBOT_LIVE_URL', defaultValue: '');
const _chatId = String.fromEnvironment('QA_SNAP_CHAT', defaultValue: '');
const _roomId = String.fromEnvironment('QA_SNAP_ROOM', defaultValue: '');
const _routineId = String.fromEnvironment('QA_SNAP_ROUTINE', defaultValue: '');

void main() {
  final shouldSkip = _liveUrl.isEmpty || _chatId.isEmpty || _roomId.isEmpty || _routineId.isEmpty;

  setUpAll(() {
    HttpOverrides.global = null;
  });

  test('REG-M4-06 Flutter reads upgraded M4 snapshot chats, rooms and routines', () async {
    final store = MemoryTokenStore();
    final dio = createAnyBotDio(baseUrl: _liveUrl, tokenStore: store, onSessionExpired: () {});
    final auth = AuthRepository(dio);
    final chatRepo = ChatRepository(dio);
    final roomsRepo = RoomsRepository(dio);
    final routinesRepo = RoutinesRepository(dio);

    final tok = await auth.login(login: 'qa_m5_admin@example.com', password: 'QaM5Admin!Pass2026');
    await store.saveTokens(accessToken: tok.accessToken, refreshToken: tok.refreshToken);

    final chatMsgs = await chatRepo.listMessages(_chatId);
    expect(chatMsgs.any((m) => m.role == 'user' && m.content == 'snapshot hello one'), isTrue);
    expect(chatMsgs.any((m) => m.role == 'assistant'), isTrue);

    final events = await chatRepo
        .sendMessageStream(conversationId: _chatId, content: 'flutter after upgrade 1:1')
        .toList();
    expect(events, isNotEmpty);
    final chatAfter = await chatRepo.listMessages(_chatId);
    expect(chatAfter.any((m) => m.content == 'flutter after upgrade 1:1'), isTrue);

    final room = await roomsRepo.getRoom(_roomId);
    expect(room.title, 'M4 snapshot room');
    expect(room.routingMode, 'leader');
    expect(room.leaderBotId, isNotNull);
    final roomMsgs = await roomsRepo.listRoomMessages(_roomId);
    expect(roomMsgs.any((m) => m.content == 'snapshot room hello'), isTrue);
    expect(roomMsgs.any((m) => m.content == 'after upgrade room'), isTrue);

    final routines = await routinesRepo.listRoutines();
    final routine = routines.firstWhere((r) => r.id == _routineId);
    expect(routine.name, 'M4 snapshot routine');
    final runs = await routinesRepo.listRuns(_routineId);
    expect(runs, isNotEmpty);
  }, skip: shouldSkip);
}
