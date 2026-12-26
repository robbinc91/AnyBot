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

  // Providers
  static const String providers = '/api/v1/providers';
  static String providerModels(String id) => '/api/v1/providers/$id/models';

  // Conversations & Streaming
  static const String conversations = '/api/v1/conversations';
  static String conversation(String id) => '/api/v1/conversations/$id';
  static String conversationMessages(String id) =>
      '/api/v1/conversations/$id/messages';
  static String conversationStop(String conversationId, String messageId) =>
      '/api/v1/conversations/$conversationId/messages/$messageId/stop';
  static String conversationStream(String id) =>
      '/api/v1/conversations/$id/stream';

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

  // Admin
  static const String adminPrefix = '/api/v1/admin';
}
