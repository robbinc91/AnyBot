import 'package:flutter_riverpod/flutter_riverpod.dart';

/// A file received via an OS share intent (Android ACTION_SEND / ACTION_SEND_MULTIPLE).
class PendingShareFile {
  const PendingShareFile({
    required this.path,
    required this.name,
    required this.mimeType,
  });

  final String path;
  final String name;
  final String mimeType;

  factory PendingShareFile.fromMap(Map<Object?, Object?> map) {
    return PendingShareFile(
      path: map['path']?.toString() ?? '',
      name: map['name']?.toString() ?? 'shared_file',
      mimeType: map['mimeType']?.toString() ?? 'application/octet-stream',
    );
  }
}

/// Shared text and/or files held in memory across login and forced password change
/// (§15.4 #13), then consumed by the chat composer once authenticated.
/// Cleared on Logout and Switch Server.
class PendingSharePayload {
  const PendingSharePayload({
    this.text,
    this.files = const [],
  });

  final String? text;
  final List<PendingShareFile> files;

  bool get isEmpty =>
      (text == null || text!.trim().isEmpty) && files.isEmpty;

  factory PendingSharePayload.fromMap(Map<Object?, Object?> map) {
    final rawText = map['text']?.toString();
    final rawFiles = map['files'];
    final parsedFiles = <PendingShareFile>[];
    if (rawFiles is List) {
      for (final item in rawFiles) {
        if (item is Map) {
          final file = PendingShareFile.fromMap(item);
          if (file.path.isNotEmpty) {
            parsedFiles.add(file);
          }
        }
      }
    }
    return PendingSharePayload(
      text: rawText != null && rawText.trim().isNotEmpty ? rawText : null,
      files: parsedFiles,
    );
  }
}

class PendingShareController extends Notifier<PendingSharePayload?> {
  @override
  PendingSharePayload? build() => null;

  void setPending(PendingSharePayload? payload) {
    if (payload == null || payload.isEmpty) {
      state = null;
    } else {
      state = payload;
    }
  }

  /// Returns and clears the current pending payload.
  PendingSharePayload? consume() {
    final current = state;
    state = null;
    return current;
  }

  void clear() {
    state = null;
  }
}

final pendingShareProvider =
    NotifierProvider<PendingShareController, PendingSharePayload?>(
  PendingShareController.new,
);
