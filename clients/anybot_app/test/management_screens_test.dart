import 'package:anybot_app/core/api/api_client.dart';
import 'package:anybot_app/core/api/api_error.dart';
import 'package:anybot_app/core/auth/auth_models.dart';
import 'package:anybot_app/core/auth/auth_repository.dart';
import 'package:anybot_app/core/auth/auth_state.dart';
import 'package:anybot_app/core/router/app_router.dart';
import 'package:anybot_app/core/storage/secure_token_store.dart';
import 'package:anybot_app/features/admin/admin_screen.dart';
import 'package:anybot_app/features/admin/data/admin_repository.dart';
import 'package:anybot_app/features/admin/models/admin_models.dart';
import 'package:anybot_app/features/bots/bots_screen.dart';
import 'package:anybot_app/features/bots/data/bots_repository.dart';
import 'package:anybot_app/features/chat/data/chat_repository.dart';
import 'package:anybot_app/features/chat/models/bot.dart';
import 'package:anybot_app/features/chat/models/conversation.dart';
import 'package:anybot_app/features/chat/models/provider_info.dart';
import 'package:anybot_app/features/chat/state/chat_controller.dart';
import 'package:anybot_app/features/mcp/data/mcp_repository.dart';
import 'package:anybot_app/features/mcp/mcp_screen.dart';
import 'package:anybot_app/features/mcp/models/mcp_model.dart';
import 'package:anybot_app/features/memories/data/memories_repository.dart';
import 'package:anybot_app/features/memories/memories_screen.dart';
import 'package:anybot_app/features/memories/models/memory_model.dart';
import 'package:anybot_app/features/providers/data/providers_repository.dart';
import 'package:anybot_app/features/providers/models/provider_models.dart';
import 'package:anybot_app/features/providers/providers_screen.dart';
import 'package:anybot_app/features/routines/data/routines_repository.dart';
import 'package:anybot_app/features/routines/models/routine_model.dart';
import 'package:anybot_app/features/routines/routines_screen.dart';
import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

UserModel _makeUser({String role = 'user', String id = 'u-1', String name = 'alice'}) =>
    UserModel(
      id: id,
      email: '$name@test.com',
      username: name,
      role: role,
      isActive: true,
      mustChangePassword: false,
      timezone: 'UTC',
      createdAt: DateTime(2026),
      updatedAt: DateTime(2026),
    );

class _StubAuthCtrl extends AuthController {
  _StubAuthCtrl({this.role = 'user'});
  final String role;

  @override
  AuthSessionState build() => AuthSessionState(
        phase: AuthPhase.authenticated,
        serverUrl: 'https://anybot.test',
        user: _makeUser(role: role),
      );
}

class _StubChatCtrl extends ChatController {
  @override
  ChatState build() => const ChatState();

  @override
  Future<void> refreshCatalog() async {}
}

class _FakeBotsRepo extends BotsRepository {
  _FakeBotsRepo() : super(Dio());
  String? lastDeletedId;
  String? lastDeleteMode;
  final bots = [
    const BotModel(
      id: 'b-1',
      userId: 'u-1',
      name: 'Research Bot',
      description: 'Deep analysis assistant',
      systemPrompt: 'Be concise.',
      providerId: 'p-1',
      modelId: 'gpt-4o',
      enabledTools: EnabledToolsModel(memory: true, shell: true, mcpServerIds: ['m-1']),
      executionPolicy: 'safe_reads_auto',
      isDefault: true,
    ),
    BotModel(
      id: 'b-2',
      userId: 'u-1',
      name: 'Helper Bot',
      description: 'Specialist helper',
      systemPrompt: 'Help out',
      providerId: 'p-1',
      modelId: 'gpt-4o',
      enabledTools: EnabledToolsModel(memory: true),
      executionPolicy: 'safe_reads_auto',
      isDefault: false,
    ),
  ];

  @override
  Future<List<BotModel>> listBots() async => bots;

