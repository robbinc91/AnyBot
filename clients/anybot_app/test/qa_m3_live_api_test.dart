import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:anybot_app/core/api/api_client.dart';
import 'package:anybot_app/core/api/api_error.dart';
import 'package:anybot_app/core/auth/auth_repository.dart';
import 'package:anybot_app/core/sse/sse_event.dart';
import 'package:anybot_app/core/storage/secure_token_store.dart';
import 'package:anybot_app/features/admin/data/admin_repository.dart';
import 'package:anybot_app/features/bots/data/bots_repository.dart';
import 'package:anybot_app/features/chat/data/chat_repository.dart';
import 'package:anybot_app/features/chat/models/bot.dart';
import 'package:anybot_app/features/mcp/data/mcp_repository.dart';
import 'package:anybot_app/features/memories/data/memories_repository.dart';
import 'package:anybot_app/features/providers/data/providers_repository.dart';
import 'package:anybot_app/features/routines/data/routines_repository.dart';
import 'package:anybot_app/features/server_setup/server_probe_service.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

/// Live cookie-less API integration test exercising real Flutter repositories
/// against a live AnyBot Postgres 16 Docker Compose stack.
///
/// Run with:
///   flutter test test/qa_m3_live_api_test.dart --dart-define=ANYBOT_LIVE_URL=http://127.0.0.1:18080
const _liveUrl = String.fromEnvironment('ANYBOT_LIVE_URL', defaultValue: '');
const _mockLlmInternal = String.fromEnvironment(
  'ANYBOT_MOCK_LLM_INTERNAL',
  defaultValue: 'http://mock-llm:18999/v1',
);
const _mockMcpInternal = String.fromEnvironment(
  'ANYBOT_MOCK_MCP_INTERNAL',
  defaultValue: 'http://mock-mcp:18997/mcp/healthy',
);

