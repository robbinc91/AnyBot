import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/connectivity/connectivity_provider.dart';

class ReconnectBanner extends ConsumerWidget {
  const ReconnectBanner({super.key, this.onRetry});

  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(connectivityStateProvider);
    if (state == ConnectionBannerState.online) {
      return const SizedBox.shrink();
    }

    final scheme = Theme.of(context).colorScheme;
    final (bg, fg, icon, text) = switch (state) {
      ConnectionBannerState.offline => (
          scheme.errorContainer,
          scheme.onErrorContainer,
          Icons.cloud_off_outlined,
          'Offline — unable to reach server',
        ),
      ConnectionBannerState.reconnecting => (
          scheme.tertiaryContainer,
          scheme.onTertiaryContainer,
          Icons.sync,
          'Reconnecting to active stream...',
        ),
      ConnectionBannerState.recovered => (
          scheme.primaryContainer,
          scheme.onPrimaryContainer,
          Icons.cloud_done_outlined,
          'Back online',
        ),
      ConnectionBannerState.online => (
          scheme.surface,
          scheme.onSurface,
          Icons.check,
          '',
        ),
    };

    return Material(
      color: bg,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
        child: Row(
          children: [
            Icon(icon, size: 16, color: fg),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                text,
                style: Theme.of(context)
                    .textTheme
                    .labelMedium
                    ?.copyWith(color: fg),
              ),
            ),
            if (state == ConnectionBannerState.offline && onRetry != null)
              TextButton(
                onPressed: onRetry,
                style: TextButton.styleFrom(
                  foregroundColor: fg,
                  padding: const EdgeInsets.symmetric(horizontal: 8),
                  minimumSize: const Size(0, 28),
                ),
                child: const Text('Retry'),
              ),
          ],
        ),
      ),
    );
  }
}
