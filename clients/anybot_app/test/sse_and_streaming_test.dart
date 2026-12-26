import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:anybot_app/core/auth/auth_models.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/core/sse/sse_client.dart';
import 'package:anybot_app/core/sse/sse_event.dart';
import 'package:anybot_app/core/storage/prefs_store.dart';
import 'package:anybot_app/features/chat/data/chat_repository.dart';
import 'package:anybot_app/features/chat/models/conversation.dart';
import 'package:anybot_app/features/chat/models/message.dart';
import 'package:anybot_app/features/chat/models/tool_approval.dart';
import 'package:anybot_app/features/chat/state/chat_controller.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _StopTestChatRepo extends ChatRepository {
  _StopTestChatRepo(this.streamController) : super(Dio());

  final StreamController<SseEvent> streamController;
  final List<(String, String)> stopCalls = [];

  @override
  Stream<SseEvent> sendMessageStream({
    required String conversationId,
    required String content,
    List<String> fileIds = const [],
    CancelToken? cancelToken,
  }) =>
      streamController.stream;

  @override
  Future<void> stopGeneration({
    required String conversationId,
    required String messageId,
  }) async {
    stopCalls.add((conversationId, messageId));
  }

  @override
  Future<List<ConversationModel>> listConversations({
    String? query,
    String? botId,
    int limit = 100,
  }) async =>
      const [];


  @override
  Future<List<ToolApprovalModel>> listApprovals({String? status}) async => const [];

  @override
  Future<List<MessageModel>> listMessages(
    String conversationId, {
    int? afterSeq,
    int limit = 200,
  }) async =>
      const [];
}

class _FakeAuthController extends AuthController {
  @override
  AuthSessionState build() => AuthSessionState(
        phase: AuthPhase.authenticated,
        serverUrl: 'https://anybot.test',
        user: UserModel(
          id: 'u-1',
          email: 'user@test.com',
          username: 'tester',
          role: 'user',
          isActive: true,
          mustChangePassword: false,
          timezone: 'UTC',
          createdAt: DateTime(2026),
          updatedAt: DateTime(2026),
        ),
      );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('parseSseByteStream parses all event types, notice, unknown, and split UTF-8', () async {
    final payload = [
      ': heartbeat',
      'event: message_start\r\nid: 1\r\ndata: {"conversation_id":"c1","message_id":"m1"}\r\n\r\n',
      'event: token\ndata: {"message_id":"m1","delta":"Hello 🚀 "}\n\n',
      'event: notice\ndata: {"message_id":"m1","message":"Vision skipped."}\n\n',
      'event: tool_call_start\ndata: {"message_id":"m1","tool_call_id":"tc1","name":"shell","arguments":{"cmd":"ls"}}\n\n',
      'event: tool_approval_required\ndata: {"message_id":"m1","tool_call_id":"tc1","approval_id":"ap1","name":"shell","arguments":{"cmd":"ls"}}\n\n',
      'event: tool_call_result\ndata: {"message_id":"m1","tool_call_id":"tc1","name":"shell","status":"done","output":"ok","truncated":true,"output_file_id":"f1"}\n\n',
      'event: future_unknown_event\ndata: {"foo":"bar"}\n\n',
      'event: error\ndata: {"message_id":"m1","code":"rate_limit","message":"Slow down"}\n\n',
      'event: message_end\ndata: {"message_id":"m1","finish_reason":"stop"}\n\n',
    ].join('\n');

    final bytes = utf8.encode(payload);
    // Split every 3 bytes to split multibyte emoji UTF-8 sequences across chunks.
    final chunks = <List<int>>[];
    for (var i = 0; i < bytes.length; i += 3) {
      final end = (i + 3).clamp(0, bytes.length);
      chunks.add(Uint8List.sublistView(bytes, i, end));
    }

    final events = await parseSseByteStream(Stream.fromIterable(chunks)).toList();

    expect(events[0], isA<SseMessageStartEvent>());
    expect((events[0] as SseMessageStartEvent).id, '1');
    expect(events[1], isA<SseTokenEvent>());
    expect((events[1] as SseTokenEvent).delta, 'Hello 🚀 ');
    expect(events[2], isA<SseNoticeEvent>());
    expect((events[2] as SseNoticeEvent).message, 'Vision skipped.');
    expect(events[3], isA<SseToolCallStartEvent>());
    expect(events[4], isA<SseToolApprovalRequiredEvent>());
    expect((events[4] as SseToolApprovalRequiredEvent).approvalId, 'ap1');
    expect(events[5], isA<SseToolCallResultEvent>());
    expect((events[5] as SseToolCallResultEvent).outputFileId, 'f1');
    expect(events[6], isA<SseUnknownEvent>());
    expect(events[7], isA<SseErrorEvent>());
    expect(events[8], isA<SseMessageEndEvent>());
  });

