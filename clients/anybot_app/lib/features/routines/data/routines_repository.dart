import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_error.dart';
import '../../../core/api/endpoints.dart';
import '../../../core/auth/auth_state.dart';
import '../models/routine_model.dart';

class RoutinesRepository {
  RoutinesRepository(this._dio);

  final Dio _dio;

  Future<List<RoutineModel>> listRoutines({String? botId, String? status}) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.routines,
        queryParameters: {
          if (botId != null && botId.isNotEmpty) 'bot_id': botId,
          if (status != null && status.isNotEmpty) 'status': status,
        },
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => RoutineModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoutineModel> createRoutine({
    required String botId,
    required String name,
    required String prompt,
    required String scheduleType,
    required String scheduleExpr,
    required String timezone,
    required String deliveryMode,
    String? conversationId,
  }) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.routines,
        data: {
          'bot_id': botId,
          'name': name,
          'prompt': prompt,
          'schedule_type': scheduleType,
          'schedule_expr': scheduleExpr,
          'timezone': timezone,
          'delivery_mode': deliveryMode,
          'conversation_id':
              deliveryMode == 'existing' ? conversationId : null,
        },
      );
      return RoutineModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoutineModel> updateRoutine(
    String routineId, {
    String? botId,
    String? name,
    String? prompt,
    String? scheduleType,
    String? scheduleExpr,
    String? timezone,
    String? deliveryMode,
    String? conversationId,
    bool? isPaused,
  }) async {
    try {
      final data = <String, dynamic>{
        'bot_id': ?botId,
        'name': ?name,
        'prompt': ?prompt,
        'schedule_type': ?scheduleType,
        'schedule_expr': ?scheduleExpr,
        'timezone': ?timezone,
        'delivery_mode': ?deliveryMode,
        if (deliveryMode != null)
          'conversation_id':
              deliveryMode == 'existing' ? conversationId : null,
        'is_paused': ?isPaused,
      };
      final res = await _dio.patch<Map<String, dynamic>>(
        ApiEndpoints.routine(routineId),
        data: data,
      );
      return RoutineModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<void> deleteRoutine(String routineId) async {
    try {
      await _dio.delete<void>(ApiEndpoints.routine(routineId));
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoutineModel> pauseRoutine(String routineId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.routinePause(routineId),
      );
      return RoutineModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoutineModel> resumeRoutine(String routineId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.routineResume(routineId),
      );
      return RoutineModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<RoutineRunModel> runNow(String routineId) async {
    try {
      final res = await _dio.post<Map<String, dynamic>>(
        ApiEndpoints.routineRun(routineId),
      );
      return RoutineRunModel.fromJson(res.data ?? const {});
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }

  Future<List<RoutineRunModel>> listRuns(String routineId) async {
    try {
      final res = await _dio.get<List<dynamic>>(
        ApiEndpoints.routineRuns(routineId),
        queryParameters: {'limit': 50},
      );
      return (res.data ?? const [])
          .whereType<Map>()
          .map((m) => RoutineRunModel.fromJson(Map<String, dynamic>.from(m)))
          .toList();
    } on DioException catch (e) {
      throw ApiException.fromDioException(e);
    }
  }
}

final routinesRepositoryProvider = Provider<RoutinesRepository>((ref) {
  ref.watch(sessionEpochProvider);
  return RoutinesRepository(ref.watch(apiDioProvider));
});
