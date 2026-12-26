import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';

import '../api/api_error.dart';
import 'sse_event.dart';

/// Parses an arbitrary UTF-8 byte stream into typed [SseEvent] frames.
/// Handles split multibyte UTF-8 sequences, CRLF/LF line endings, comments,
/// multi-line data fields, id/event fields, and ignores unknown event types safely.
Stream<SseEvent> parseSseByteStream(Stream<List<int>> byteStream) async* {
  final lineStream = byteStream
      .transform(utf8.decoder)
      .transform(const LineSplitter());

  String? currentEvent;
  String? currentId;
  final dataLines = <String>[];

  SseEvent? flush() {
    if (dataLines.isEmpty && currentEvent == null) {
      currentId = null;
      return null;
    }
    final eventType = currentEvent ?? 'message';
    final data = dataLines.join('\n');
    final id = currentId;
    currentEvent = null;
    currentId = null;
    dataLines.clear();
    return SseEvent.parse(eventType: eventType, data: data, id: id);
  }

  await for (final line in lineStream) {
    if (line.isEmpty) {
      final event = flush();
      if (event != null) yield event;
      continue;
    }
    if (line.startsWith(':')) {
      continue;
    }
    final colonIdx = line.indexOf(':');
    final String field;
    final String value;
    if (colonIdx == -1) {
      field = line;
      value = '';
    } else {
      field = line.substring(0, colonIdx);
      var rawVal = line.substring(colonIdx + 1);
      if (rawVal.startsWith(' ')) rawVal = rawVal.substring(1);
      value = rawVal;
    }
    switch (field) {
      case 'event':
        currentEvent = value;
      case 'data':
        dataLines.add(value);
      case 'id':
        currentId = value;
      default:
        break;
    }
  }

  final trailing = flush();
  if (trailing != null) yield trailing;
}

/// Dedicated SSE streaming client built on top of the authenticated [Dio] instance.
/// Uses ResponseType.stream with Accept: text/event-stream and supports cancellation.
class SseClient {
  SseClient(this._dio);

  final Dio _dio;

  Stream<SseEvent> postStream(
    String path, {
    required Map<String, dynamic> body,
    CancelToken? cancelToken,
  }) async* {
    try {
      final response = await _dio.post<ResponseBody>(
        path,
        data: body,
        cancelToken: cancelToken,
        options: Options(
          responseType: ResponseType.stream,
          receiveTimeout: Duration.zero,
          headers: const {
            'Accept': 'text/event-stream',
            'Cache-Control': 'no-cache',
          },
        ),
      );
      final stream = response.data?.stream;
      if (stream == null) return;
      yield* parseSseByteStream(stream.map((Uint8List chunk) => chunk));
    } on DioException catch (e) {
      if (e.type == DioExceptionType.cancel) return;
      throw ApiException.fromDioException(e);
    }
  }

  Stream<SseEvent> getStream(
    String path, {
    Map<String, dynamic>? queryParameters,
    CancelToken? cancelToken,
  }) async* {
    try {
      final response = await _dio.get<ResponseBody>(
        path,
        queryParameters: queryParameters,
        cancelToken: cancelToken,
        options: Options(
          responseType: ResponseType.stream,
          receiveTimeout: Duration.zero,
          headers: const {
            'Accept': 'text/event-stream',
            'Cache-Control': 'no-cache',
          },
        ),
      );
      final stream = response.data?.stream;
      if (stream == null) return;
      yield* parseSseByteStream(stream.map((Uint8List chunk) => chunk));
    } on DioException catch (e) {
      if (e.type == DioExceptionType.cancel) return;
      throw ApiException.fromDioException(e);
    }
  }
}
