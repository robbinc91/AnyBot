import 'package:anybot_app/core/auth/auth_models.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/features/chat/chat_screen.dart';
import 'package:anybot_app/features/chat/models/bot.dart';
import 'package:anybot_app/features/chat/models/conversation.dart';
import 'package:anybot_app/features/chat/models/file_record.dart';
import 'package:anybot_app/features/chat/models/message.dart';
import 'package:anybot_app/features/chat/models/tool_approval.dart';
import 'package:anybot_app/features/chat/state/chat_controller.dart';
import 'package:anybot_app/features/chat/widgets/composer.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

class _StubAuthCtrl extends AuthController {
  @override
  AuthSessionState build() => AuthSessionState(
        phase: AuthPhase.authenticated,
        serverUrl: 'https://anybot.test',
        user: UserModel(
          id: 'u-1',
          email: 'u@test.com',
          username: 'tester',
          role: 'admin',
          isActive: true,
          mustChangePassword: false,
          timezone: 'UTC',
          createdAt: DateTime(2026),
          updatedAt: DateTime(2026),
        ),
      );
}

class _DesktopChatCtrl extends ChatController {
  _DesktopChatCtrl({this.streaming = false});
  final bool streaming;
  int newChatCalls = 0;
  int stopCalls = 0;

  @override
  ChatState build() {
    final now = DateTime(2026, 12, 26);
    return ChatState(
      bots: const [
        BotModel(
          id: 'b-1',
          userId: 'u-1',
          name: 'Architect Bot',
          description: 'System design helper',
          systemPrompt: 'Think clearly.',
          modelId: 'gpt-4o',
          enabledTools: EnabledToolsModel(shell: true, memory: true),
          isDefault: true,
        ),
      ],
      selectedBotId: 'b-1',
      conversations: [
        ConversationModel(
          id: 'c-1',
          userId: 'u-1',
          botId: 'b-1',
          title: 'Sprint Planning',
          createdAt: now,
          updatedAt: now,
        ),
      ],
      selectedConversationId: 'c-1',
      messages: [
        MessageModel(
          id: 'msg-1',
          conversationId: 'c-1',
          userId: 'u-1',
          role: 'user',
          content: 'Check this spec',
          status: 'complete',
          seq: 1,
          files: [
            FileRecordModel(
              id: 'f-1',
              userId: 'u-1',
              originalName: 'spec.pdf',
              mimeType: 'application/pdf',
              sizeBytes: 2048,
              kind: 'document',
              source: 'upload',
              createdAt: now,
            ),
          ],
          createdAt: now,
          updatedAt: now,
        ),
      ],
      pendingApprovals: [
        ToolApprovalModel(
          id: 'ap-1',
          userId: 'u-1',
          conversationId: 'c-1',
          messageId: 'msg-1',
          toolCallId: 'tc-1',
          toolName: 'shell_exec',
          arguments: const {'cmd': 'ls -la'},
          status: 'pending',
          expiresAt: now.add(const Duration(minutes: 5)),
          createdAt: now,
        ),
      ],
      isStreaming: streaming,
    );
  }

  @override
  Future<ConversationModel?> createNewConversation({String? botId}) async {
    newChatCalls++;
    return null;
  }

  @override
  Future<void> stopGeneration() async {
    stopCalls++;
  }
}

void main() {
  testWidgets('Desktop >=840dp shows NavigationRail, sidebar, chat pane & collapsible inspector', (tester) async {
    tester.view.physicalSize = const Size(1280, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final chatCtrl = _DesktopChatCtrl();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(_StubAuthCtrl.new),
          chatControllerProvider.overrideWith(() => chatCtrl),
        ],
        child: const MaterialApp(home: ChatScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('desktop_navigation_rail')), findsOneWidget);
    expect(find.byKey(const Key('chat_inspector_panel')), findsOneWidget);
    expect(find.text('Architect Bot'), findsWidgets);
    expect(find.descendant(of: find.byKey(const Key('chat_inspector_panel')), matching: find.text('spec.pdf')), findsOneWidget);
    expect(find.text('Pending Approvals (1)'), findsOneWidget);

    // Toggle inspector closed
    await tester.tap(find.byKey(const Key('toggle_inspector_button')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('chat_inspector_panel')), findsNothing);

    // Toggle inspector back open
    await tester.tap(find.byKey(const Key('toggle_inspector_button')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('chat_inspector_panel')), findsOneWidget);
  });

  testWidgets('Mobile <840dp hides NavigationRail and inspector panel', (tester) async {
    tester.view.physicalSize = const Size(400, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(_StubAuthCtrl.new),
          chatControllerProvider.overrideWith(_DesktopChatCtrl.new),
        ],
        child: const MaterialApp(home: ChatScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('desktop_navigation_rail')), findsNothing);
    expect(find.byKey(const Key('chat_inspector_panel')), findsNothing);
  });

  testWidgets('Desktop shortcuts: Ctrl+N new chat, Ctrl+K quick switch, Esc stops stream', (tester) async {
    tester.view.physicalSize = const Size(1280, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final chatCtrl = _DesktopChatCtrl(streaming: true);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(_StubAuthCtrl.new),
          chatControllerProvider.overrideWith(() => chatCtrl),
        ],
        child: const MaterialApp(home: ChatScreen()),
      ),
    );
    await tester.pumpAndSettle();

    // Ctrl+N
    await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyN);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
    await tester.pump();
    expect(chatCtrl.newChatCalls, 1);

    // Esc while streaming -> stops generation
    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pump();
    expect(chatCtrl.stopCalls, 1);

    // Ctrl+K opens Quick Switch dialog
    await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyK);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('quick_switch_dialog')), findsOneWidget);
    expect(find.text('Sprint Planning'), findsWidgets);
  });

  testWidgets('Desktop composer Enter sends and Shift+Enter keeps newline', (tester) async {
    tester.view.physicalSize = const Size(1280, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    String? sentText;
    await tester.pumpWidget(
      ProviderScope(
        child: MaterialApp(
          home: Scaffold(
            body: ComposerWidget(
              isStreaming: false,
              onSend: (text, _) async {
                sentText = text;
              },
              onStop: () {},
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final field = find.byKey(const Key('composer_text_field'));
    await tester.tap(field);
    await tester.enterText(field, 'Hello desktop');

    // Shift+Enter should NOT send
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
    await tester.pump();
    expect(sentText, isNull);

    // Plain Enter SHOULD send
    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pump();
    expect(sentText, 'Hello desktop');
  });
}
