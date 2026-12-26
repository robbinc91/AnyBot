/// Result of validating and normalizing a user-entered AnyBot server URL.
class UrlValidationResult {
  const UrlValidationResult.ok(this.normalizedUrl) : error = null;
  const UrlValidationResult.error(this.error) : normalizedUrl = null;

  final String? normalizedUrl;
  final String? error;

  bool get isValid => normalizedUrl != null;
}

/// Normalizes and validates an AnyBot server URL per §15.4 #2 and #3:
/// - Trims whitespace
/// - Requires explicit http:// or https:// scheme
/// - Lowercases scheme and host
/// - Rejects query strings (?) and fragments (#)
/// - Preserves non-default ports and non-API sub-paths
/// - Strips trailing slashes and any pasted trailing /api/v1 or /api
UrlValidationResult validateAndNormalizeServerUrl(String raw) {
  final trimmed = raw.trim();
  if (trimmed.isEmpty) {
    return const UrlValidationResult.error(
      'Enter your server URL (e.g. https://anybot.example.com or http://192.168.1.10:8080).',
    );
  }

  if (trimmed.contains('?') || trimmed.contains('#')) {
    return const UrlValidationResult.error(
      'Server URL cannot contain query parameters (?) or fragments (#).',
    );
  }

  final schemeMatch =
      RegExp(r'^([a-zA-Z][a-zA-Z0-9+\-.]*)://').firstMatch(trimmed);
  if (schemeMatch == null) {
    return const UrlValidationResult.error(
      'Include http:// or https:// (e.g. https://anybot.example.com or http://192.168.1.10:8080).',
    );
  }

  final scheme = schemeMatch.group(1)!.toLowerCase();
  if (scheme != 'http' && scheme != 'https') {
    return const UrlValidationResult.error(
      'Only http:// and https:// URLs are supported.',
    );
  }

  final Uri parsed;
  try {
    parsed = Uri.parse(trimmed);
  } catch (_) {
    return const UrlValidationResult.error('Enter a valid server URL.');
  }

  if (parsed.host.isEmpty) {
    return const UrlValidationResult.error(
      'Server URL is missing a hostname or IP address.',
    );
  }

  if (parsed.hasQuery || parsed.hasFragment) {
    return const UrlValidationResult.error(
      'Server URL cannot contain query parameters (?) or fragments (#).',
    );
  }

  if (parsed.userInfo.isNotEmpty) {
    return const UrlValidationResult.error(
      'Server URL must not include embedded credentials.',
    );
  }

  if (parsed.hasPort && (parsed.port <= 0 || parsed.port > 65535)) {
    return const UrlValidationResult.error(
      'Server port must be between 1 and 65535.',
    );
  }

  // Normalize host (lowercase; keep IPv6 brackets intact).
  final hostLower = parsed.host.toLowerCase();
  final formattedHost = hostLower.contains(':') && !hostLower.startsWith('[')
      ? '[$hostLower]'
      : hostLower;

  // Omit default ports (80 for http, 443 for https); preserve non-default ports.
  final defaultPort = scheme == 'http' ? 80 : 443;
  final portSegment =
      parsed.hasPort && parsed.port != defaultPort ? ':${parsed.port}' : '';

  // Clean trailing slashes and any pasted trailing /api/v1 or /api segment.
  var path = parsed.path;
  while (path.endsWith('/')) {
    path = path.substring(0, path.length - 1);
  }
  final lowerPath = path.toLowerCase();
  if (lowerPath.endsWith('/api/v1')) {
    path = path.substring(0, path.length - '/api/v1'.length);
  } else if (lowerPath.endsWith('/api')) {
    path = path.substring(0, path.length - '/api'.length);
  }
  while (path.endsWith('/')) {
    path = path.substring(0, path.length - 1);
  }

  return UrlValidationResult.ok('$scheme://$formattedHost$portSegment$path');
}

/// Checks whether a request path matches any auth path excluded from 401 refresh.
bool isRefreshExcludedPath(String path, Set<String> excludedPaths) {
  final normalized = path.split('?').first.replaceAll(RegExp(r'/+$'), '');
  for (final excluded in excludedPaths) {
    if (normalized == excluded || normalized.endsWith(excluded)) {
      return true;
    }
  }
  return false;
}
