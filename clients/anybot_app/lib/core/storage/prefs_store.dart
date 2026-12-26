import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Non-secret local preferences (server URL, theme mode). Never stores tokens.
class PrefsStore {
  PrefsStore(this._prefs);

  static const _serverUrlKey = 'anybot_server_url';
  static const _themeModeKey = 'anybot_theme_mode';

  final SharedPreferences _prefs;

  String? getServerUrl() {
    final val = _prefs.getString(_serverUrlKey);
    if (val == null || val.trim().isEmpty) return null;
    return val;
  }

  Future<void> setServerUrl(String url) => _prefs.setString(_serverUrlKey, url);

  Future<void> clearServerUrl() => _prefs.remove(_serverUrlKey);

  ThemeMode getThemeMode() {
    switch (_prefs.getString(_themeModeKey)) {
      case 'light':
        return ThemeMode.light;
      case 'dark':
        return ThemeMode.dark;
      default:
        return ThemeMode.system;
    }
  }

  Future<void> setThemeMode(ThemeMode mode) {
    final value = switch (mode) {
      ThemeMode.light => 'light',
      ThemeMode.dark => 'dark',
      ThemeMode.system => 'system',
    };
    return _prefs.setString(_themeModeKey, value);
  }
}

/// Overridden in main() with a loaded [SharedPreferences] instance.
final prefsStoreProvider = Provider<PrefsStore>(
  (ref) => throw UnimplementedError('prefsStoreProvider must be overridden'),
);
