import 'package:flutter/material.dart';

import '../actions.dart';
import '../api.dart';
import '../theme.dart';
import 'grid.dart';
import 'jjal_card.dart';
import 'video_view.dart';

/// 상세 모달. 주소(/jjal/:id)에 반영되어 새로고침·공유해도 다시 열린다.
class DetailOverlay extends StatefulWidget {
  const DetailOverlay({
    super.key,
    required this.id,
    required this.initial,
    required this.onClose,
    required this.onTag,
    required this.onOpenRelated,
  });

  final int id;
  final Jjal? initial;
  final VoidCallback onClose;
  final void Function(String tag) onTag;
  final void Function(Jjal) onOpenRelated;

  @override
  State<DetailOverlay> createState() => _DetailOverlayState();
}

class _DetailOverlayState extends State<DetailOverlay> {
  JjalDetail? _detail;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _error = null);
    try {
      final d = await Api.item(widget.id);
      if (mounted) setState(() => _detail = d);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  @override
  Widget build(BuildContext context) {
    final item = _detail?.item ?? widget.initial;
    return LayoutBuilder(
      builder: (context, c) {
        final narrow = c.maxWidth < 760;
        final panel = Material(
          color: Colors.white,
          borderRadius: BorderRadius.circular(narrow ? 0 : 16),
          clipBehavior: Clip.antiAlias,
          child: Stack(
            children: [
              Positioned.fill(child: _content(item, narrow, c)),
              Positioned(
                right: 10,
                top: 10,
                child: Material(
                  color: Colors.white.withValues(alpha: 0.9),
                  shape: const CircleBorder(),
                  elevation: 1,
                  child: IconButton(
                    tooltip: '닫기 (Esc)',
                    icon: const Icon(Icons.close_rounded),
                    onPressed: widget.onClose,
                  ),
                ),
              ),
            ],
          ),
        );
        return Stack(
          children: [
            Positioned.fill(
              child: GestureDetector(
                onTap: widget.onClose,
                child: const ColoredBox(color: Color(0x8C000000)),
              ),
            ),
            Padding(
              padding: narrow
                  ? EdgeInsets.zero
                  : const EdgeInsets.symmetric(horizontal: 24, vertical: 24),
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 1120),
                  child: panel,
                ),
              ),
            ),
          ],
        );
      },
    );
  }

  Widget _content(Jjal? item, bool narrow, BoxConstraints screen) {
    if (item == null) {
      if (_error != null) {
        return Center(
          child: MessageState(
            icon: Icons.error_outline,
            title: _error!,
            child: FilledButton(onPressed: _load, child: const Text('다시 시도')),
          ),
        );
      }
      return const Center(child: CircularProgressIndicator());
    }
    final mediaMaxH = (screen.maxHeight * (narrow ? 0.55 : 0.7)).clamp(
      220.0,
      680.0,
    );
    final related = _detail?.related;
    final pad = narrow ? 16.0 : 28.0;
    return CustomScrollView(
      slivers: [
        SliverPadding(
          padding: EdgeInsets.fromLTRB(pad, narrow ? 56 : pad, pad, 8),
          sliver: SliverToBoxAdapter(
            child: narrow
                ? Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      _Media(item: item, maxHeight: mediaMaxH),
                      const SizedBox(height: 18),
                      _Info(item: item, onTag: widget.onTag),
                    ],
                  )
                : Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        flex: 3,
                        child: _Media(item: item, maxHeight: mediaMaxH),
                      ),
                      const SizedBox(width: 28),
                      Expanded(
                        flex: 2,
                        child: Padding(
                          padding: const EdgeInsets.only(top: 36),
                          child: _Info(item: item, onTag: widget.onTag),
                        ),
                      ),
                    ],
                  ),
          ),
        ),
        SliverPadding(
          padding: EdgeInsets.fromLTRB(pad, 28, pad, 12),
          sliver: const SliverToBoxAdapter(
            child: Text(
              '비슷한 짤',
              style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
            ),
          ),
        ),
        if (related != null && related.isEmpty)
          const SliverToBoxAdapter(
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: 28, vertical: 12),
              child: Text(
                '비슷한 짤이 아직 없어요',
                style: TextStyle(color: AppColors.sub),
              ),
            ),
          )
        else
          SliverPadding(
            padding: EdgeInsets.fromLTRB(pad, 0, pad, pad),
            sliver: JjalGridSliver(
              items: related ?? const [],
              skeletons: related == null ? 8 : 0,
              columns: narrow ? 2 : 4,
              onOpen: widget.onOpenRelated,
            ),
          ),
      ],
    );
  }
}

