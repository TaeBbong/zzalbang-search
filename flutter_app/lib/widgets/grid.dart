import 'package:flutter/material.dart';
import 'package:flutter_staggered_grid_view/flutter_staggered_grid_view.dart';

import '../api.dart';
import '../theme.dart';
import 'jjal_card.dart';

/// 메이슨리 그리드(sliver). [skeletons]개만큼 뒤에 스켈레톤을 붙인다.
class JjalGridSliver extends StatelessWidget {
  const JjalGridSliver({
    super.key,
    required this.items,
    required this.columns,
    required this.onOpen,
    this.skeletons = 0,
  });

  final List<Jjal> items;
  final int columns;
  final int skeletons;
  final void Function(Jjal) onOpen;

  @override
  Widget build(BuildContext context) {
    return SliverMasonryGrid.count(
      crossAxisCount: columns,
      mainAxisSpacing: gridGap,
      crossAxisSpacing: gridGap,
      childCount: items.length + skeletons,
      itemBuilder: (context, i) {
        if (i >= items.length) {
          return SkeletonCard(
            aspectRatio: skeletonRatios[i % skeletonRatios.length],
          );
        }
        final j = items[i];
        return JjalCard(key: ValueKey(j.id), jjal: j, onOpen: () => onOpen(j));
      },
    );
  }
}

/// 누르면 검색하는 칩. Flutter의 ActionChip은 접근성 트리에 checkbox로 잡혀서
/// 버튼 역할과 이름을 직접 붙인다.
class SearchChip extends StatelessWidget {
  const SearchChip({
    super.key,
    required this.label,
    required this.onTap,
    this.display,
    this.icon,
    this.compact = false,
  });
  final String label;
  final String? display;
  final IconData? icon;
  final bool compact;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: display ?? label,
      excludeSemantics: true,
      onTap: onTap,
      child: ActionChip(
        avatar: icon == null ? null : Icon(icon, size: 16),
        label: Text(
          display ?? label,
          style: compact ? const TextStyle(fontSize: 13) : null,
        ),
        visualDensity: compact ? VisualDensity.compact : null,
        onPressed: onTap,
      ),
    );
  }
}

class ExampleChips extends StatelessWidget {
  const ExampleChips({super.key, required this.onTap, this.center = false});
  final void Function(String) onTap;
  final bool center;

  static const examples = [
    '퇴근하고 싶을 때',
    '어이없음',
    '칭찬',
    '당황',
    '분노',
    '월요일',
    '배고픔',
    '축하',
  ];

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      alignment: center ? WrapAlignment.center : WrapAlignment.start,
      children: [
        for (final e in examples) SearchChip(label: e, onTap: () => onTap(e)),
      ],
    );
  }
}

class MessageState extends StatelessWidget {
  const MessageState({
    super.key,
    required this.icon,
    required this.title,
    this.body,
    this.child,
  });
  final IconData icon;
  final String title;
  final String? body;
  final Widget? child;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 64, horizontal: 16),
      child: Column(
        children: [
          Icon(icon, size: 40, color: AppColors.sub),
          const SizedBox(height: 14),
          Text(
            keepAll(title),
            semanticsLabel: title,
            textAlign: TextAlign.center,
            style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
          ),
          if (body != null) ...[
            const SizedBox(height: 6),
            Text(
              keepAll(body!),
              semanticsLabel: body!,
              textAlign: TextAlign.center,
              style: const TextStyle(color: AppColors.sub, fontSize: 14),
            ),
          ],
          if (child != null) ...[const SizedBox(height: 20), child!],
        ],
      ),
    );
  }
}
