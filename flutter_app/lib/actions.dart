import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import 'api.dart';
import 'web_actions.dart' as web_actions;

final GlobalKey<ScaffoldMessengerState> messengerKey =
    GlobalKey<ScaffoldMessengerState>();

void showToast(String message, {bool error = false}) {
  final m = messengerKey.currentState;
  if (m == null) return;
  m.hideCurrentSnackBar();
  m.showSnackBar(
    SnackBar(
      content: Row(
        children: [
          Icon(
            error ? Icons.error_outline : Icons.check_circle,
            size: 18,
            color: error ? const Color(0xFFFF8A80) : const Color(0xFFFFD43B),
          ),
          const SizedBox(width: 10),
          Expanded(child: Text(message)),
        ],
      ),
      behavior: SnackBarBehavior.floating,
      width: 360,
      duration: const Duration(milliseconds: 2200),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
    ),
  );
}

/// 카드·상세에서 같이 쓰는 동작들. 결과는 토스트로 알린다.
class JjalActions {
  static Future<void> copyImage(Jjal j) async {
    try {
      await web_actions.copyImageToClipboard(j.imageUrl);
      showToast('클립보드에 복사했어요');
    } on UnsupportedError catch (e) {
      showToast('${e.message}', error: true);
    } catch (_) {
      showToast('이미지를 복사하지 못했어요. 다시 시도해 주세요', error: true);
    }
  }

  static bool hasVideoFile(Jjal j) => j.isVideo && j.videoUrl != null;

  static Future<void> download(Jjal j) async {
    final video = hasVideoFile(j);
    final url = video ? j.videoUrl! : j.imageUrl;
    final name = 'jjal-${j.id}.${video ? 'mp4' : j.fileExtension}';
    try {
      await web_actions.downloadFile(url, name);
      showToast('$name 저장을 시작했어요');
    } catch (_) {
      showToast('다운로드하지 못했어요', error: true);
    }
  }

  static Future<void> copyImageUrl(Jjal j) async {
    try {
      await Clipboard.setData(ClipboardData(text: j.imageUrl));
      showToast('이미지 주소를 복사했어요');
    } catch (_) {
      showToast('주소를 복사하지 못했어요', error: true);
    }
  }

  static void openSource(Jjal j) => web_actions.openInNewTab(j.sourceUrl);
}