  @override
  Future<void> deleteBot(String botId, {String conversations = 'archive'}) async {
    lastDeletedId = botId;
    lastDeleteMode = conversations;
  }
}

class _FakeProvidersRepo extends ProvidersRepository {
  _FakeProvidersRepo() : super(Dio());
  bool failTest = false;

  @override
  Future<List<ProviderModel>> listProviders() async => [
        ProviderModel(
          id: 'p-1',
          scope: 'personal',
          name: 'OpenAI Main',
          type: 'openai',
          baseUrl: 'https://api.openai.com/v1',
          hasApiKey: true,
          apiKeyHint: 'sk-…1234',
          createdAt: DateTime(2026),
          updatedAt: DateTime(2026),
        ),
      ];

  @override
  Future<TestConnectionResult> testSavedProvider(String providerId) async {
    if (failTest) {
      return const TestConnectionResult(ok: false, error: 'Unauthorized key');
    }
    return const TestConnectionResult(
      ok: true,
      latencyMs: 42,
      models: [ModelInfo(id: 'gpt-4o', name: 'GPT-4o', supportsVision: true)],
    );
  }

  @override
  Future<List<ModelInfo>> listModels(String providerId) async =>
      const [ModelInfo(id: 'gpt-4o', name: 'GPT-4o', supportsVision: true)];
}

class _FakeMemoriesRepo extends MemoriesRepository {
  _FakeMemoriesRepo() : super(Dio());
  String? lastScope;
  String? lastQuery;

  @override
  Future<List<MemoryModel>> listMemories({
    String? scope,
    String? botId,
    String? query,
    int limit = 100,
  }) async {
    lastScope = scope;
    lastQuery = query;
    return [
      MemoryModel(
        id: 'mem-1',
        userId: 'u-1',
        scope: 'global',
        content: 'User prefers dark mode.',
        tags: const ['ui', 'pref'],
        source: 'manual',
        createdAt: DateTime(2026, 12, 1),
        updatedAt: DateTime(2026, 12, 1),
      ),
      MemoryModel(
        id: 'mem-2',
        userId: 'u-1',
        botId: 'b-1',
        scope: 'bot',
        content: 'Use pytest for unit tests.',
        tags: const ['python'],
        source: 'tool',
        createdAt: DateTime(2026, 12, 2),
        updatedAt: DateTime(2026, 12, 2),
      ),
    ];
  }
}

class _FakeRoutinesRepo extends RoutinesRepository {
  _FakeRoutinesRepo() : super(Dio());
  bool paused = false;
  bool ranNow = false;

  @override
  Future<List<RoutineModel>> listRoutines({String? botId, String? status}) async => [
        RoutineModel(
          id: 'r-1',
          userId: 'u-1',
          botId: 'b-1',
          name: 'Morning Digest',
          prompt: 'Summarize unread tasks.',
          scheduleType: 'cron',
          scheduleExpr: '0 9 * * 1-5',
          timezone: 'UTC',
          deliveryMode: 'dedicated',
          isPaused: paused,
          lastStatus: 'success',
          createdAt: DateTime(2026),
          updatedAt: DateTime(2026),
        ),
      ];

  @override
  Future<RoutineModel> pauseRoutine(String routineId) async {
    paused = true;
    return (await listRoutines()).first;
  }

  @override
  Future<RoutineModel> resumeRoutine(String routineId) async {
    paused = false;
    return (await listRoutines()).first;
  }

  @override
  Future<RoutineRunModel> runNow(String routineId) async {
    ranNow = true;
    return RoutineRunModel(
      id: 'run-1',
      routineId: routineId,
      status: 'running',
      startedAt: DateTime(2026, 12, 26, 9, 0),
    );
  }

  @override
  Future<List<RoutineRunModel>> listRuns(String routineId) async => [
        RoutineRunModel(
          id: 'run-1',
          routineId: routineId,
          conversationId: 'c-1',
          status: 'success',
          startedAt: DateTime(2026, 12, 26, 9, 0),
          durationMs: 1200,
          outputSummary: 'All systems healthy.',
        ),
      ];
}

