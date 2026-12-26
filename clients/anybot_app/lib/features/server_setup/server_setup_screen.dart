import 'package:material_ui/material_ui.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/auth/auth_state.dart';
import 'server_probe_service.dart';

class ServerSetupScreen extends ConsumerStatefulWidget {
  const ServerSetupScreen({super.key});

  @override
  ConsumerState<ServerSetupScreen> createState() => _ServerSetupScreenState();
}

class _ServerSetupScreenState extends ConsumerState<ServerSetupScreen> {
  final _controller = TextEditingController();
  bool _probing = false;
  ServerProbeResult? _probeResult;

  @override
  void initState() {
    super.initState();
    final previous = ref.read(authControllerProvider).previousServerUrl;
    if (previous != null && previous.isNotEmpty) {
      _controller.text = previous;
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _connect() async {
    FocusScope.of(context).unfocus();
    setState(() {
      _probing = true;
      _probeResult = null;
    });

    final result =
        await ref.read(serverProbeServiceProvider).probe(_controller.text);
    if (!mounted) return;

    setState(() {
      _probing = false;
      _probeResult = result;
    });

    if (result.canProceed) {
      await ref.read(authControllerProvider.notifier).setConfiguredServer(
            serverUrl: result.normalizedUrl!,
            setupStatus: result.setupStatus!,
          );
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final bootError = ref.watch(authControllerProvider.select((s) => s.bootError));
    final result = _probeResult;

    return Scaffold(
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Icon(Icons.smart_toy_outlined, size: 52, color: scheme.primary),
                  const SizedBox(height: 12),
                  Text(
                    'Connect to AnyBot',
                    style: theme.textTheme.headlineMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                    textAlign: TextAlign.center,
                  ),
                  const SizedBox(height: 6),
                  Text(
                    'Enter your self-hosted AnyBot server URL (HTTPS or local LAN/Tailscale HTTP).',
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: scheme.onSurfaceVariant,
                    ),
                    textAlign: TextAlign.center,
                  ),
                  const SizedBox(height: 28),
                  if (bootError != null && result == null) ...[
                    _StatusBanner(
                      color: scheme.errorContainer,
                      onColor: scheme.onErrorContainer,
                      icon: Icons.cloud_off_outlined,
                      message: bootError,
                    ),
                    const SizedBox(height: 16),
                  ],
                  TextField(
                    key: const Key('server_url_field'),
                    controller: _controller,
                    keyboardType: TextInputType.url,
                    autocorrect: false,
                    enableSuggestions: false,
                    textInputAction: TextInputAction.go,
                    onSubmitted: (_) => _probing ? null : _connect(),
                    decoration: const InputDecoration(
                      labelText: 'Server URL',
                      hintText: 'https://anybot.example.com',
                      prefixIcon: Icon(Icons.dns_outlined),
                      helperText:
                          'Examples: https://anybot.example.com or http://192.168.1.10:8080',
                      helperMaxLines: 2,
                    ),
                  ),
                  const SizedBox(height: 16),
                  if (result != null && result.message != null) ...[
                    _StatusBanner(
                      color: result.status == ServerProbeStatus.healthy
                          ? scheme.primaryContainer
                          : result.status == ServerProbeStatus.degraded
                              ? scheme.tertiaryContainer
                              : scheme.errorContainer,
                      onColor: result.status == ServerProbeStatus.healthy
                          ? scheme.onPrimaryContainer
                          : result.status == ServerProbeStatus.degraded
                              ? scheme.onTertiaryContainer
                              : scheme.onErrorContainer,
                      icon: result.status == ServerProbeStatus.healthy
                          ? Icons.check_circle_outline
                          : result.status == ServerProbeStatus.degraded
                              ? Icons.warning_amber_rounded
                              : Icons.error_outline,
                      message: result.message!,
                    ),
                    const SizedBox(height: 16),
                  ],
                  FilledButton.icon(
                    key: const Key('connect_server_button'),
                    onPressed: _probing ? null : _connect,
                    icon: _probing
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Icon(Icons.arrow_forward),
                    label: Text(_probing ? 'Checking server...' : 'Connect'),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _StatusBanner extends StatelessWidget {
  const _StatusBanner({
    required this.color,
    required this.onColor,
    required this.icon,
    required this.message,
  });

  final Color color;
  final Color onColor;
  final IconData icon;
  final String message;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: color,
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: onColor, size: 20),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              message,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                    color: onColor,
                  ),
            ),
          ),
        ],
      ),
    );
  }
}
