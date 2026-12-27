import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_error.dart';
import '../../../core/api/endpoints.dart';
import '../../../core/auth/auth_state.dart';
import '../../../core/sse/sse_client.dart';
import '../../../core/sse/sse_event.dart';
import '../../chat/models/message.dart';
import '../models/room_models.dart';

class RoomsRepository {
  RoomsRepository(this._dio) : _sseClient = SseClient(_dio);

  final Dio _dio;
  final SseClient _sseClient;

  Future<List<RoomModel>> listRooms() async {
    try {
      final res = await _dio.get<List<dynamic>>(ApiEndpoints.rooms);
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => RoomModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoomModel> getRoom(String roomId) async {
    try {
      final res = await _dio.get<Map<String, dynamic>>(ApiEndpoints.room(roomId));
      return RoomModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoomModel> createRoom({
    required String title,
    required List<String> botIds,
    String? roomInstructions,
    RoomRoutingMode routingMode = 'leader',
    String? leaderBotId,
    String? coordinatorBotId,
    int? maxBotTurns,
    int workflowMaxTurns = 20,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.rooms,
        data: {
          'title': title.trim(),
          'bot_ids': botIds,
          if (roomInstructions != null && roomInstructions.trim().isNotEmpty)
            'room_instructions': roomInstructions.trim(),
          'routing_mode': routingMode,
          if (leaderBotId != null && leaderBotId.isNotEmpty)
            'leader_bot_id': leaderBotId,
          if (coordinatorBotId != null && coordinatorBotId.isNotEmpty)
            'coordinator_bot_id': coordinatorBotId,
          'max_bot_turns': ?maxBotTurns,
          'workflow_max_turns': workflowMaxTurns.clamp(1, 50),
        },
      );
      return RoomModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoomModel> updateRoom(
    String roomId, {
    String? title,
    String? roomInstructions,
    bool clearRoomInstructions = false,
    RoomRoutingMode? routingMode,
    String? leaderBotId,
    bool clearLeaderBotId = false,
    String? coordinatorBotId,
    bool clearCoordinatorBotId = false,
    int? maxBotTurns,
    int? workflowMaxTurns,
  }) async {
    try {
      final data = <String, dynamic>{
        if (title != null) 'title': title.trim(),
        if (roomInstructions != null)
          'room_instructions': roomInstructions.trim()
        else if (clearRoomInstructions)
          'room_instructions': null,
        'routing_mode': ?routingMode,
        if (leaderBotId != null)
          'leader_bot_id': leaderBotId
        else if (clearLeaderBotId)
          'leader_bot_id': null,
        if (coordinatorBotId != null)
          'coordinator_bot_id': coordinatorBotId
        else if (clearCoordinatorBotId)
          'coordinator_bot_id': null,
        'max_bot_turns': ?maxBotTurns,
        if (workflowMaxTurns != null)
          'workflow_max_turns': workflowMaxTurns.clamp(1, 50),
      };
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.room(roomId),
        data: data,
      );
      return RoomModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> deleteRoom(String roomId) async {
    try {
      await _dio.delete<void>(ApiEndpoints.room(roomId));
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoomModel> addParticipant({
    required String roomId,
    required String botId,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.roomParticipants(roomId),
        data: {'bot_id': botId},
      );
      return RoomModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoomModel> removeParticipant({
    required String roomId,
    required String botId,
  }) async {
    try {
      final res = await _dio.delete<Map<String, dynamic>>(
        ApiEndpoints.roomParticipant(roomId, botId),
      );
      return RoomModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<MessageModel>> listRoomMessages(
    String roomId, {
    int? afterSeq,
  }) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.roomMessages(roomId),
        queryParameters: {
          if (afterSeq != null && afterSeq > 0) 'after_seq': afterSeq,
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

  Stream<SseEvent> sendRoomMessageStream({
    required String roomId,
    required String content,
    List<String> fileIds = const [],
    CancelToken? cancelToken,
  }) {
    return _sseClient.postStream(
      ApiEndpoints.roomMessages(roomId),
      body: {
        'content': content,
        if (fileIds.isNotEmpty) 'file_ids': fileIds,
      },
      cancelToken: cancelToken,
    );
  }

  Stream<SseEvent> attachRoomStream({
    required String roomId,
    int? afterSeq,
    CancelToken? cancelToken,
  }) {
    return _sseClient.getStream(
      ApiEndpoints.roomStream(roomId),
      queryParameters: {
        if (afterSeq != null && afterSeq > 0) 'after_seq': afterSeq,
      },
      cancelToken: cancelToken,
    );
  }

  Future<StopRoomResponseModel> stopRoom(String roomId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.roomStop(roomId),
      );
      return StopRoomResponseModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<WorkflowModel>> listWorkflows(String roomId) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.roomWorkflows(roomId),
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => WorkflowModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<WorkflowModel> getWorkflow(String workflowId) async {
    try {
      final res = await _dio.get<Map<String, dynamic>>(
        ApiEndpoints.workflow(workflowId),
      );
      return WorkflowModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<WorkflowModel> createWorkflow(
    String roomId, {
    required String name,
    String description = '',
    String rules = '',
    bool isDefault = false,
    required List<WorkflowStepModel> steps,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.roomWorkflows(roomId),
        data: {
          'name': name.trim(),
          'description': description.trim(),
          'rules': rules.trim(),
          'is_default': isDefault,
          'steps': steps.map((s) => s.toJson()).toList(),
        },
      );
      return WorkflowModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<WorkflowModel> updateWorkflow(
    String workflowId, {
    String? name,
    String? description,
    String? rules,
    bool? isDefault,
    List<WorkflowStepModel>? steps,
  }) async {
    try {
      final data = <String, dynamic>{
        if (name != null) 'name': name.trim(),
        if (description != null) 'description': description.trim(),
        if (rules != null) 'rules': rules.trim(),
        'is_default': ?isDefault,
        if (steps != null) 'steps': steps.map((s) => s.toJson()).toList(),
      };
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.workflow(workflowId),
        data: data,
      );
      return WorkflowModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> deleteWorkflow(String workflowId) async {
    try {
      await _dio.delete<void>(ApiEndpoints.workflow(workflowId));
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<DelegationRecordModel>> listConversationDelegations(
    String conversationId,
  ) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.conversationDelegations(conversationId),
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) =>
              DelegationRecordModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

/// Focused repository alias for conversation delegation audit records.
class DelegationsRepository {
  DelegationsRepository(this._dio);

  final Dio _dio;

  Future<List<DelegationRecordModel>> listDelegations(
    String conversationId,
  ) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.conversationDelegations(conversationId),
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) =>
              DelegationRecordModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

final roomsRepositoryProvider = Provider<RoomsRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return RoomsRepository(ref.watch(apiDioProvider));
});

final delegationsRepositoryProvider = Provider<DelegationsRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return DelegationsRepository(ref.watch(apiDioProvider));
});
