/// Backend API path constants matching /api/v1/* routes.
abstract final class ApiEndpoints {
  static const String apiPrefix = '/api/v1';

  // Health
  static const String health = '/api/v1/health';

  // Auth
  static const String authSetupStatus = '/api/v1/auth/setup-status';
  static const String authSetup = '/api/v1/auth/setup';
  static const String authRegister = '/api/v1/auth/register';
  static const String authLogin = '/api/v1/auth/login';
  static const String authRefresh = '/api/v1/auth/refresh';
  static const String authLogout = '/api/v1/auth/logout';
  static const String authMe = '/api/v1/auth/me';
  static const String authChangePassword = '/api/v1/auth/change-password';

  /// Paths excluded from automatic 401 refresh interception (§15.4 #7).
  static const Set<String> refreshExcludedPaths = {
    authLogin,
    authRegister,
    authSetup,
    authRefresh,
    authChangePassword,
  };

  // Users
  static const String usersMe = '/api/v1/users/me';

  // Bots
  static const String bots = '/api/v1/bots';
  static String bot(String id) => '/api/v1/bots/$id';
  static String botDuplicate(String id) => '/api/v1/bots/$id/duplicate';

  // Providers
  static const String providers = '/api/v1/providers';
  static String provider(String id) => '/api/v1/providers/$id';
  static const String providerTestUnsaved = '/api/v1/providers/test';
  static String providerTest(String id) => '/api/v1/providers/$id/test';
  static String providerModels(String id) => '/api/v1/providers/$id/models';

  // Conversations & Streaming
  static const String conversations = '/api/v1/conversations';
  static String conversation(String id) => '/api/v1/conversations/$id';
  static String conversationMessages(String id) =>
      '/api/v1/conversations/$id/messages';
  static String conversationDelegations(String id) =>
      '/api/v1/conversations/$id/delegations';
  static String conversationStop(String conversationId, String messageId) =>
      '/api/v1/conversations/$conversationId/messages/$messageId/stop';
  static String conversationStream(String id) =>
      '/api/v1/conversations/$id/stream';

  // Group Rooms (Milestone 4, §16.3)
  static const String rooms = '/api/v1/rooms';
  static String room(String id) => '/api/v1/rooms/$id';
  static String roomParticipants(String id) => '/api/v1/rooms/$id/participants';
  static String roomParticipant(String roomId, String botId) =>
      '/api/v1/rooms/$roomId/participants/$botId';
  static String roomMessages(String id) => '/api/v1/rooms/$id/messages';
  static String roomStream(String id) => '/api/v1/rooms/$id/stream';
  static String roomStop(String id) => '/api/v1/rooms/$id/stop';

  // Workflows & Management Audit (M5)
  static String roomWorkflows(String roomId) => '/api/v1/rooms/$roomId/workflows';
  static String workflow(String id) => '/api/v1/workflows/$id';
  static const String managementAudit = '/api/v1/management-audit';

  // Files
  static const String files = '/api/v1/files';
  static String file(String id) => '/api/v1/files/$id';
  static String fileContent(String id, {bool download = false}) =>
      download
          ? '/api/v1/files/$id/content?download=true'
          : '/api/v1/files/$id/content';

  // Approvals
  static const String approvals = '/api/v1/approvals';
  static String approvalApprove(String id) => '/api/v1/approvals/$id/approve';
  static String approvalDeny(String id) => '/api/v1/approvals/$id/deny';

  // Memories
  static const String memories = '/api/v1/memories';
  static String memory(String id) => '/api/v1/memories/$id';

  // Routines
  static const String routines = '/api/v1/routines';
  static String routine(String id) => '/api/v1/routines/$id';
  static String routinePause(String id) => '/api/v1/routines/$id/pause';
  static String routineResume(String id) => '/api/v1/routines/$id/resume';
  static String routineRun(String id) => '/api/v1/routines/$id/run';
  static String routineRuns(String id) => '/api/v1/routines/$id/runs';

  // MCP Servers
  static const String mcpServers = '/api/v1/mcp/servers';
  static String mcpServer(String id) => '/api/v1/mcp/servers/$id';
  static String mcpServerRefresh(String id) =>
      '/api/v1/mcp/servers/$id/refresh';
  static String mcpServerTools(String id) => '/api/v1/mcp/servers/$id/tools';

  // Admin
  static const String adminPrefix = '/api/v1/admin';
  static const String adminUsers = '/api/v1/admin/users';
  static String adminUser(String id) => '/api/v1/admin/users/$id';
  static String adminUserResetPassword(String id) =>
      '/api/v1/admin/users/$id/reset-password';
  static const String adminSettings = '/api/v1/admin/settings';
  static const String adminHealth = '/api/v1/admin/health';
}
