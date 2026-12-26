import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:highlight/highlight.dart' show Node, highlight;
import 'package:markdown/markdown.dart' as md;
import 'package:url_launcher/url_launcher.dart';

/// Renders assistant Markdown with syntax-highlighted fenced code blocks
/// and a one-tap Copy button (AC-12.5).
class MarkdownMessage extends StatelessWidget {
  const MarkdownMessage({
    super.key,
    required this.data,
    this.selectable = true,
  });

  final String data;
  final bool selectable;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final scheme = theme.colorScheme;
    final isDark = theme.brightness == Brightness.dark;

    final baseStyle = MarkdownStyleSheet(
      p: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurface, height: 1.45),
      h1: theme.textTheme.headlineSmall?.copyWith(color: scheme.onSurface, fontWeight: FontWeight.w700),
      h2: theme.textTheme.titleLarge?.copyWith(color: scheme.onSurface, fontWeight: FontWeight.w700),
      h3: theme.textTheme.titleMedium?.copyWith(color: scheme.onSurface, fontWeight: FontWeight.w600),
      h4: theme.textTheme.titleSmall?.copyWith(color: scheme.onSurface, fontWeight: FontWeight.w600),
      listBullet: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurface),
      strong: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurface, fontWeight: FontWeight.w700),
      em: theme.textTheme.bodyMedium?.copyWith(color: scheme.onSurface, fontStyle: FontStyle.italic),
      a: theme.textTheme.bodyMedium?.copyWith(color: scheme.primary, decoration: TextDecoration.underline),
      code: theme.textTheme.bodySmall?.copyWith(
        fontFamily: 'monospace',
        backgroundColor: scheme.surfaceContainerHighest,
        color: scheme.onSurface,
      ),
      codeblockDecoration: BoxDecoration(
        color: isDark ? const Color(0xFF0F172A) : const Color(0xFF1E293B),
        borderRadius: BorderRadius.circular(10),
      ),
      blockquoteDecoration: BoxDecoration(
        border: Border(left: BorderSide(color: scheme.primary, width: 3)),
        color: scheme.surfaceContainerHighest.withValues(alpha: 0.4),
      ),
      blockquotePadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
      tableBorder: TableBorder.all(color: scheme.outlineVariant),
      tableHead: theme.textTheme.labelLarge?.copyWith(color: scheme.onSurface, fontWeight: FontWeight.w700),
      tableBody: theme.textTheme.bodySmall?.copyWith(color: scheme.onSurface),
      tableCellsPadding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
      horizontalRuleDecoration: BoxDecoration(
        border: Border(top: BorderSide(color: scheme.outlineVariant)),
      ),
    );

    return MarkdownBody(
      data: data,
      selectable: selectable,
      extensionSet: md.ExtensionSet.gitHubFlavored,
      styleSheet: baseStyle,
      builders: {
        'pre': _CodeBlockBuilder(isDark: isDark),
      },
      onTapLink: (text, href, title) async {
        if (href == null) return;
        final uri = Uri.tryParse(href);
        if (uri != null && (uri.scheme == 'http' || uri.scheme == 'https')) {
          try {
            await launchUrl(uri, mode: LaunchMode.externalApplication);
          } catch (_) {
            // Ignore when no browser handler exists.
          }
        }
      },
    );
  }
}

class _CodeBlockBuilder extends MarkdownElementBuilder {
  _CodeBlockBuilder({required this.isDark});

  final bool isDark;

  @override
  Widget? visitElementAfter(md.Element element, TextStyle? preferredStyle) {
    String language = '';
    String code = element.textContent;
    if (element.children != null && element.children!.isNotEmpty) {
      final first = element.children!.first;
      if (first is md.Element && first.tag == 'code') {
        final cls = first.attributes['class'] ?? '';
        if (cls.startsWith('language-')) {
          language = cls.substring('language-'.length).trim();
        }
        code = first.textContent;
      }
    }
    if (code.endsWith('\n')) {
      code = code.substring(0, code.length - 1);
    }
    return CodeBlockWidget(
      code: code,
      language: language,
      isDark: isDark,
    );
  }
}