class _Media extends StatelessWidget {
  const _Media({required this.item, required this.maxHeight});
  final Jjal item;
  final double maxHeight;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, c) {
        final ar = item.aspectRatio;
        final h = (c.maxWidth / ar).clamp(160.0, maxHeight);
        final image = JjalImage(item.imageUrl, fit: BoxFit.contain);
        // 받아둔 영상이 없거나 재생에 실패한 움짤: 포스터 + 원본에서 보기
        final posterWithLink = Stack(
          children: [
            Positioned.fill(child: image),
            Positioned(
              left: 0,
              right: 0,
              bottom: 12,
              child: Center(child: _SourceVideoButton(item: item)),
            ),
          ],
        );
        final Widget media;
        if (item.isVideo && item.videoUrl != null) {
          media = VideoView(
            src: item.videoUrl!,
            poster: item.imageUrl,
            fallback: posterWithLink,
          );
        } else if (item.isVideo) {
          media = posterWithLink;
        } else {
          media = image;
        }
        return Container(
          height: h,
          decoration: BoxDecoration(
            color: AppColors.surface,
            borderRadius: BorderRadius.circular(12),
          ),
          clipBehavior: Clip.antiAlias,
          child: Stack(
            children: [
              Positioned.fill(
                child: Center(
                  child: AspectRatio(aspectRatio: ar, child: media),
                ),
              ),
              if (item.isVideo)
                const Positioned(left: 10, top: 10, child: VideoBadge()),
            ],
          ),
        );
      },
    );
  }
}

class _SourceVideoButton extends StatelessWidget {
  const _SourceVideoButton({required this.item});
  final Jjal item;

  @override
  Widget build(BuildContext context) {
    return FilledButton.icon(
      style: FilledButton.styleFrom(
        backgroundColor: Colors.black.withValues(alpha: 0.75),
        foregroundColor: Colors.white,
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      ),
      onPressed: () => JjalActions.openSource(item),
      icon: const Icon(Icons.play_circle_outline, size: 18),
      label: const Text('원본에서 움짤 보기'),
    );
  }
}

class _Info extends StatelessWidget {
  const _Info({required this.item, required this.onTag});
  final Jjal item;
  final void Function(String) onTag;