class _FakeMcpRepo extends McpRepository {
  _FakeMcpRepo() : super(Dio());

  @override
  Future<List<McpServerModel>> listServers() async => [
        McpServerModel(
          id: 'm-1',
          scope: 'server',
          name: 'Shared Docs MCP',
          transport: 'streamable-http',
          url: 'https://mcp.internal/docs',
          hasHeaders: true,
          healthStatus: 'healthy',
          toolCount: 1,
          createdAt: DateTime(2026),
          updatedAt: DateTime(2026),
        ),
        McpServerModel(
          id: 'm-2',
          userId: 'u-1',
          scope: 'personal',
          name: 'Personal Tools',
          transport: 'sse',
          url: 'https://mcp.user.test/sse',
          healthStatus: 'unknown',
          toolCount: 0,
          createdAt: DateTime(2026),
          updatedAt: DateTime(2026),
        ),
      ];

  @override
  Future<List<McpToolModel>> listTools(String serverId) async => const [
        McpToolModel(
          name: 'search_docs',
          namespacedName: 'shared_docs__search_docs',
          description: 'Searches internal documentation.',
          inputSchema: {'type': 'object', 'properties': {'query': {'type': 'string'}}},
        ),
      ];
}

class _FakeAdminRepo extends AdminRepository {
  _FakeAdminRepo() : super(Dio());

  @override
  Future<List<UserModel>> listUsers() async => [
        _makeUser(id: 'u-1', name: 'adminuser', role: 'admin'),
        _makeUser(id: 'u-2', name: 'bob', role: 'user'),
      ];

  @override
  Future<AdminSettingsModel> getSettings() async => const AdminSettingsModel(
        allowRegistration: true,
        webSearchBackend: 'searxng',
        webSearchApiKeyConfigured: true,
        webSearchApiKeyHint: '•••99',
        memoryInjectionBudget: 4000,
      );

  @override
  Future<AdminHealthModel> getHealth() async => const AdminHealthModel(
        status: 'ok',
        db: 'ok',
        redis: 'ok',
        version: '0.2.0-m2',
        usersCount: 2,
        activeUsersCount: 2,
        providersCount: 1,
        botsCount: 1,
        conversationsCount: 5,
      );
}

class _FakeChatRepo extends ChatRepository {
  _FakeChatRepo() : super(Dio());

  @override
  Future<List<ConversationModel>> listConversations({
    String? query,
    String? botId,
    int limit = 100,
  }) async =>
      const [];
}

class _FakeAuthRepoDemoted extends AuthRepository {
  _FakeAuthRepoDemoted() : super(Dio());

  @override
  Future<UserModel> getMe() async => _makeUser(role: 'user');
}

class _FakeTokenStore extends SecureTokenStore {
  @override
  Future<String?> readAccessToken() async => 'access-tok';
  @override
  Future<String?> readRefreshToken() async => 'refresh-tok';
  @override
  Future<void> saveTokens({required String accessToken, required String refreshToken}) async {}
  @override
  Future<void> clearTokens() async {}
}

