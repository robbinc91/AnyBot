import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'core/router/app_router.dart';
import 'core/share/share_intent_service.dart';
import 'core/theme/app_theme.dart';
import 'core/theme/theme_provider.dart';

class AnyBotApp extends ConsumerStatefulWidget {
  const AnyBotApp({super.key});

  @override
  ConsumerState<AnyBotApp> createState() => _AnyBotAppState();
}

class _AnyBotAppState extends ConsumerState<AnyBotApp> {
  @override
  void initState() {
    super.initState();
    Future.microtask(() {
      ref.read(shareIntentServiceProvider).init();
    });
  }

  @override
  Widget build(BuildContext context) {
    final router = ref.watch(appRouterProvider);
    final themeMode = ref.watch(themeModeProvider);

    return MaterialApp.router(
      title: 'AnyBot',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: themeMode,
      routerConfig: router,
    );
  }
}
