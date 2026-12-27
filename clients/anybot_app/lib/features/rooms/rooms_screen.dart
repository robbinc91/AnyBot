import 'package:desktop_drop/desktop_drop.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/widgets/adaptive_shell.dart';
import '../../core/widgets/quick_switch_dialog.dart';
import '../chat/data/file_download_service.dart';
import '../chat/models/bot.dart';
import '../chat/widgets/message_bubble.dart';
import '../chat/widgets/reconnect_banner.dart';
import 'models/room_models.dart';
import 'state/rooms_controller.dart';
import 'utils/room_helpers.dart';
import 'widgets/room_composer.dart';
import 'widgets/room_form_dialog.dart';
import 'widgets/room_inspector_panel.dart';
import 'widgets/room_settings_sheet.dart';
import 'widgets/workflow_form_dialog.dart';

/// Multi-bot group rooms screen (/rooms and /rooms/:roomId).
/// Desktop (>=840dp): persistent DesktopNavRail + room list sidebar + chat pane + collapsible inspector.
/// Mobile (<840dp): room list at /rooms, full room chat at /rooms/:roomId with drawer nav.
class RoomsScreen extends ConsumerStatefulWidget {
  const RoomsScreen({super.key, this.initialRoomId});

  final String? initialRoomId;

  @override
  ConsumerState<RoomsScreen> createState() => _RoomsScreenState();
}

class _RoomsScreenState extends ConsumerState<RoomsScreen> {
  final _scrollCtrl = ScrollController();
  final _composerKey = GlobalKey<RoomComposerWidgetState>();
  bool _showInspector = true;
  bool _draggingOver = false;

  @override
  void initState() {
    super.initState();
    Future.microtask(() {
      ref
          .read(roomsControllerProvider.notifier)
          .loadRooms(selectRoomId: widget.initialRoomId);
    });
  }