void main() {
  testWidgets('BotsScreen shows auto_all warning banner and delete archive/delete choice', (tester) async {
    final botsRepo = _FakeBotsRepo();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(() => _StubAuthCtrl(role: 'user')),
          chatControllerProvider.overrideWith(_StubChatCtrl.new),
          botsRepositoryProvider.overrideWithValue(botsRepo),
          providersRepositoryProvider.overrideWithValue(_FakeProvidersRepo()),
          mcpRepositoryProvider.overrideWithValue(_FakeMcpRepo()),
        ],
        child: const MaterialApp(home: BotsScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Research Bot'), findsOneWidget);
    expect(find.text('Default'), findsOneWidget);

    // Open Create Bot editor and select auto_all to verify warning banner
    await tester.tap(find.byKey(const Key('create_bot_button')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('auto_all_warning_banner')), findsNothing);

    await tester.ensureVisible(find.byKey(const Key('bot_execution_policy_dropdown')));
    await tester.tap(find.byKey(const Key('bot_execution_policy_dropdown')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Auto-approve all commands').last);
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('auto_all_warning_banner')), findsOneWidget);
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();

    // Default bot hides Delete action (§17.5); delete non-default bot b-2 instead
    expect(find.byKey(const Key('default_bot_badge_b-1')), findsOneWidget);
    expect(find.byKey(const Key('delete_bot_b-1')), findsNothing);
    await tester.ensureVisible(find.byKey(const Key('delete_bot_b-2')));
    await tester.tap(find.byKey(const Key('delete_bot_b-2')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('delete_bot_purge_radio')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('confirm_delete_bot_button')));
    await tester.pumpAndSettle();

    expect(botsRepo.lastDeletedId, 'b-2');
    expect(botsRepo.lastDeleteMode, 'delete');
  });

  testWidgets('ProvidersScreen masks API key and shows Test Connection pass/fail', (tester) async {
    final provRepo = _FakeProvidersRepo();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(() => _StubAuthCtrl(role: 'user')),
          chatControllerProvider.overrideWith(_StubChatCtrl.new),
          providersRepositoryProvider.overrideWithValue(provRepo),
        ],
        child: const MaterialApp(home: ProvidersScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('OpenAI Main'), findsOneWidget);
    expect(find.textContaining('sk-…1234'), findsOneWidget);

    // Pass case
    await tester.tap(find.byKey(const Key('test_provider_p-1')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Connected (42 ms)'), findsOneWidget);

    // Fail case
    provRepo.failTest = true;
    await tester.tap(find.byKey(const Key('test_provider_p-1')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Unauthorized key'), findsOneWidget);
  });

  testWidgets('MemoriesScreen filters by scope and searches memories', (tester) async {
    final memRepo = _FakeMemoriesRepo();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(() => _StubAuthCtrl(role: 'user')),
          chatControllerProvider.overrideWith(_StubChatCtrl.new),
          botsRepositoryProvider.overrideWithValue(_FakeBotsRepo()),
          memoriesRepositoryProvider.overrideWithValue(memRepo),
        ],
        child: const MaterialApp(home: MemoriesScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('User prefers dark mode.'), findsOneWidget);
    expect(find.text('Tool'), findsOneWidget);
    expect(find.text('User'), findsOneWidget);

    await tester.tap(find.byKey(const Key('memory_filter_bot')));
    await tester.pumpAndSettle();
    expect(memRepo.lastScope, 'bot');

    await tester.enterText(find.byKey(const Key('memory_search_field')), 'pytest');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(memRepo.lastQuery, 'pytest');
  });

  testWidgets('RoutinesScreen supports pause/resume, Run now, and Run History viewer', (tester) async {
    final routinesRepo = _FakeRoutinesRepo();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(() => _StubAuthCtrl(role: 'user')),
          chatControllerProvider.overrideWith(_StubChatCtrl.new),
          botsRepositoryProvider.overrideWithValue(_FakeBotsRepo()),
          chatRepositoryProvider.overrideWithValue(_FakeChatRepo()),
          routinesRepositoryProvider.overrideWithValue(routinesRepo),
        ],
        child: const MaterialApp(home: RoutinesScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Morning Digest'), findsOneWidget);
    expect(find.text('Active'), findsOneWidget);

    await tester.tap(find.byKey(const Key('toggle_routine_r-1')));
    await tester.pumpAndSettle();
    expect(routinesRepo.paused, isTrue);
    expect(find.text('Paused'), findsOneWidget);

    await tester.tap(find.byKey(const Key('run_routine_r-1')));
    await tester.pumpAndSettle();
    expect(routinesRepo.ranNow, isTrue);

    await tester.tap(find.byKey(const Key('history_routine_r-1')));
    await tester.pumpAndSettle();
    expect(find.text('All systems healthy.'), findsOneWidget);
    expect(find.text('Open conversation'), findsOneWidget);
  });

  testWidgets('McpScreen marks server-scope read-only for non-admin and expands tools', (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(() => _StubAuthCtrl(role: 'user')),
          chatControllerProvider.overrideWith(_StubChatCtrl.new),
          mcpRepositoryProvider.overrideWithValue(_FakeMcpRepo()),
        ],
        child: const MaterialApp(home: McpScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Server shared (read-only)'), findsOneWidget);
    expect(find.byKey(const Key('edit_mcp_m-1')), findsNothing);
    expect(find.byKey(const Key('edit_mcp_m-2')), findsOneWidget);

    // Non-admin does NOT see stdio option
    await tester.tap(find.byKey(const Key('create_mcp_button')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('mcp_transport_dropdown')));
    await tester.pumpAndSettle();
    expect(find.text('stdio (Admin only)'), findsNothing);
    await tester.tap(find.text('sse').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();

    // Expand discovered tools
    await tester.tap(find.byKey(const Key('tools_mcp_m-1')));
    await tester.pumpAndSettle();
    expect(find.text('shared_docs__search_docs'), findsOneWidget);
    expect(find.text('Searches internal documentation.'), findsOneWidget);
  });

  testWidgets('AdminScreen renders Users, Settings, and Health tabs', (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authControllerProvider.overrideWith(() => _StubAuthCtrl(role: 'admin')),
          chatControllerProvider.overrideWith(_StubChatCtrl.new),
          adminRepositoryProvider.overrideWithValue(_FakeAdminRepo()),
          providersRepositoryProvider.overrideWithValue(_FakeProvidersRepo()),
        ],
        child: const MaterialApp(home: AdminScreen()),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('adminuser'), findsOneWidget);
    expect(find.text('bob'), findsOneWidget);

    await tester.tap(find.text('Settings'));
    await tester.pumpAndSettle();
    expect(find.text('Allow self-registration'), findsOneWidget);
    await tester.scrollUntilVisible(
      find.text('Memory Injection Budget (chars)'),
      200,
      scrollable: find.descendant(
        of: find.byType(ListView),
        matching: find.byType(Scrollable),
      ).first,
    );
    expect(find.text('Memory Injection Budget (chars)'), findsOneWidget);

    await tester.tap(find.text('Health'));
    await tester.pumpAndSettle();
    expect(find.text('Overall: ok'), findsOneWidget);
    expect(find.text('Version 0.2.0-m2'), findsOneWidget);
  });

  test('Mid-session 403 on /api/v1/admin/* demotes user and redirects /admin -> /chat', () async {
    var demotedCalled = false;
    final dio = createAnyBotDio(
      baseUrl: 'https://anybot.test',
      tokenStore: _FakeTokenStore(),
      onAdminForbidden: () => demotedCalled = true,
    );
    dio.httpClientAdapter = _ForbiddenAdminAdapter();

    await expectLater(
      dio.get<dynamic>('/api/v1/admin/users'),
      throwsA(isA<DioException>()),
    );
    expect(demotedCalled, isTrue);

    final container = ProviderContainer(
      overrides: [
        authControllerProvider.overrideWith(() => _StubAuthCtrl(role: 'admin')),
        authRepositoryProvider.overrideWithValue(_FakeAuthRepoDemoted()),
      ],
    );
    addTearDown(container.dispose);

    expect(container.read(authControllerProvider).isAdmin, isTrue);
    await container.read(authControllerProvider.notifier).handleAdminForbidden();
    final updated = container.read(authControllerProvider);
    expect(updated.isAdmin, isFalse);
    expect(updated.adminNotice, isNotNull);
    expect(
      computeAuthRedirect(auth: updated, location: '/admin'),
      '/chat',
    );
    // Keep ApiException imported warning-free via quick assertion.
    expect(const ApiException(message: 'forbidden', statusCode: 403).statusCode, 403);
  });
}

class _ForbiddenAdminAdapter implements HttpClientAdapter {
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    return ResponseBody.fromString(
      '{"detail":"Admin access required"}',
      403,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }

  @override
  void close({bool force = false}) {}
}
