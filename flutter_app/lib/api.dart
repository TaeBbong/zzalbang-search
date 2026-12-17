import 'dart:convert';

import 'package:http/http.dart' as http;

/// API 주소. `flutter run/build --dart-define=API_BASE=http://host:port` 로 바꾼다.
const String apiBase = String.fromEnvironment(
  'API_BASE',
  defaultValue: 'http://localhost:8000',
);

/// `/media/...` 같은 상대 경로에 API 주소를 붙인다.
String absoluteUrl(String path) =>
    path.startsWith('http') ? path : '$apiBase$path';

class Jjal {
  Jjal({
    required this.id,
    required this.title,
    required this.tags,
    required this.summary,
    required this.textInImage,
    required this.mediaType,
    required this.imageUrl,
    required this.videoUrl,
    required this.sourceUrl,
    required this.uploadDate,
    required this.profanity,
    required this.width,
    required this.height,
    this.situations = const [],
    this.emotions = const [],
    this.memeName,
  });

  factory Jjal.fromJson(Map<String, dynamic> j) => Jjal(
    id: j['id'] as int,
    title: (j['title'] as String?) ?? '',
    tags: ((j['tags'] as List?) ?? const []).cast<String>(),
    summary: j['summary'] as String?,
    textInImage: j['textInImage'] as String?,
    mediaType: (j['mediaType'] as String?) ?? 'image',
    imageUrl: absoluteUrl(j['imageUrl'] as String),
    videoUrl: j['videoUrl'] == null
        ? null
        : absoluteUrl(j['videoUrl'] as String),
    sourceUrl: j['sourceUrl'] as String,
    uploadDate: j['uploadDate'] as String?,
    profanity: (j['profanity'] as bool?) ?? false,
    width: j['width'] as int?,
    height: j['height'] as int?,
    situations: ((j['situations'] as List?) ?? const []).cast<String>(),
    emotions: ((j['emotions'] as List?) ?? const []).cast<String>(),
    memeName: j['memeName'] as String?,
  );

  final int id;
  final String title;
  final List<String> tags;
  final String? summary;
  final String? textInImage;
  final String mediaType;
  final String imageUrl; // 절대 URL
  final String? videoUrl; // 절대 URL (우리 서버에 받아둔 영상만), 없으면 null
  final String sourceUrl;
  final String? uploadDate;
  final bool profanity;
  final int? width;
  final int? height;
  final List<String> situations; // AI가 만든 "쓰기 좋은 상황" 문장
  final List<String> emotions; // 감정 단어
  final String? memeName; // 알려진 밈 이름

  bool get isVideo => mediaType == 'video';

  /// 레이아웃용 가로/세로 비율. 크기를 모르면 정사각형으로 둔다.
  double get aspectRatio {
    final w = width, h = height;
    if (w == null || h == null || w <= 0 || h <= 0) return 1;
    return (w / h).clamp(0.4, 2.5);
  }

  String get fileExtension {
    final path = Uri.parse(imageUrl).path;
    final dot = path.lastIndexOf('.');
    return dot < 0 ? 'jpg' : path.substring(dot + 1);
  }
}

class SearchPage {
  SearchPage(this.total, this.items);
  final int total;
  final List<Jjal> items;
}

class JjalDetail {
  JjalDetail(this.item, this.related);
  final Jjal item;
  final List<Jjal> related;
}

class ApiException implements Exception {
  ApiException(this.message);
  final String message;
  @override
  String toString() => message;
}

class Api {
  Api._();
  static final http.Client _client = http.Client();

  static Future<Map<String, dynamic>> _get(Uri uri) async {
    final http.Response res;
    try {
      res = await _client.get(uri).timeout(const Duration(seconds: 15));
    } catch (e) {
      throw ApiException('서버에 연결하지 못했어요');
    }
    if (res.statusCode == 404) throw ApiException('짤을 찾을 수 없어요');
    if (res.statusCode != 200) {
      throw ApiException('서버 오류가 났어요 (${res.statusCode})');
    }
    return jsonDecode(utf8.decode(res.bodyBytes)) as Map<String, dynamic>;
  }

  static Future<SearchPage> search({
    required String q,
    required bool safe,
    int offset = 0,
    int limit = 40,
  }) async {
    final uri = Uri.parse('$apiBase/api/search').replace(
      queryParameters: {
        'q': q,
        'offset': '$offset',
        'limit': '$limit',
        'safe': '$safe',
      },
    );
    final j = await _get(uri);
    return SearchPage(
      j['total'] as int,
      (j['items'] as List)
          .map((e) => Jjal.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }

  static Future<JjalDetail> item(int id, {int related = 12}) async {
    final j = await _get(Uri.parse('$apiBase/api/items/$id?related=$related'));
    return JjalDetail(
      Jjal.fromJson(j['item'] as Map<String, dynamic>),
      (j['related'] as List)
          .map((e) => Jjal.fromJson(e as Map<String, dynamic>))
          .toList(),
    );
  }
}
