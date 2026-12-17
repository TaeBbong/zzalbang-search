// 브라우저 API(클립보드, 다운로드, 새 탭)를 package:web + dart:js_interop로 부른다.
import 'dart:async';
import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:web/web.dart' as web;

Future<web.Blob> _fetchBlob(String url) async {
  final res = await web.window.fetch(url.toJS).toDart;
  if (!res.ok) throw Exception('HTTP ${res.status}');
  return res.blob().toDart;
}

/// webp/jpg 등을 PNG Blob으로 바꾼다. 브라우저 클립보드는 image/png만 확실히 받아준다.
Future<web.Blob> _toPng(web.Blob blob) async {
  if (blob.type == 'image/png') return blob;
  final bmp = await web.window.createImageBitmap(blob).toDart;
  try {
    final canvas = web.OffscreenCanvas(bmp.width, bmp.height);
    final ctx =
        canvas.getContext('2d')! as web.OffscreenCanvasRenderingContext2D;
    ctx.drawImage(bmp, 0, 0);
    return await canvas
        .convertToBlob(web.ImageEncodeOptions(type: 'image/png'))
        .toDart;
  } finally {
    bmp.close();
  }
}

bool get canCopyImage =>
    globalContext.has('ClipboardItem') && globalContext.has('OffscreenCanvas');

/// 이미지를 PNG로 바꿔 클립보드에 넣는다.
///
/// ClipboardItem에 `Promise<Blob>`을 그대로 넘겨서, fetch·변환이 끝나기 전에
/// `clipboard.write`를 사용자 동작(클릭) 안에서 바로 호출한다(Safari도 이 방식만 허용).
Future<void> copyImageToClipboard(String url) async {
  if (!canCopyImage) {
    throw UnsupportedError('이 브라우저는 이미지 복사를 지원하지 않아요');
  }
  final png = _fetchBlob(url).then(_toPng);
  final data = JSObject();
  data['image/png'] = png.toJS;
  final item = web.ClipboardItem(data);
  await web.window.navigator.clipboard.write([item].toJS).toDart;
}

/// 파일 저장. 같은 출처 정책 때문에 blob으로 받아 object URL + a[download]로 저장한다.
Future<void> downloadFile(String url, String filename) async {
  final blob = await _fetchBlob(url);
  final objectUrl = web.URL.createObjectURL(blob);
  final a = web.HTMLAnchorElement()
    ..href = objectUrl
    ..download = filename
    ..style.display = 'none';
  web.document.body!.append(a);
  a.click();
  a.remove();
  Timer(const Duration(seconds: 30), () => web.URL.revokeObjectURL(objectUrl));
}

void openInNewTab(String url) {
  web.window.open(url, '_blank', 'noopener');
}

/// 성능 측정용 표시. Playwright 스크립트가 `window.__zzal`을 읽는다.
void markPerf(String name) {
  final now = web.window.performance.now();
  var bag = globalContext['__zzal'] as JSObject?;
  if (bag == null) {
    bag = JSObject();
    globalContext['__zzal'] = bag;
  }
  if (!bag.has(name)) bag[name] = now.toJS;
}