  test('re-attach replaces accumulated text by message_id without duplicating', () {
    final existing = MessageModel(
      id: 'm1',
      conversationId: 'c1',
      userId: 'u1',
      role: 'assistant',
      content: 'Partial text',
      status: 'streaming',
      seq: 2,
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
    );

    final r1 = applySseEventToMessages(
      messages: [existing],
      event: const SseMessageStartEvent(conversationId: 'c1', messageId: 'm1'),
      conversationId: 'c1',
      userId: 'u1',
      currentPlaceholderId: 'm1',
      isReattach: true,
    );
    expect(r1.messages.single.content, '');

    final r2 = applySseEventToMessages(
      messages: r1.messages,
      event: const SseTokenEvent(messageId: 'm1', delta: 'Partial text and more'),
      conversationId: 'c1',
      userId: 'u1',
      currentPlaceholderId: 'm1',
      isReattach: true,
    );
    expect(r2.messages.single.content, 'Partial text and more');

    // Notice event is non-fatal and keeps streaming status.
    final r3 = applySseEventToMessages(
      messages: r2.messages,
      event: const SseNoticeEvent(messageId: 'm1', message: 'Max tool iterations'),
      conversationId: 'c1',
      userId: 'u1',
      currentPlaceholderId: 'm1',
      isReattach: true,
    );
    expect(r3.latestNotice, 'Max tool iterations');
    expect(r3.messages.single.notice, 'Max tool iterations');
    expect(r3.finished, isFalse);

    // Unknown event is ignored cleanly.
    final r4 = applySseEventToMessages(
      messages: r3.messages,
      event: const SseUnknownEvent(eventType: 'ping', rawData: '{}'),
      conversationId: 'c1',
      userId: 'u1',
      currentPlaceholderId: 'm1',
      isReattach: true,
    );
    expect(r4.messages.single.content, 'Partial text and more');
  });

  test('Stop before message_start fires stop endpoint immediately once message_id arrives', () async {
    SharedPreferences.setMockInitialValues({});
    final prefs = await SharedPreferences.getInstance();
    final streamCtrl = StreamController<SseEvent>();
    final fakeRepo = _StopTestChatRepo(streamCtrl);

    final container = ProviderContainer(
      overrides: [
        prefsStoreProvider.overrideWithValue(PrefsStore(prefs)),
        authControllerProvider.overrideWith(_FakeAuthController.new),
        chatRepositoryProvider.overrideWithValue(fakeRepo),
      ],
    );
    addTearDown(container.dispose);

    final controller = container.read(chatControllerProvider.notifier);
    // Seed a selected conversation so sendMessage doesn't try to create one.
    controller.state = controller.state.copyWith(
      conversations: [
        ConversationModel(
          id: 'conv-1',
          userId: 'u-1',
          title: 'Test',
          createdAt: DateTime(2026),
          updatedAt: DateTime(2026),
        ),
      ],
      selectedConversationId: 'conv-1',
    );

    final sendFuture = controller.sendMessage(content: 'hello');
    await Future<void>.delayed(Duration.zero);

    // User taps Stop BEFORE message_start arrives.
    await controller.stopGeneration();
    expect(controller.state.stopRequested, isTrue);
    expect(fakeRepo.stopCalls, isEmpty);

    // In-flight message_start arrives -> must immediately fire POST .../stop.
    streamCtrl.add(const SseMessageStartEvent(
      conversationId: 'conv-1',
      messageId: 'msg-42',
    ));
    streamCtrl.add(const SseMessageEndEvent(
      messageId: 'msg-42',
      finishReason: 'stopped',
    ));
    await streamCtrl.close();
    await sendFuture;

    expect(fakeRepo.stopCalls, [('conv-1', 'msg-42')]);
  });
}