void main() {
  final shouldSkip = _liveUrl.isEmpty;

  setUpAll(() {
    // Allow real HTTP requests inside flutter test.
    HttpOverrides.global = null;
  });

  group('M3 L3 Live-API Integration (cookie-less Flutter client)', () {
    const adminEmail = 'm3-admin@example.com';
    const adminUser = 'm3_admin';
    const adminPass = 'AdminStr0ng!Pass1';

    const stdEmail = 'm3-user@example.com';
    const stdUser = 'm3_user';
    const stdTempPass = 'TempStr0ng!Pass1';
    const stdNewPass = 'NewStr0ng!Pass2';

    late MemoryTokenStore adminStore;
    late Dio adminDio;
    late AuthRepository adminAuth;
    late AdminRepository adminRepo;
    late ProvidersRepository provRepo;
    late BotsRepository botsRepo;
    late ChatRepository chatRepo;
    late MemoriesRepository memRepo;
    late RoutinesRepository routRepo;
    late McpRepository mcpRepo;

    String? providerId;
    String? botId;
    String? conversationId;
    String? uploadedFileId;
    String? stdUserId;
    String? adminFirstRefresh;
    String? adminRotatedRefresh;
    String? adminAccess;
    String? memoryId;
    String? routineId;
    String? mcpServerId;

    test('01. ServerProbeService probes healthy AnyBot server & rejects non-AnyBot', () async {
      final svc = ServerProbeService();
      final res = await svc.probe('$_liveUrl/api/v1/');
      expect(res.status, ServerProbeStatus.healthy, reason: res.message);
      expect(res.normalizedUrl, _liveUrl);
      expect(res.health?.status, 'ok');
      expect(res.setupStatus, isNotNull);
      expect(res.setupStatus!.needsSetup, isTrue);

      final bad = await svc.probe('http://127.0.0.1:18999');
      expect(bad.status, isNot(ServerProbeStatus.healthy));
    });

    test('02. Cookie-less Admin setup, login, getMe, JSON refresh rotation & revoked refresh', () async {
      adminStore = MemoryTokenStore();
      var expiredCount = 0;
      adminDio = createAnyBotDio(
        baseUrl: _liveUrl,
        tokenStore: adminStore,
        onSessionExpired: () => expiredCount++,
      );
      adminAuth = AuthRepository(adminDio);
      adminRepo = AdminRepository(adminDio);
      provRepo = ProvidersRepository(adminDio);
      botsRepo = BotsRepository(adminDio);
      chatRepo = ChatRepository(adminDio);
      memRepo = MemoriesRepository(adminDio);
      routRepo = RoutinesRepository(adminDio);
      mcpRepo = McpRepository(adminDio);

      // Setup admin
      final setupTok = await adminAuth.setupAdmin(
        email: adminEmail,
        username: adminUser,
        password: adminPass,
      );
      expect(setupTok.accessToken, isNotEmpty);
      expect(setupTok.refreshToken, isNotEmpty);
      expect(setupTok.user.role, 'admin');
      await adminStore.saveTokens(
        accessToken: setupTok.accessToken,
        refreshToken: setupTok.refreshToken,
      );
      adminFirstRefresh = setupTok.refreshToken;

      // Setup status now needsSetup=false
      final status = await adminAuth.getSetupStatus();
      expect(status.needsSetup, isFalse);

      // Wrong password on login does NOT trigger refresh/logout
      await expectLater(
        () => adminAuth.login(login: adminEmail, password: 'WrongPassword!1'),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 'statusCode', 401)),
      );
      expect(expiredCount, 0);

      // Real login
      final loginTok = await adminAuth.login(login: adminEmail, password: adminPass);
      expect(loginTok.user.email, adminEmail);
      adminFirstRefresh = loginTok.refreshToken;
      adminAccess = loginTok.accessToken;
      await adminStore.saveTokens(
        accessToken: loginTok.accessToken,
        refreshToken: loginTok.refreshToken,
      );

      // getMe works with Bearer only
      final me = await adminAuth.getMe();
      expect(me.username, adminUser);
      expect(me.isAdmin, isTrue);

      // Force 401 single-flight JSON refresh rotation by corrupting access token only
      await adminStore.saveTokens(
        accessToken: 'invalid-expired-access-token',
        refreshToken: adminFirstRefresh!,
      );
      final concurrent = await Future.wait([
        adminAuth.getMe(),
        adminRepo.getHealth(),
      ]);
      expect(concurrent.length, 2);
      expect(expiredCount, 0);
      adminRotatedRefresh = await adminStore.readRefreshToken();
      adminAccess = await adminStore.readAccessToken();
      expect(adminRotatedRefresh, isNotNull);
      expect(adminRotatedRefresh, isNot(equals(adminFirstRefresh)));
      expect(adminAccess, isNot('invalid-expired-access-token'));

      // Reusing old rotated refresh token fails with 401
      final rawDio = Dio(BaseOptions(baseUrl: _liveUrl));
      await expectLater(
        () => rawDio.post<dynamic>(
          '/api/v1/auth/refresh',
          data: {'refresh_token': adminFirstRefresh},
        ),
        throwsA(isA<DioException>().having((e) => e.response?.statusCode, 'status', 401)),
      );
      rawDio.close();
    });

    test('03. Providers CRUD + Test Connection against mock LLM', () async {
      final created = await provRepo.createProvider(
        name: 'QA Mock OpenAI',
        type: 'openai-compatible',
        baseUrl: _mockLlmInternal,
        apiKey: 'sk-mock-secret-key-12345',
        scope: 'server',
      );
      providerId = created.id;
      expect(created.hasApiKey, isTrue);

      final testRes = await provRepo.testSavedProvider(providerId!);
      expect(testRes.ok, isTrue, reason: testRes.error ?? 'test failed');

      final models = await provRepo.listModels(providerId!);
      expect(models, isNotEmpty);

      // Patch name without api_key should keep existing key
      final updated = await provRepo.updateProvider(
        providerId!,
        name: 'QA Mock OpenAI Renamed',
      );
      expect(updated.name, 'QA Mock OpenAI Renamed');
      expect(updated.hasApiKey, isTrue);
    });

    test('04. Bots CRUD (BUG-M3-03 partial PATCH preserves unset fields; explicit clears work)', () async {
      final created = await botsRepo.createBot(
        name: 'QA M3 Bot',
        description: 'Original description',
        systemPrompt: 'You are a helpful QA assistant.',
        providerId: providerId,
        modelId: 'mock-gpt-4o',
        temperature: 0.3,
        enabledTools: const EnabledToolsModel(memory: true, webSearch: true),
        executionPolicy: 'safe_reads_auto',
      );
      botId = created.id;
      expect(created.name, 'QA M3 Bot');
      expect(created.description, 'Original description');
      expect(created.providerId, providerId);
      expect(created.modelId, 'mock-gpt-4o');

      // Duplicate bot & delete duplicate
      final dup = await botsRepo.duplicateBot(botId!);
      expect(dup.id, isNot(botId));
      await botsRepo.deleteBot(dup.id, conversations: 'delete');

      // BUG-M3-03 regression: rename-only partial PATCH must NOT wipe
      // description / provider_id / model_id on the live backend.
      final renamed = await botsRepo.updateBot(botId!, name: 'QA M3 Bot Renamed');
      stdout.writeln('BOT_PATCH_CHECK: desc=${renamed.description}, provider=${renamed.providerId}, model=${renamed.modelId}');
      expect(renamed.name, 'QA M3 Bot Renamed');
      expect(renamed.description, 'Original description',
          reason: 'BUG-M3-03: description must survive a rename-only PATCH');
      expect(renamed.providerId, providerId,
          reason: 'BUG-M3-03: provider_id must survive a rename-only PATCH');
      expect(renamed.modelId, 'mock-gpt-4o',
          reason: 'BUG-M3-03: model_id must survive a rename-only PATCH');

      // Persisted state (not just the PATCH response) must be intact too.
      Future<BotModel> reload() async =>
          (await botsRepo.listBots()).firstWhere((b) => b.id == botId);
      final persisted = await reload();
      expect(persisted.name, 'QA M3 Bot Renamed');
      expect(persisted.description, 'Original description');
      expect(persisted.providerId, providerId);
      expect(persisted.modelId, 'mock-gpt-4o');

      // Changing only the description must leave provider/model intact.
      final redescribed =
          await botsRepo.updateBot(botId!, description: 'Updated description');
      expect(redescribed.description, 'Updated description');
      expect(redescribed.providerId, providerId);
      expect(redescribed.modelId, 'mock-gpt-4o');

      // Explicit clears must still work (clear* flags send null).
      final clearedDesc =
          await botsRepo.updateBot(botId!, clearDescription: true);
      expect(clearedDesc.description, anyOf(isNull, isEmpty));
      expect(clearedDesc.providerId, providerId);
      expect(clearedDesc.modelId, 'mock-gpt-4o');

      final clearedModel = await botsRepo.updateBot(botId!, clearModelId: true);
      expect(clearedModel.modelId, anyOf(isNull, isEmpty));
      expect(clearedModel.providerId, providerId);

      final clearedProv =
          await botsRepo.updateBot(botId!, clearProviderId: true);
      expect(clearedProv.providerId, anyOf(isNull, isEmpty));
      final afterClears = await reload();
      stdout.writeln('BOT_CLEAR_CHECK: desc=${afterClears.description}, provider=${afterClears.providerId}, model=${afterClears.modelId}');
      expect(afterClears.description, anyOf(isNull, isEmpty));
      expect(afterClears.providerId, anyOf(isNull, isEmpty));
      expect(afterClears.modelId, anyOf(isNull, isEmpty));

      // Re-apply provider/model/description so chat tests work cleanly
      final restored = await botsRepo.updateBot(
        botId!,
        description: 'Original description',
        providerId: providerId,
        modelId: 'mock-gpt-4o',
      );
      expect(restored.providerId, providerId);
      expect(restored.modelId, 'mock-gpt-4o');
      expect(restored.description, 'Original description');
    });

    test('05. File upload + authenticated download (/api/v1/files/{id}/content)', () async {
      final content = 'AnyBot M3 live file upload/download check ✅\nLine 2';
      final bytes = Uint8List.fromList(utf8.encode(content));
      final rec = await chatRepo.uploadFileBytes(
        bytes: bytes,
        fileName: 'm3_check.txt',
        mimeType: 'text/plain',
        botId: botId,
      );
      uploadedFileId = rec.id;
      expect(rec.originalName, 'm3_check.txt');

      final meta = await chatRepo.getFileMetadata(uploadedFileId!);
      expect(meta.id, uploadedFileId);

      final downloaded = await chatRepo.fetchFileBytes(uploadedFileId!, download: true);
      expect(utf8.decode(downloaded), content);

      // Unauthenticated download MUST fail with 401
      final noAuthDio = Dio(BaseOptions(baseUrl: _liveUrl));
      await expectLater(
        () => noAuthDio.get<dynamic>('/api/v1/files/$uploadedFileId/content?download=true'),
        throwsA(isA<DioException>().having((e) => e.response?.statusCode, 'status', 401)),
      );
      noAuthDio.close();
    });

    test('06. SSE Chat streaming, message history, re-attach & Stop generation', () async {
      final conv = await chatRepo.createConversation(
        botId: botId!,
        title: 'M3 Live SSE Chat',
      );
      conversationId = conv.id;

      // Normal streaming turn
      final events = await chatRepo
          .sendMessageStream(
            conversationId: conversationId!,
            content: 'Hello from Flutter M3 live test',
            fileIds: uploadedFileId != null ? [uploadedFileId!] : const [],
          )
          .toList();

      expect(events.whereType<SseMessageStartEvent>(), isNotEmpty,
          reason: 'Expected message_start event; got $events');
      expect(events.whereType<SseTokenEvent>(), isNotEmpty,
          reason: 'Expected token events; got $events');
      expect(events.whereType<SseMessageEndEvent>(), isNotEmpty,
          reason: 'Expected message_end event; got $events');

      final history = await chatRepo.listMessages(conversationId!);
      expect(history.length, greaterThanOrEqualTo(2));
      expect(history.any((m) => m.role == 'assistant'), isTrue);

      // Re-attach stream check (after_seq=0)
      final reattachEvents = await chatRepo
          .attachStream(conversationId: conversationId!, afterSeq: 0)
          .timeout(const Duration(seconds: 5), onTimeout: (s) => s.close())
          .toList();
      expect(reattachEvents, isA<List<SseEvent>>());

      // Stop generation mid-stream
      final cancelToken = CancelToken();
      String? activeMsgId;
      bool stopSent = false;
      await for (final ev in chatRepo.sendMessageStream(
        conversationId: conversationId!,
        content: 'slow please stream slowly for stop test',
        cancelToken: cancelToken,
      )) {
        if (ev is SseMessageStartEvent) {
          activeMsgId = ev.messageId;
          await chatRepo.stopGeneration(
            conversationId: conversationId!,
            messageId: activeMsgId,
          );
          stopSent = true;
          cancelToken.cancel('user stopped');
          break;
        }
      }
      expect(stopSent, isTrue, reason: 'Stop should fire on message_start');
      stdout.writeln('STOP_CHECK: activeMsgId=$activeMsgId, stopSent=$stopSent');
    });

    test('07. Memories CRUD', () async {
      final created = await memRepo.createMemory(
        content: 'User prefers concise Dart test reports.',
        scope: 'global',
        tags: const ['qa', 'm3'],
      );
      memoryId = created.id;
      expect(created.scope, 'global');

      final list = await memRepo.listMemories(scope: 'global', query: 'Dart');
      expect(list.any((m) => m.id == memoryId), isTrue);

      final updated = await memRepo.updateMemory(
        memoryId!,
        content: 'User prefers concise Flutter test reports.',
      );
      expect(updated.content, contains('Flutter'));

      await memRepo.deleteMemory(memoryId!);
    });

    test('08. Routines CRUD + Pause/Resume + Run Now + Runs history', () async {
      final created = await routRepo.createRoutine(
        botId: botId!,
        name: 'QA M3 Routine',
        prompt: 'Say hi concisely.',
        scheduleType: 'interval',
        scheduleExpr: '60m',
        timezone: 'UTC',
        deliveryMode: 'dedicated',
      );
      routineId = created.id;
      expect(created.isPaused, isFalse);

      final paused = await routRepo.pauseRoutine(routineId!);
      expect(paused.isPaused, isTrue);

      final resumed = await routRepo.resumeRoutine(routineId!);
      expect(resumed.isPaused, isFalse);

      final run = await routRepo.runNow(routineId!);
      expect(run.routineId, routineId);

      // Give background execution a moment
      await Future<void>.delayed(const Duration(seconds: 2));
      final runs = await routRepo.listRuns(routineId!);
      expect(runs, isNotEmpty);

      await routRepo.deleteRoutine(routineId!);
    });

    test('09. MCP Servers CRUD + Refresh + List Tools', () async {
      final created = await mcpRepo.createServer(
        name: 'QA Mock MCP',
        transport: 'streamable-http',
        scope: 'server',
        url: _mockMcpInternal,
        headers: const {'X-Test': 'mcp-test-TOKEN-7788'},
      );
      mcpServerId = created.id;
      expect(created.name, 'QA Mock MCP');

      final refreshed = await mcpRepo.refreshServer(mcpServerId!);
      stdout.writeln('MCP_REFRESH_CHECK: status=${refreshed.healthStatus}, error=${refreshed.lastError}');

      final tools = await mcpRepo.listTools(mcpServerId!);
      stdout.writeln('MCP_TOOLS_COUNT: ${tools.length}');

      expect(refreshed.healthStatus, 'healthy', reason: refreshed.lastError ?? 'mcp unhealthy');
      expect(tools, isNotEmpty);
      // Personal scope MUST reject private URL even when MCP_ALLOW_PRIVATE_URLS=true
      await expectLater(
        () => mcpRepo.createServer(
          name: 'Blocked Personal MCP',
          transport: 'streamable-http',
          scope: 'personal',
          url: _mockMcpInternal,
        ),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'ssrf_blocked')),
      );
      await mcpRepo.deleteServer(mcpServerId!);
    });

    test('10. Admin creates must_change_password user, 403 gating, password change, Admin 403 guard & logout', () async {
      final created = await adminRepo.createUser(
        email: stdEmail,
        username: stdUser,
        password: stdTempPass,
        role: 'user',
        mustChangePassword: true,
      );
      stdUserId = created.id;
      expect(created.mustChangePassword, isTrue);
      expect(created.role, 'user');

      // Login as standard user
      final stdStore = MemoryTokenStore();
      var stdAdminForbiddenFired = false;
      final stdDio = createAnyBotDio(
        baseUrl: _liveUrl,
        tokenStore: stdStore,
        onAdminForbidden: () => stdAdminForbiddenFired = true,
      );
      final stdAuth = AuthRepository(stdDio);
      final stdAdmin = AdminRepository(stdDio);
      final stdBots = BotsRepository(stdDio);

      final stdTok = await stdAuth.login(login: stdEmail, password: stdTempPass);
      expect(stdTok.user.mustChangePassword, isTrue);
      await stdStore.saveTokens(
        accessToken: stdTok.accessToken,
        refreshToken: stdTok.refreshToken,
      );

      // Blocked from normal endpoints with 403 while must_change_password=true
      await expectLater(
        () => stdBots.listBots(),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 'statusCode', 403)),
      );

      // Wrong current password on change-password must NOT clear tokens
      await expectLater(
        () => stdAuth.changePassword(
          currentPassword: 'WrongCurrentPassword!1',
          newPassword: stdNewPass,
        ),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 'statusCode', 401)),
      );
      expect(await stdStore.readRefreshToken(), isNotNull);

      // Change password clears must_change_password and rotates tokens
      final changed = await stdAuth.changePassword(
        currentPassword: stdTempPass,
        newPassword: stdNewPass,
      );
      expect(changed.user.mustChangePassword, isFalse);
      await stdStore.saveTokens(
        accessToken: changed.accessToken,
        refreshToken: changed.refreshToken,
      );

      // Standard user accessing /api/v1/admin/* returns 403 and triggers onAdminForbidden
      await expectLater(
        () => stdAdmin.listUsers(),
        throwsA(isA<ApiException>().having((e) => e.statusCode, 'statusCode', 403)),
      );
      expect(stdAdminForbiddenFired, isTrue);

      // Logout revokes refresh token
      final stdRefresh = await stdStore.readRefreshToken();
      await stdAuth.logout(refreshToken: stdRefresh);
      final rawDio = Dio(BaseOptions(baseUrl: _liveUrl));
      await expectLater(
        () => rawDio.post<dynamic>(
          '/api/v1/auth/refresh',
          data: {'refresh_token': stdRefresh},
        ),
        throwsA(isA<DioException>().having((e) => e.response?.statusCode, 'status', 401)),
      );
      rawDio.close();
      stdDio.close();

      // Admin settings & users verification
      final settings = await adminRepo.getSettings();
      expect(settings.allowRegistration, isA<bool>());
      final users = await adminRepo.listUsers();
      expect(users.any((u) => u.id == stdUserId), isTrue);

      // Cleanup provider/bot/conv
      if (conversationId != null) await chatRepo.deleteConversation(conversationId!);
      if (botId != null) await botsRepo.deleteBot(botId!, conversations: 'delete');
      if (providerId != null) await provRepo.deleteProvider(providerId!);

      // Logout admin
      final finalRefresh = await adminStore.readRefreshToken();
      await adminAuth.logout(refreshToken: finalRefresh);
      adminDio.close();
    });
  }, skip: shouldSkip ? 'Set --dart-define=ANYBOT_LIVE_URL=http://127.0.0.1:18080 to run live API tests' : false);
}