  @override
  void didUpdateWidget(covariant RoomsScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.initialRoomId != oldWidget.initialRoomId &&
        widget.initialRoomId != null &&
        widget.initialRoomId!.isNotEmpty) {
      Future.microtask(() {
        ref
            .read(roomsControllerProvider.notifier)
            .selectRoom(widget.initialRoomId!);
      });
    }
  }

  @override
  void dispose() {
    _scrollCtrl.dispose();
    super.dispose();
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollCtrl.hasClients) {
        _scrollCtrl.animateTo(
          _scrollCtrl.position.maxScrollExtent,
          duration: const Duration(milliseconds: 180),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _downloadFile(String fileId, String? fileName) async {
    try {
      final out = await ref
          .read(fileDownloadServiceProvider)
          .downloadAndShare(fileId: fileId, fileName: fileName);
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Saved ${out.uri.pathSegments.last}')),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Download failed: $e')),
      );
    }
  }

  void _handleEscape() {
    final state = ref.read(roomsControllerProvider);
    if (state.isRunning) {
      ref.read(roomsControllerProvider.notifier).stopRun();
      return;
    }
    if (Navigator.of(context).canPop()) {
      Navigator.of(context).pop();
      return;
    }
    if (_showInspector && MediaQuery.sizeOf(context).width >= 840) {
      setState(() => _showInspector = false);
    }
  }

  Future<void> _openCreateRoomDialog(List<BotModel> bots) async {
    final created = await showDialog<RoomModel>(
      context: context,
      barrierDismissible: false,
      builder: (_) => RoomFormDialog(bots: bots),
    );
    if (created != null && mounted) {
      GoRouter.maybeOf(context)?.go('/rooms/${created.id}');
    }
  }

  Future<void> _openWorkflowDialog(
    RoomModel room,
    Map<String, BotModel> botMap, {
    WorkflowModel? existing,
  }) async {
    final resolved = room.participants
        .map((p) => resolveParticipant(p, botMap))
        .toList();
    await showDialog<WorkflowModel>(
      context: context,
      builder: (_) => WorkflowFormDialog(
        roomId: room.id,
        participants: resolved,
        existing: existing,
      ),
    );
  }

  Future<void> _confirmDeleteWorkflow(RoomModel room, WorkflowModel wf) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Delete workflow?'),
        content: Text('Delete workflow "${wf.name}"? This cannot be undone.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            key: const Key('confirm_delete_workflow_button'),
            style: FilledButton.styleFrom(
              backgroundColor: Theme.of(ctx).colorScheme.error,
              foregroundColor: Theme.of(ctx).colorScheme.onError,
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    try {
      await ref
          .read(roomsControllerProvider.notifier)
          .deleteWorkflow(room.id, wf.id);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to delete workflow: $e')),
        );
      }
    }
  }

  void _openSettingsSheet(RoomModel room, List<BotModel> bots) {
    showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      builder: (_) => RoomSettingsSheet(
        room: room,
        allBots: bots,
        onDeleted: () {
          if (mounted) {
            GoRouter.maybeOf(context)?.go('/rooms');
          }
        },
      ),
    );
  }

  Widget _buildRoomList(
    BuildContext context,
    RoomsState state, {
    required bool isWide,
  }) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final botMap = state.botMap;

    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 10, 8, 8),
          child: Row(
            children: [
              Icon(Icons.groups_outlined, size: 20, color: scheme.primary),
              const SizedBox(width: 8),
              Expanded(
                child: Text('Rooms', style: theme.textTheme.titleSmall),
              ),
              IconButton(
                key: const Key('create_room_button'),
                tooltip: 'New group room',
                icon: const Icon(Icons.add),
                onPressed: () => _openCreateRoomDialog(state.bots),
              ),
            ],
          ),
        ),
        const Divider(height: 1),
        Expanded(
          child: state.isLoadingRooms && state.rooms.isEmpty
              ? const Center(child: CircularProgressIndicator())
              : state.rooms.isEmpty
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(20),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.groups_outlined,
                              size: 40,
                              color: scheme.outline,
                            ),
                            const SizedBox(height: 8),
                            Text(
                              'No group rooms yet',
                              style: theme.textTheme.titleSmall,
                              textAlign: TextAlign.center,
                            ),
                            const SizedBox(height: 4),
                            Text(
                              'Combine 2+ bots in a shared thread.',
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: scheme.onSurfaceVariant,
                              ),
                              textAlign: TextAlign.center,
                            ),
                            const SizedBox(height: 12),
                            FilledButton.icon(
                              onPressed: () =>
                                  _openCreateRoomDialog(state.bots),
                              icon: const Icon(Icons.add, size: 16),
                              label: const Text('Create Room'),
                            ),
                          ],
                        ),
                      ),
                    )
                  : ListView.builder(
                      itemCount: state.rooms.length,
                      itemBuilder: (context, idx) {
                        final room = state.rooms[idx];
                        final selected = room.id == state.selectedRoomId;
                        final participantNames = room.participants
                            .map((p) => resolveParticipant(p, botMap).name)
                            .join(', ');
                        return ListTile(
                          key: Key('room_list_item_${room.id}'),
                          selected: selected,
                          selectedTileColor:
                              scheme.primaryContainer.withValues(alpha: 0.45),
                          leading: CircleAvatar(
                            backgroundColor: scheme.secondaryContainer,
                            child: Text(
                              '${room.participants.length}',
                              style: TextStyle(
                                color: scheme.onSecondaryContainer,
                                fontWeight: FontWeight.w700,
                                fontSize: 13,
                              ),
                            ),
                          ),
                          title: Text(
                            room.title,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                          subtitle: Text(
                            participantNames.isNotEmpty
                                ? participantNames
                                : 'Team Leader',
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                          onTap: () {
                            final router = GoRouter.maybeOf(context);
                            if (router != null) {
                              router.go('/rooms/${room.id}');
                            }
                            ref
                                .read(roomsControllerProvider.notifier)
                                .selectRoom(room.id);
                          },
                        );
                      },
                    ),
        ),
      ],
    );
  }

  Widget _buildRunStatusBanner(BuildContext context, RoomsState state) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final status = state.lastRunEndStatus;
    if (status == null || status == 'completed') return const SizedBox.shrink();

    final (Color bg, Color fg, IconData icon, String label) = switch (status) {
      'stopped' => (
          scheme.surfaceContainerHighest,
          scheme.onSurfaceVariant,
          Icons.stop_circle_outlined,
          'Room run stopped${state.lastRunTurnsExecuted != null ? ' after ${state.lastRunTurnsExecuted} turn(s)' : ''}.',
        ),
      'partial_error' => (
          scheme.tertiaryContainer,
          scheme.onTertiaryContainer,
          Icons.warning_amber_rounded,
          'Room run completed with partial errors.',
        ),
      'failed' => (
          scheme.errorContainer,
          scheme.onErrorContainer,
          Icons.error_outline,
          'Room run failed.',
        ),
      _ => (
          scheme.surfaceContainerHighest,
          scheme.onSurfaceVariant,
          Icons.info_outline,
          'Run ended: $status',
        ),
    };

    return Container(
      key: Key('room_run_end_banner_$status'),
      margin: const EdgeInsets.fromLTRB(12, 6, 12, 0),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: bg,
        borderRadius: BorderRadius.circular(10),
      ),
      child: Row(
        children: [
          Icon(icon, size: 16, color: fg),
          const SizedBox(width: 8),
          Expanded(
            child: Text(
              label,
              style: theme.textTheme.bodySmall?.copyWith(color: fg),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildRecoveryBanners(
    BuildContext context,
    RoomsState state,
    RoomModel room,
  ) {
    final scheme = Theme.of(context).colorScheme;
    final theme = Theme.of(context);
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (state.activeRunConflict)
          Container(
            key: const Key('room_409_banner'),
            margin: const EdgeInsets.fromLTRB(12, 6, 12, 0),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            decoration: BoxDecoration(
              color: scheme.tertiaryContainer,
              borderRadius: BorderRadius.circular(10),
            ),
            child: Row(
              children: [
                Icon(Icons.sync_problem,
                    size: 18, color: scheme.onTertiaryContainer),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'A room run is already active. Stop it to send a new message.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onTertiaryContainer,
                    ),
                  ),
                ),
                TextButton(
                  key: const Key('room_409_stop_button'),
                  onPressed: () =>
                      ref.read(roomsControllerProvider.notifier).stopRun(),
                  child: const Text('Stop run'),
                ),
              ],
            ),
          ),
        if (state.needsMoreParticipants || !room.hasEnoughParticipants)
          Container(
            key: const Key('room_400_banner'),
            margin: const EdgeInsets.fromLTRB(12, 6, 12, 0),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            decoration: BoxDecoration(
              color: scheme.errorContainer,
              borderRadius: BorderRadius.circular(10),
            ),
            child: Row(
              children: [
                Icon(Icons.group_off_outlined,
                    size: 18, color: scheme.onErrorContainer),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'This room needs at least 2 participants to send messages. History remains readable.',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onErrorContainer,
                    ),
                  ),
                ),
                TextButton(
                  key: const Key('room_400_add_bots_button'),
                  onPressed: () => _openSettingsSheet(room, state.bots),
                  child: const Text('Add bots'),
                ),
              ],
            ),
          ),
        if (state.error != null &&
            !state.activeRunConflict &&
            !state.needsMoreParticipants)
          Container(
            margin: const EdgeInsets.fromLTRB(12, 6, 12, 0),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            decoration: BoxDecoration(
              color: scheme.errorContainer,
              borderRadius: BorderRadius.circular(10),
            ),
            child: Row(
              children: [
                Icon(Icons.error_outline,
                    size: 18, color: scheme.onErrorContainer),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    state.error!,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: scheme.onErrorContainer,
                    ),
                  ),
                ),
                IconButton(
                  icon: Icon(Icons.close,
                      size: 16, color: scheme.onErrorContainer),
                  onPressed: () =>
                      ref.read(roomsControllerProvider.notifier).clearError(),
                ),
              ],
            ),
          ),
      ],
    );
  }

  Widget _buildWorkflowProgressBanner(
    BuildContext context,
    RoomsState state,
    RoomModel room,
  ) {
    final wf = state.activeWorkflow;
    if (wf == null) return const SizedBox.shrink();
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final botMap = state.botMap;
    final resolvedById = {
      for (final p in room.participants)
        p.botId: resolveParticipant(p, botMap).name,
    };

    return Container(
      key: const Key('workflow_progress_banner'),
      margin: const EdgeInsets.fromLTRB(12, 6, 12, 0),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: scheme.surfaceContainerLow,
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: scheme.outlineVariant),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              Icon(Icons.account_tree_outlined, size: 15, color: scheme.primary),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  wf.workflowName,
                  style: theme.textTheme.labelMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                  ),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                decoration: BoxDecoration(
                  color: (wf.finished ? Colors.green : scheme.primary)
                      .withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(999),
                ),
                child: Text(
                  '${wf.steps.length}/${wf.totalSteps} steps',
                  style: theme.textTheme.labelSmall?.copyWith(
                    color: wf.finished ? Colors.green.shade700 : scheme.primary,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              if (wf.finished) ...[
                const SizedBox(width: 4),
                IconButton(
                  key: const Key('dismiss_workflow_progress_button'),
                  tooltip: 'Dismiss workflow progress',
                  visualDensity: VisualDensity.compact,
                  padding: EdgeInsets.zero,
                  constraints: const BoxConstraints(),
                  icon: const Icon(Icons.close, size: 16),
                  onPressed: () => ref
                      .read(roomsControllerProvider.notifier)
                      .dismissWorkflowProgress(),
                ),
              ],
            ],
          ),
          if (wf.steps.isNotEmpty) ...[
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final step in wf.steps)
                  Builder(
                    builder: (context) {
                      final botNames = step.botIds
                          .map((id) => resolvedById[id] ?? botMap[id]?.name ?? 'Bot')
                          .join(', ');
                      final Color statusColor = switch (step.status) {
                        'completed' => Colors.green,
                        'failed' => scheme.error,
                        'skipped' || 'stopped' => scheme.tertiary,
                        _ => scheme.primary,
                      };
                      final Widget statusIcon = switch (step.status) {
                        'running' => SizedBox(
                            width: 11,
                            height: 11,
                            child: CircularProgressIndicator(
                              strokeWidth: 1.8,
                              color: statusColor,
                            ),
                          ),
                        'completed' => Icon(
                            Icons.check_circle_outline,
                            size: 13,
                            color: statusColor,
                          ),
                        'failed' => Icon(
                            Icons.error_outline,
                            size: 13,
                            color: statusColor,
                          ),
                        _ => Icon(
                            Icons.warning_amber_rounded,
                            size: 13,
                            color: statusColor,
                          ),
                      };
                      final label =
                          formatStepLabel(step.stepIndex, step.stepTitle) ??
                              'Step ${step.stepIndex + 1}';
                      return Container(
                        key: Key('workflow_progress_step_${step.stepIndex}'),
                        padding: const EdgeInsets.symmetric(
                          horizontal: 8,
                          vertical: 4,
                        ),
                        decoration: BoxDecoration(
                          color: scheme.surface,
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(
                            color: statusColor.withValues(alpha: 0.45),
                          ),
                        ),
                        child: Wrap(
                          spacing: 4,
                          runSpacing: 2,
                          crossAxisAlignment: WrapCrossAlignment.center,
                          children: [
                            statusIcon,
                            Text(
                              label,
                              style: theme.textTheme.labelSmall?.copyWith(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            if (step.mode == 'parallel')
                              Text(
                                'parallel',
                                style: theme.textTheme.labelSmall?.copyWith(
                                  color: scheme.primary,
                                  fontSize: 10,
                                ),
                              ),
                            if (botNames.isNotEmpty)
                              Text(
                                '· $botNames',
                                style: theme.textTheme.labelSmall?.copyWith(
                                  color: scheme.onSurfaceVariant,
                                ),
                              ),
                          ],
                        ),
                      );
                    },
                  ),
              ],
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildRoomNoticesBanner(BuildContext context, RoomsState state) {
    if (state.roomNotices.isEmpty) return const SizedBox.shrink();
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    return Container(
      key: const Key('room_notices_banner'),
      margin: const EdgeInsets.fromLTRB(12, 6, 12, 0),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          for (final notice in state.roomNotices)
            Container(
              margin: const EdgeInsets.only(bottom: 4),
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              decoration: BoxDecoration(
                color: scheme.tertiaryContainer,
                borderRadius: BorderRadius.circular(8),
              ),
              child: Row(
                children: [
                  Icon(
                    Icons.info_outline,
                    size: 15,
                    color: scheme.onTertiaryContainer,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      notice,
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: scheme.onTertiaryContainer,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: 'Dismiss notice',
                    visualDensity: VisualDensity.compact,
                    padding: EdgeInsets.zero,
                    constraints: const BoxConstraints(),
                    icon: Icon(
                      Icons.close,
                      size: 15,
                      color: scheme.onTertiaryContainer,
                    ),
                    onPressed: () => ref
                        .read(roomsControllerProvider.notifier)
                        .dismissRoomNotice(notice),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildRoomChatPane(
    BuildContext context,
    RoomsState state,
    RoomModel? room, {
    required bool isWide,
  }) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final botMap = state.botMap;

    if (room == null) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.groups_outlined, size: 52, color: scheme.primary),
              const SizedBox(height: 12),
              Text(
                'Multi-Bot Group Rooms',
                style: theme.textTheme.titleMedium,
              ),
              const SizedBox(height: 6),
              Text(
                'Select a room or create one with 2+ bots to collaborate with @mentions.',
                style: theme.textTheme.bodySmall?.copyWith(
                  color: scheme.onSurfaceVariant,
                ),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 14),
              FilledButton.icon(
                onPressed: () => _openCreateRoomDialog(state.bots),
                icon: const Icon(Icons.add),
                label: const Text('Create Group Room'),
              ),
            ],
          ),
        ),
      );
    }

    final participantIndex = <String, int>{
      for (var i = 0; i < room.participants.length; i++)
        room.participants[i].botId: i,
    };

    final rawPane = Column(
      children: [
        const ReconnectBanner(),
        _buildRecoveryBanners(context, state, room),
        _buildRunStatusBanner(context, state),
        if (state.activeTurnList.isNotEmpty)
          Builder(
            builder: (context) {
              final turns = state.activeTurnList;
              final primaryTurn = turns.last;
              final accent = getBotAccent(
                primaryTurn.botId,
                index: participantIndex[primaryTurn.botId],
              );
              final names = turns.map((t) => t.botName).join(', ');
              final verb = turns.length > 1
                  ? 'are responding in parallel'
                  : 'is responding';
              return Container(
                key: const Key('room_active_turn_banner'),
                margin: const EdgeInsets.fromLTRB(12, 6, 12, 0),
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                decoration: BoxDecoration(
                  color: accent.backgroundFor(theme.brightness),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Row(
                  children: [
                    SizedBox(
                      width: 14,
                      height: 14,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: accent.primary,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        '$names $verb • Turn ${primaryTurn.turnIndex}/${primaryTurn.maxTurns}',
                        style: theme.textTheme.labelSmall?.copyWith(
                          fontWeight: FontWeight.w600,
                          color: accent.primary,
                        ),
                      ),
                    ),
                  ],
                ),
              );
            },
          ),
        _buildWorkflowProgressBanner(context, state, room),
        _buildRoomNoticesBanner(context, state),
        Expanded(
          child: state.isLoadingMessages
              ? const Center(child: CircularProgressIndicator())
              : state.messages.isEmpty
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(24),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(Icons.forum_outlined,
                                size: 42, color: scheme.primary),
                            const SizedBox(height: 10),
                            Text(
                              room.title,
                              style: theme.textTheme.titleMedium,
                            ),
                            const SizedBox(height: 6),
                            Text(
                              (() {
                                final lid = getRoomLeaderBotId(room);
                                final lname = room.participants
                                    .where((p) => p.botId == lid)
                                    .map((p) => resolveParticipant(p, botMap).name)
                                    .firstOrNull;
                                return 'Send a message to ${lname != null ? '$lname (team leader)' : 'the team leader'}, or type @ to involve specific members.';
                              })(),
                              style: theme.textTheme.bodySmall?.copyWith(
                                color: scheme.onSurfaceVariant,
                              ),
                              textAlign: TextAlign.center,
                            ),
                          ],
                        ),
                      ),
                    )
                  : ListView.builder(
                      controller: _scrollCtrl,
                      padding: const EdgeInsets.symmetric(vertical: 8),
                      itemCount: state.messages.length,
                      itemBuilder: (context, idx) {
                        final msg = state.messages[idx];
                        final speakerId = msg.senderBotId;
                        final speakerIdx = speakerId != null
                            ? participantIndex[speakerId]
                            : null;
                        final resolvedSpeaker = speakerId != null
                            ? room.participants
                                .where((p) => p.botId == speakerId)
                                .map((p) => resolveParticipant(p, botMap))
                                .firstOrNull
                            : null;
                        final accent = msg.isAssistant
                            ? getBotAccent(
                                speakerId ?? msg.senderBotName,
                                index: speakerIdx,
                              )
                            : null;
                        final leaderBotId = getRoomLeaderBotId(room);
                        return MessageBubble(
                          message: msg,
                          showSpeakerHeader: msg.isAssistant,
                          isLeader: msg.isAssistant &&
                              speakerId != null &&
                              speakerId == leaderBotId,
                          speakerName:
                              msg.senderBotName ?? resolvedSpeaker?.name,
                          speakerAvatarIcon: resolvedSpeaker?.avatarIcon,
                          speakerAccent: accent,
                          delegationsById: state.delegationsById,
                          botMap: botMap,
                          resolvingApprovalIds: state.resolvingApprovalIds,
                          onApproveTool: (id) => ref
                              .read(roomsControllerProvider.notifier)
                              .resolveApproval(approvalId: id, approve: true),
                          onDenyTool: (id) => ref
                              .read(roomsControllerProvider.notifier)
                              .resolveApproval(approvalId: id, approve: false),
                          onDownloadFile: _downloadFile,
                          onOpenConversation: (convId) =>
                              GoRouter.maybeOf(context)
                                  ?.go('/chat?conversationId=$convId'),
                        );
                      },
                    ),
        ),
        RoomComposerWidget(
          key: _composerKey,
          roomId: room.id,
          participants: room.participants,
          botMap: botMap,
          isRunning: state.isRunning,
          disabled: !room.hasEnoughParticipants,
          onSend: (text, attachments) => ref
              .read(roomsControllerProvider.notifier)
              .sendMessage(content: text, attachments: attachments),
          onStop: () => ref.read(roomsControllerProvider.notifier).stopRun(),
        ),
      ],
    );

    return DropTarget(
      onDragEntered: (_) {
        if (mounted) setState(() => _draggingOver = true);
      },
      onDragExited: (_) {
        if (mounted) setState(() => _draggingOver = false);
      },
      onDragDone: (details) {
        if (mounted) setState(() => _draggingOver = false);
        _composerKey.currentState?.uploadDroppedFiles(details.files);
      },
      child: Stack(
        children: [
          rawPane,
          if (_draggingOver)
            Positioned.fill(
              child: IgnorePointer(
                child: Container(
                  color: scheme.primary.withValues(alpha: 0.12),
                  alignment: Alignment.center,
                  child: Card(
                    elevation: 4,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 24,
                        vertical: 16,
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.upload_file, color: scheme.primary),
                          const SizedBox(width: 10),
                          const Text('Drop files to attach to room message'),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<RoomsState>(roomsControllerProvider, (prev, next) {
      if (next.notice != null && next.noticeSeq != (prev?.noticeSeq ?? 0)) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(next.notice!)),
        );
      }
      if (next.messages.length != (prev?.messages.length ?? 0) ||
          (next.isRunning &&
              next.messages.isNotEmpty &&
              next.messages.last.content !=
                  (prev?.messages.lastOrNull?.content ?? ''))) {
        _scrollToBottom();
      }
    });

    final state = ref.watch(roomsControllerProvider);
    final room = state.selectedRoom;
    final isWide = MediaQuery.sizeOf(context).width >= 840;
    final showMobileChat = !isWide && widget.initialRoomId != null && room != null;
    final scheme = Theme.of(context).colorScheme;

    if (!isWide && !showMobileChat) {
      return ManagementScaffold(
        currentRoute: '/rooms',
        title: 'Group Rooms',
        body: _buildRoomList(context, state, isWide: false),
        floatingActionButton: FloatingActionButton(
          onPressed: () => _openCreateRoomDialog(state.bots),
          tooltip: 'Create group room',
          child: const Icon(Icons.add),
        ),
      );
    }

    final scaffold = Scaffold(
      appBar: AppBar(
        leading: showMobileChat
            ? IconButton(
                tooltip: 'Back to rooms',
                icon: const Icon(Icons.arrow_back),
                onPressed: () => GoRouter.maybeOf(context)?.go('/rooms'),
              )
            : null,
        title: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              room?.title ?? 'Group Rooms',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
            if (room != null)
              Builder(
                builder: (context) {
                  final lid = getRoomLeaderBotId(room);
                  final lname = room.participants
                      .where((p) => p.botId == lid)
                      .map((p) => resolveParticipant(p, state.botMap).name)
                      .firstOrNull;
                  return Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.workspace_premium,
                        size: 13,
                        color: Colors.amber.shade700,
                      ),
                      const SizedBox(width: 4),
                      Flexible(
                        child: Text(
                          '${lname != null ? 'Leader: $lname' : 'Leader'} • ${room.participants.length} bots • Budget ${room.workflowMaxTurns} turns',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style:
                              Theme.of(context).textTheme.labelSmall?.copyWith(
                                    color: scheme.onSurfaceVariant,
                                  ),
                        ),
                      ),
                    ],
                  );
                },
              ),
          ],
        ),
        actions: [
          if (isWide)
            IconButton(
              tooltip: 'Quick switch (Ctrl+K)',
              onPressed: () => showQuickSwitchDialog(context),
              icon: const Icon(Icons.search),
            ),
          if (room != null)
            IconButton(
              key: const Key('room_settings_button'),
              tooltip: 'Room settings & participants',
              onPressed: () => _openSettingsSheet(room, state.bots),
              icon: const Icon(Icons.tune),
            ),
          if (isWide && room != null)
            IconButton(
              key: const Key('toggle_room_inspector_button'),
              tooltip: _showInspector ? 'Hide details' : 'Show details',
              onPressed: () => setState(() => _showInspector = !_showInspector),
              icon: Icon(
                _showInspector
                    ? Icons.view_sidebar
                    : Icons.view_sidebar_outlined,
              ),
            ),
        ],
      ),
      body: isWide
          ? Row(
              children: [
                const DesktopNavRail(currentRoute: '/rooms'),
                Container(
                  key: const Key('rooms_list_sidebar'),
                  width: 260,
                  decoration: BoxDecoration(
                    border: Border(
                      right: BorderSide(color: scheme.outlineVariant),
                    ),
                  ),
                  child: _buildRoomList(context, state, isWide: true),
                ),
                Expanded(
                  child: _buildRoomChatPane(context, state, room, isWide: true),
                ),
                if (_showInspector && room != null)
                  RoomInspectorPanel(
                    room: room,
                    botMap: state.botMap,
                    messages: state.messages,
                    workflows: state.workflows,
                    pendingApprovals: state.roomPendingApprovals,
                    resolvingApprovalIds: state.resolvingApprovalIds,
                    onClose: () => setState(() => _showInspector = false),
                    onEditSettings: () => _openSettingsSheet(room, state.bots),
                    onCreateWorkflow: () =>
                        _openWorkflowDialog(room, state.botMap),
                    onEditWorkflow: (wf) => _openWorkflowDialog(
                      room,
                      state.botMap,
                      existing: wf,
                    ),
                    onDeleteWorkflow: (wf) => _confirmDeleteWorkflow(room, wf),
                    onApproveTool: (id) => ref
                        .read(roomsControllerProvider.notifier)
                        .resolveApproval(approvalId: id, approve: true),
                    onDenyTool: (id) => ref
                        .read(roomsControllerProvider.notifier)
                        .resolveApproval(approvalId: id, approve: false),
                    onDownloadFile: _downloadFile,
                  ),
              ],
            )
          : _buildRoomChatPane(context, state, room, isWide: false),
    );

    return AppShortcutsScope(
      onEscape: _handleEscape,
      child: scaffold,
    );
  }
}
