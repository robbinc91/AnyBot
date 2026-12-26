import 'package:anybot_app/core/auth/auth_models.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/core/share/pending_share.dart';
import 'package:anybot_app/features/chat/chat_screen.dart';
import 'package:anybot_app/features/chat/state/chat_controller.dart';
import 'package:anybot_app/features/chat/models/message.dart';
import 'package:anybot_app/features/chat/widgets/composer.dart';
import 'package:anybot_app/features/chat/widgets/markdown_message.dart';
import 'package:anybot_app/features/chat/widgets/tool_call_card.dart';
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
          role: 'user',
          isActive: true,
          mustChangePassword: false,
          timezone: 'UTC',
          createdAt: DateTime(2026),
          updatedAt: DateTime(2026),
        ),
      );
}

class _StubChatCtrl extends ChatController {
  @override
  ChatState build() => const ChatState();
}

void main() {
  testWidgets('MarkdownMessage renders headings and code block with one-tap Copy', (tester) async {
    String? copiedText;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'Clipboard.setData') {
        final args = call.arguments as Map<dynamic, dynamic>;
        copiedText = args['text']?.toString();
      }
      return null;
    });
    addTearDown(() {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.platform, null);
    });

    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: MarkdownMessage(
              data: '# Heading\n\n```dart\nfinal x = 42;\n```',
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Heading'), findsOneWidget);
    expect(find.text('dart'), findsOneWidget);
    expect(find.byKey(const Key('copy_code_button')), findsOneWidget);

    await tester.tap(find.byKey(const Key('copy_code_button')));
    await tester.pump();

    expect(copiedText, 'final x = 42;');
    expect(find.text('Copied'), findsOneWidget);
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('ToolCallCard shows Approve/Deny and disables while resolving', (tester) async {
    var approved = false;
    var denied = false;
    const tc = ToolCallItem(
      id: 'tc-1',
      name: 'shell_exec',
      arguments: {'cmd': 'echo hi'},
      status: 'awaiting_approval',
      approvalId: 'ap-1',
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ToolCallCard(
            toolCall: tc,
            onApprove: () => approved = true,
            onDeny: () => denied = true,
          ),
        ),
      ),
    );

    expect(find.text('shell_exec'), findsOneWidget);
    expect(find.text('Approval required'), findsOneWidget);
    await tester.tap(find.byKey(const Key('approve_tool_ap-1')));
    await tester.tap(find.byKey(const Key('deny_tool_ap-1')));
    expect(approved, isTrue);
    expect(denied, isTrue);

    await tester.pumpWidget(
      const MaterialApp(
        home: Scaffold(
          body: ToolCallCard(
            toolCall: tc,
            isResolving: true,
          ),
        ),
      ),
    );
    final approveBtn = tester.widget<FilledButton>(
      find.byKey(const Key('approve_tool_ap-1')),
    );
    expect(approveBtn.onPressed, isNull);
  });

  testWidgets('ToolCallCard shows truncated output download button', (tester) async {
    String? downloadedId;
    const tc = ToolCallItem(
      id: 'tc-2',
      name: 'shell_exec',
      arguments: {'cmd': 'cat big.log'},
      status: 'done',
      output: 'first lines...',
      truncated: true,
      outputFileId: 'out-file-9',
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ToolCallCard(
            toolCall: tc,
            onDownloadOutput: (id) => downloadedId = id,
          ),
        ),
      ),
    );

    // Expand card to see output + download button
    await tester.tap(find.text('shell_exec'));
    await tester.pumpAndSettle();

    expect(find.text('Output (truncated)'), findsOneWidget);
    await tester.tap(find.byKey(const Key('download_output_out-file-9')));
    expect(downloadedId, 'out-file-9');
  });

  testWidgets('ComposerWidget pre-fills pending share text and clears pendingShareProvider', (tester) async {
    final container = ProviderContainer();
    addTearDown(container.dispose);

    container.read(pendingShareProvider.notifier).setPending(
          const PendingSharePayload(text: 'Summarize this article'),
        );

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: MaterialApp(
          home: Scaffold(
            body: ComposerWidget(
              isStreaming: false,
              onSend: (_, _) async {},
              onStop: () {},
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final field = tester.widget<TextField>(
      find.byKey(const Key('composer_text_field')),
    );
    expect(field.controller?.text, 'Summarize this article');
    expect(container.read(pendingShareProvider), isNull);
  });

  testWidgets('ChatScreen switches between mobile drawer (<840dp) and wide sidebar (>=840dp)', (tester) async {
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    Widget buildApp() => ProviderScope(
          overrides: [
            authControllerProvider.overrideWith(_StubAuthCtrl.new),
            chatControllerProvider.overrideWith(_StubChatCtrl.new),
          ],
          child: const MaterialApp(home: ChatScreen()),
        );

    // Mobile viewport (<840dp): drawer menu icon shown, sidebar not inline.
    tester.view.physicalSize = const Size(400, 800);
    await tester.pumpWidget(buildApp());
    await tester.pump();
    expect(find.byTooltip('Open navigation menu'), findsOneWidget);
    expect(find.text('Search chats...'), findsNothing);

    // Wide viewport (>=840dp): persistent sidebar visible inline.
    tester.view.physicalSize = const Size(1200, 800);
    await tester.pumpWidget(buildApp());
    await tester.pump();
    expect(find.byTooltip('Open navigation menu'), findsNothing);
    expect(find.byType(TextField), findsNWidgets(2)); // search + composer
  });
}