class CodeBlockWidget extends StatefulWidget {
  const CodeBlockWidget({
    super.key,
    required this.code,
    this.language = '',
    this.isDark = true,
  });

  final String code;
  final String language;
  final bool isDark;

  @override
  State<CodeBlockWidget> createState() => _CodeBlockWidgetState();
}

class _CodeBlockWidgetState extends State<CodeBlockWidget> {
  bool _copied = false;

  Future<void> _copy() async {
    await Clipboard.setData(ClipboardData(text: widget.code));
    if (!mounted) return;
    setState(() => _copied = true);
    Future.delayed(const Duration(seconds: 2), () {
      if (mounted) setState(() => _copied = false);
    });
  }

  TextSpan _buildHighlightedSpan() {
    const baseColor = Color(0xFFE2E8F0);
    if (widget.language.isEmpty) {
      return TextSpan(
        text: widget.code,
        style: const TextStyle(color: baseColor),
      );
    }
    try {
      final result = highlight.parse(
        widget.code,
        language: widget.language,
      );
      return TextSpan(
        style: const TextStyle(color: baseColor),
        children: _nodesToSpans(result.nodes ?? const []),
      );
    } catch (_) {
      return TextSpan(
        text: widget.code,
        style: const TextStyle(color: baseColor),
      );
    }
  }

  List<TextSpan> _nodesToSpans(List<Node> nodes) {
    final spans = <TextSpan>[];
    for (final node in nodes) {
      if (node.value != null) {
        spans.add(TextSpan(
          text: node.value,
          style: TextStyle(color: _colorForToken(node.className)),
        ));
      } else if (node.children != null) {
        spans.add(TextSpan(
          style: TextStyle(color: _colorForToken(node.className)),
          children: _nodesToSpans(node.children!),
        ));
      }
    }
    return spans;
  }

  Color? _colorForToken(String? className) {
    if (className == null) return null;
    if (className.contains('keyword') || className.contains('built_in')) {
      return const Color(0xFF93C5FD);
    }
    if (className.contains('string') || className.contains('attr')) {
      return const Color(0xFF86EFAC);
    }
    if (className.contains('comment')) {
      return const Color(0xFF94A3B8);
    }
    if (className.contains('number') || className.contains('literal')) {
      return const Color(0xFFFCD34D);
    }
    if (className.contains('title') || className.contains('function')) {
      return const Color(0xFFC4B5FD);
    }
    if (className.contains('type') || className.contains('class')) {
      return const Color(0xFFFDBA74);
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final label = widget.language.isEmpty ? 'code' : widget.language;
    return Container(
      margin: const EdgeInsets.symmetric(vertical: 6),
      decoration: BoxDecoration(
        color: const Color(0xFF0F172A),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: const Color(0xFF334155)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
            decoration: const BoxDecoration(
              color: Color(0xFF1E293B),
              borderRadius: BorderRadius.vertical(top: Radius.circular(9)),
            ),
            child: Row(
              children: [
                Text(
                  label,
                  style: const TextStyle(
                    color: Color(0xFF94A3B8),
                    fontSize: 11,
                    fontFamily: 'monospace',
                  ),
                ),
                const Spacer(),
                TextButton.icon(
                  key: const Key('copy_code_button'),
                  onPressed: _copy,
                  style: TextButton.styleFrom(
                    foregroundColor: _copied
                        ? const Color(0xFF86EFAC)
                        : const Color(0xFFE2E8F0),
                    padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                    minimumSize: const Size(0, 28),
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                  icon: Icon(_copied ? Icons.check : Icons.copy, size: 14),
                  label: Text(
                    _copied ? 'Copied' : 'Copy',
                    style: const TextStyle(fontSize: 12),
                  ),
                ),
              ],
            ),
          ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.all(12),
            child: SelectableText.rich(
              _buildHighlightedSpan(),
              style: const TextStyle(
                fontFamily: 'monospace',
                fontSize: 13,
                height: 1.4,
              ),
            ),
          ),
        ],
      ),
    );
  }
}
