import 'package:flutter/material.dart';

import '../actions.dart';
import '../api.dart';
import '../theme.dart';
import '../web_actions.dart' show markPerf;

int _imagesShown = 0;

/// 네트워크 이미지 + 로딩 중 회색 자리 + 페이드인 + 실패 표시.
class JjalImage extends StatelessWidget {
  const JjalImage(this.url, {super.key, this.fit = BoxFit.cover});
  final String url;
  final BoxFit fit;

  @override
  Widget build(BuildContext context) {
    return ColoredBox(
      color: AppColors.placeholder,
      child: Image.network(
        url,
        fit: fit,
        width: double.infinity,
        height: double.infinity,
        gaplessPlayback: true,
        frameBuilder: (context, child, frame, sync) {
          if (sync) return child;
          if (frame != null) {
            _imagesShown++;
            if (_imagesShown == 1) markPerf('firstImage');
            if (_imagesShown == 8) markPerf('eightImages');
          }
          return AnimatedOpacity(
            opacity: frame == null ? 0 : 1,
            duration: const Duration(milliseconds: 180),
            child: child,
          );
        },
        errorBuilder: (context, error, stack) => const Center(
          child: Icon(Icons.broken_image_outlined, color: AppColors.sub),
        ),
      ),
    );
  }
}

class VideoBadge extends StatelessWidget {
  const VideoBadge({super.key});
  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: 0.72),
        borderRadius: BorderRadius.circular(6),
      ),
      child: const Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.play_arrow_rounded, size: 13, color: Colors.white),
          SizedBox(width: 2),
          Text(
            '움짤',
            style: TextStyle(
              color: Colors.white,
              fontSize: 11,
              fontWeight: FontWeight.w700,
              height: 1.2,
            ),
          ),
        ],
      ),
    );
  }
}

/// 그리드 카드. 비율은 API의 width/height로 먼저 잡아 레이아웃이 흔들리지 않는다.
/// 데스크톱 hover 시 하단 오버레이(제목 + 복사/다운로드), 터치는 탭 → 상세.
class JjalCard extends StatefulWidget {
  const JjalCard({super.key, required this.jjal, required this.onOpen});
  final Jjal jjal;
  final VoidCallback onOpen;

  @override
  State<JjalCard> createState() => _JjalCardState();
}

class _JjalCardState extends State<JjalCard> {
  bool _hover = false;

  @override
  Widget build(BuildContext context) {
    final j = widget.jjal;
    return Semantics(
      label: j.title,
      button: true,
      child: MouseRegion(
        cursor: SystemMouseCursors.click,
        onEnter: (_) => setState(() => _hover = true),
        onExit: (_) => setState(() => _hover = false),
        child: GestureDetector(
          onTap: widget.onOpen,
          child: ClipRRect(
            borderRadius: BorderRadius.circular(12),
            child: AspectRatio(
              aspectRatio: j.aspectRatio,
              child: Stack(
                fit: StackFit.expand,
                children: [
                  JjalImage(j.imageUrl),
                  if (j.isVideo)
                    const Positioned(left: 8, top: 8, child: VideoBadge()),
                  Positioned(
                    left: 0,
                    right: 0,
                    bottom: 0,
                    child: IgnorePointer(
                      ignoring: !_hover,
                      child: AnimatedOpacity(
                        opacity: _hover ? 1 : 0,
                        duration: const Duration(milliseconds: 140),
                        child: _HoverBar(jjal: j),
                      ),
                    ),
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

class _HoverBar extends StatelessWidget {
  const _HoverBar({required this.jjal});
  final Jjal jjal;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.fromLTRB(10, 28, 6, 6),
      decoration: const BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(0x00000000), Color(0xCC000000)],
        ),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(
                keepAll(jjal.title),
                semanticsLabel: jjal.title,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  color: Colors.white,
                  fontSize: 13,
                  fontWeight: FontWeight.w700,
                  height: 1.3,
                ),
              ),
            ),
          ),
          _QuickButton(
            icon: Icons.content_copy_rounded,
            tooltip: '이미지 복사',
            onTap: () => JjalActions.copyImage(jjal),
          ),
          _QuickButton(
            icon: Icons.download_rounded,
            tooltip: '다운로드',
            onTap: () => JjalActions.download(jjal),
          ),
        ],
      ),
    );
  }
}

class _QuickButton extends StatelessWidget {
  const _QuickButton({
    required this.icon,
    required this.tooltip,
    required this.onTap,
  });
  final IconData icon;
  final String tooltip;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: tooltip,
      child: Material(
        color: Colors.white.withValues(alpha: 0.92),
        shape: const CircleBorder(),
        child: InkWell(
          customBorder: const CircleBorder(),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(7),
            child: Icon(icon, size: 16, color: AppColors.ink),
          ),
        ),
      ),
    ).withLeftGap(4);
  }
}

extension on Widget {
  Widget withLeftGap(double gap) => Padding(
    padding: EdgeInsets.only(left: gap),
    child: this,
  );
}

/// 로딩 스켈레톤(은은하게 깜빡임).
class SkeletonCard extends StatefulWidget {
  const SkeletonCard({super.key, required this.aspectRatio});
  final double aspectRatio;

  @override
  State<SkeletonCard> createState() => _SkeletonCardState();
}

class _SkeletonCardState extends State<SkeletonCard>
    with SingleTickerProviderStateMixin {
  late final AnimationController _c = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 900),
  )..repeat(reverse: true);

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AspectRatio(
      aspectRatio: widget.aspectRatio,
      child: FadeTransition(
        opacity: Tween(begin: 0.55, end: 1.0).animate(_c),
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: AppColors.placeholder,
            borderRadius: BorderRadius.circular(12),
          ),
        ),
      ),
    );
  }
}

const skeletonRatios = [
  0.8,
  1.25,
  1.0,
  0.7,
  1.4,
  0.9,
  1.1,
  0.75,
  1.3,
  1.0,
  0.85,
  1.2,
];