  @override
  Widget build(BuildContext context) {
    final videoFile = JjalActions.hasVideoFile(item);
    final meta = [
      if (item.memeName != null && item.memeName!.isNotEmpty)
        '밈: ${item.memeName}',
      if (item.uploadDate != null) '${item.uploadDate} 등록',
      if (item.profanity) '비속어 포함',
    ].join(' · ');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SelectionArea(
          child: Text(
            item.title,
            style: const TextStyle(
              fontSize: 22,
              fontWeight: FontWeight.w700,
              height: 1.35,
            ),
          ),
        ),
        if (meta.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(
            meta,
            style: const TextStyle(color: AppColors.sub, fontSize: 13),
          ),
        ],
        const SizedBox(height: 12),
        if (item.tags.isNotEmpty)
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              for (final t in item.tags)
                SearchChip(
                  label: t,
                  display: '#$t',
                  compact: true,
                  onTap: () => onTag(t),
                ),
            ],
          ),
        const SizedBox(height: 20),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            FilledButton.icon(
              style: FilledButton.styleFrom(
                backgroundColor: AppColors.accent,
                foregroundColor: AppColors.ink,
                padding: const EdgeInsets.symmetric(
                  horizontal: 18,
                  vertical: 14,
                ),
                textStyle: const TextStyle(
                  fontFamily: 'Pretendard',
                  fontWeight: FontWeight.w700,
                  fontSize: 15,
                ),
              ),
              onPressed: () => JjalActions.copyImage(item),
              icon: const Icon(Icons.content_copy_rounded, size: 18),
              label: Text(item.isVideo ? '포스터 이미지 복사' : '이미지 복사'),
            ),
            _OutlineAction(
              icon: Icons.download_rounded,
              label: item.isVideo && !videoFile ? '포스터 다운로드' : '다운로드',
              onTap: () => JjalActions.download(item),
            ),
            _OutlineAction(
              icon: Icons.link_rounded,
              label: '이미지 주소 복사',
              onTap: () => JjalActions.copyImageUrl(item),
            ),
            _OutlineAction(
              icon: Icons.open_in_new_rounded,
              label: '원본 보기',
              onTap: () => JjalActions.openSource(item),
            ),
          ],
        ),
        if (item.situations.isNotEmpty) ...[
          const SizedBox(height: 24),
          const Text(
            '이럴 때 쓰세요',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          for (final s in item.situations)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Padding(
                    padding: EdgeInsets.only(top: 8, right: 8),
                    child: SizedBox.square(
                      dimension: 5,
                      child: DecoratedBox(
                        decoration: BoxDecoration(
                          color: AppColors.sub,
                          shape: BoxShape.circle,
                        ),
                      ),
                    ),
                  ),
                  Expanded(
                    child: Text(
                      keepAll(s),
                      semanticsLabel: s,
                      style: const TextStyle(fontSize: 15, height: 1.5),
                    ),
                  ),
                ],
              ),
            ),
        ],
        if (item.emotions.isNotEmpty) ...[
          SizedBox(height: item.situations.isNotEmpty ? 8 : 24),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              for (final e in item.emotions)
                SearchChip(
                  label: e,
                  icon: Icons.mood_rounded,
                  compact: true,
                  onTap: () => onTag(e),
                ),
            ],
          ),
        ],
        if (item.summary != null && item.summary!.isNotEmpty) ...[
          const SizedBox(height: 24),
          const _SectionLabel('AI 요약'),
          Text(
            keepAll(item.summary!),
            semanticsLabel: item.summary!,
            style: const TextStyle(fontSize: 15, height: 1.6),
          ),
        ],
        if (item.textInImage != null && item.textInImage!.isNotEmpty) ...[
          const SizedBox(height: 18),
          const _SectionLabel('이미지 속 글자'),
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: AppColors.surface,
              borderRadius: BorderRadius.circular(10),
            ),
            child: SelectionArea(
              child: Text(
                item.textInImage!,
                style: const TextStyle(fontSize: 14, height: 1.6),
              ),
            ),
          ),
        ],
      ],
    );
  }
}

class _SectionLabel extends StatelessWidget {
  const _SectionLabel(this.text);
  final String text;
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(bottom: 6),
    child: Text(
      text,
      style: const TextStyle(
        fontSize: 13,
        color: AppColors.sub,
        fontWeight: FontWeight.w700,
      ),
    ),
  );
}

class _OutlineAction extends StatelessWidget {
  const _OutlineAction({
    required this.icon,
    required this.label,
    required this.onTap,
  });
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return OutlinedButton.icon(
      style: OutlinedButton.styleFrom(
        foregroundColor: AppColors.ink,
        side: const BorderSide(color: AppColors.line),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
        textStyle: const TextStyle(fontFamily: 'Pretendard', fontSize: 14),
      ),
      onPressed: onTap,
      icon: Icon(icon, size: 18),
      label: Text(label),
    );
  }
}
