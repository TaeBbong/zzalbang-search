import 'package:flutter/material.dart';
import 'package:web/web.dart' as web;

/// HTML `<video>`를 플랫폼 뷰로 띄운다(자동재생·반복·음소거). 실패하면 [fallback](포스터).
class VideoView extends StatefulWidget {
  const VideoView({
    super.key,
    required this.src,
    required this.poster,
    required this.fallback,
  });
  final String src;
  final String poster;
  final Widget fallback;

  @override
  State<VideoView> createState() => _VideoViewState();
}

class _VideoViewState extends State<VideoView> {
  bool _failed = false;

  void _setup(Object element) {
    final v = element as web.HTMLVideoElement;
    v
      ..muted = true
      ..defaultMuted = true
      ..autoplay = true
      ..loop = true
      ..playsInline = true
      ..controls = false
      ..poster = widget.poster
      ..style.width = '100%'
      ..style.height = '100%'
      ..style.objectFit = 'contain'
      ..style.backgroundColor = '#000';
    web.EventStreamProviders.errorEvent.forElement(v).listen((_) {
      if (mounted) setState(() => _failed = true);
    });
    v.src = widget.src;
  }

  @override
  Widget build(BuildContext context) {
    if (_failed) return widget.fallback;
    return HtmlElementView.fromTagName(
      tagName: 'video',
      onElementCreated: _setup,
    );
  }
}
