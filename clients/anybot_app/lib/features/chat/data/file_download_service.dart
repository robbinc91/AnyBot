import 'dart:io';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import 'chat_repository.dart';

/// Downloads files via authenticated Bearer HTTP calling
/// GET /api/v1/files/{id}/content?download=true (§15.4 #19),
/// saves locally, and shares/opens via the platform sheet.
class FileDownloadService {
  FileDownloadService(this._repo);

  final ChatRepository _repo;

  Future<File> downloadAndShare({
    required String fileId,
    String? fileName,
  }) async {
    var resolvedName = fileName;
    if (resolvedName == null || resolvedName.trim().isEmpty) {
      try {
        final meta = await _repo.getFileMetadata(fileId);
        resolvedName = meta.displayName;
      } catch (_) {
        resolvedName = 'anybot_file_$fileId.txt';
      }
    }
    final safeName = resolvedName.replaceAll(RegExp(r'[^A-Za-z0-9._\- ]'), '_');
    final bytes = await _repo.fetchFileBytes(fileId, download: true);
    final dir = await getTemporaryDirectory();
    final downloadsDir = Directory(p.join(dir.path, 'anybot_downloads'));
    if (!await downloadsDir.exists()) {
      await downloadsDir.create(recursive: true);
    }
    final outFile = File(p.join(downloadsDir.path, safeName));
    await outFile.writeAsBytes(bytes, flush: true);

    try {
      await SharePlus.instance.share(
        ShareParams(
          files: [XFile(outFile.path, name: safeName)],
          text: safeName,
        ),
      );
    } catch (_) {
      // Share sheet may be unavailable in headless tests/environments; file is still saved.
    }
    return outFile;
  }
}

final fileDownloadServiceProvider = Provider<FileDownloadService>((ref) {
  return FileDownloadService(ref.watch(chatRepositoryProvider));
});
