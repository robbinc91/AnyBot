import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http_parser/http_parser.dart';
import 'package:mime/mime.dart';

import '../../../core/api/api_error.dart';
import '../../../core/api/endpoints.dart';
import '../../../core/auth/auth_state.dart';
import '../../../core/sse/sse_client.dart';
import '../../../core/sse/sse_event.dart';
import '../models/bot.dart';
import '../models/conversation.dart';
import '../models/file_record.dart';
import '../models/message.dart';
import '../models/provider_info.dart';
import '../models/tool_approval.dart';

class ChatRepository {
  ChatRepository(this._dio) : _sse = SseClient(_dio);

  final Dio _dio;
  final SseClient _sse;

  Future<List<BotModel>> listBots() async {
    try {
      final res = await _dio.get<List<dynamic>>(ApiEndpoints.bots);
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => BotModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<ProviderSummary>> listProviders() async {
    try {
      final res = await _dio.get<List<dynamic>>(ApiEndpoints.providers);
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => ProviderSummary.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<ModelInfo>> listProviderModels(String providerId) async {
    try {
      final res =
          await _dio.get<List<dynamic>>(ApiEndpoints.providerModels(providerId));
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => ModelInfo.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<ConversationModel>> listConversations({
    String? query,
    String? botId,
    int limit = 100,
  }) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.conversations,
        queryParameters: {
          'limit': limit,
          if (query != null && query.trim().isNotEmpty) 'q': query.trim(),
          if (botId != null && botId.isNotEmpty) 'bot_id': botId,
        },
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => ConversationModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<ConversationModel> createConversation({
    required String botId,
    String title = 'New conversation',
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.conversations,
        data: {
          'bot_id': botId,
          'title': title,
        },
      );
      return ConversationModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<ConversationModel> updateConversation(
    String conversationId, {
    String? title,
    bool updateOverrides = false,
    String? providerIdOverride,
    String? modelIdOverride,
    bool? isArchived,
  }) async {
    try {
      final body = <String, dynamic>{};
      if (title != null) body['title'] = title;
      if (isArchived != null) body['is_archived'] = isArchived;
      if (updateOverrides) {
        // Explicit keys (including null) trigger model_fields_set on backend to clear overrides.
        body['provider_id_override'] = providerIdOverride;
        body['model_id_override'] = modelIdOverride;
      }
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.conversation(conversationId),
        data: body,
      );
      return ConversationModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> deleteConversation(String conversationId) async {
    try {
      await _dio.delete<void>(ApiEndpoints.conversation(conversationId));
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<MessageModel>> listMessages(
    String conversationId, {
    int? afterSeq,
    int limit = 200,
  }) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.conversationMessages(conversationId),
        queryParameters: {
          'limit': limit,
          'after_seq': ?afterSeq,
        },
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => MessageModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Stream<SseEvent> sendMessageStream({
    required String conversationId,
    required String content,
    List<String> fileIds = const [],
    CancelToken? cancelToken,
  }) {
    return _sse.postStream(
      ApiEndpoints.conversationMessages(conversationId),
      body: {
        'content': content,
        'file_ids': fileIds,
      },
      cancelToken: cancelToken,
    );
  }

  Stream<SseEvent> attachStream({
    required String conversationId,
    int? afterSeq,
    CancelToken? cancelToken,
  }) {
    return _sse.getStream(
      ApiEndpoints.conversationStream(conversationId),
      queryParameters: {
        'after_seq': ?afterSeq,
      },
      cancelToken: cancelToken,
    );
  }

  Future<void> stopGeneration({
    required String conversationId,
    required String messageId,
  }) async {
    try {
      await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.conversationStop(conversationId, messageId),
      );
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<FileRecordModel> uploadFileBytes({
    required Uint8List bytes,
    required String fileName,
    String? mimeType,
    String? conversationId,
    String? botId,
  }) async {
    try {
      final resolvedMime =
          mimeType ?? lookupMimeType(fileName) ?? 'application/octet-stream';
      final formData = FormData.fromMap({
        'file': MultipartFile.fromBytes(
          bytes,
          filename: fileName,
          contentType: MediaType.parse(resolvedMime),
        ),
        'conversation_id': ?conversationId,
        'bot_id': ?botId,
      });
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.files,
        data: formData,
        options: Options(contentType: 'multipart/form-data'),
      );
      return FileRecordModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<FileRecordModel> uploadFilePath({
    required String path,
    required String fileName,
    String? mimeType,
    String? conversationId,
    String? botId,
  }) async {
    try {
      final resolvedMime =
          mimeType ?? lookupMimeType(fileName) ?? 'application/octet-stream';
      final formData = FormData.fromMap({
        'file': await MultipartFile.fromFile(
          path,
          filename: fileName,
          contentType: MediaType.parse(resolvedMime),
        ),
        'conversation_id': ?conversationId,
        'bot_id': ?botId,
      });
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.files,
        data: formData,
        options: Options(contentType: 'multipart/form-data'),
      );
      return FileRecordModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<Uint8List> fetchFileBytes(
    String fileId, {
    bool download = false,
  }) async {
    try {
      final res = await _dio.get<List<int>>(
        ApiEndpoints.fileContent(fileId, download: download),
        options: Options(
          responseType: ResponseType.bytes,
          headers: const {'Accept': '*/*'},
        ),
      );
      return Uint8List.fromList(res.data ?? const []);
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<FileRecordModel> getFileMetadata(String fileId) async {
    try {
      final res = await _dio.get<Map<String, dynamic>>(ApiEndpoints.file(fileId));
      return FileRecordModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<ToolApprovalModel>> listApprovals({String? status}) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.approvals,
        queryParameters: {
          'status': ?status,
        },
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => ToolApprovalModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<ToolApprovalModel> approveToolCall(String approvalId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.approvalApprove(approvalId),
      );
      return ToolApprovalModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<ToolApprovalModel> denyToolCall(String approvalId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.approvalDeny(approvalId),
      );
      return ToolApprovalModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

final chatRepositoryProvider = Provider<ChatRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return ChatRepository(ref.watch(apiDioProvider));
});

/// Fetches authenticated image bytes for vision thumbnail preview, cached per session.
final authenticatedFileBytesProvider =
    FutureProvider.family<Uint8List, String>((ref, fileId) async {
  ref.watch(sessionEpochProvider);
  return ref.read(chatRepositoryProvider).fetchFileBytes(fileId, download: false);
});
