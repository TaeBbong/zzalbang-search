import 'package:flutter/material.dart';

class AppColors {
  static const accent = Color(0xFFFFD43B);
  static const ink = Color(0xFF1B1B1F);
  static const sub = Color(0xFF6B6B76);
  static const line = Color(0xFFE8E8EC);
  static const surface = Color(0xFFF4F4F6);
  static const placeholder = Color(0xFFECECF0);
}

ThemeData buildTheme() {
  final scheme =
      ColorScheme.fromSeed(
        seedColor: AppColors.accent,
        brightness: Brightness.light,
      ).copyWith(
        primary: AppColors.ink,
        onPrimary: Colors.white,
        secondary: AppColors.accent,
        onSecondary: AppColors.ink,
        surface: Colors.white,
        onSurface: AppColors.ink,
      );
  final base = ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    fontFamily: 'Pretendard',
    scaffoldBackgroundColor: Colors.white,
    splashFactory: InkSparkle.constantTurbulenceSeedSplashFactory,
  );
  return base.copyWith(
    textTheme: base.textTheme.apply(
      bodyColor: AppColors.ink,
      displayColor: AppColors.ink,
    ),
    snackBarTheme: const SnackBarThemeData(
      backgroundColor: AppColors.ink,
      contentTextStyle: TextStyle(
        fontFamily: 'Pretendard',
        color: Colors.white,
        fontSize: 14,
      ),
    ),
    chipTheme: base.chipTheme.copyWith(
      side: const BorderSide(color: AppColors.line),
      backgroundColor: Colors.white,
      selectedColor: AppColors.accent,
      checkmarkColor: AppColors.ink,
      labelStyle: const TextStyle(
        fontFamily: 'Pretendard',
        fontSize: 14,
        color: AppColors.ink,
      ),
      shape: const StadiumBorder(),
    ),
    tooltipTheme: const TooltipThemeData(
      textStyle: TextStyle(
        fontFamily: 'Pretendard',
        fontSize: 12,
        color: Colors.white,
      ),
    ),
  );
}

/// 화면 폭에 따른 메이슨리 열 수: 모바일 2, 태블릿 3~4, 데스크톱 5~6.
int gridColumnsFor(double width) {
  if (width < 600) return 2;
  if (width < 840) return 3;
  if (width < 1100) return 4;
  if (width < 1500) return 5;
  return 6;
}

const double gridGap = 10;

/// Flutter에는 CSS `word-break: keep-all`이 없어서 한글이 글자 단위로 줄바꿈된다
/// ("찾아드|려요"). 한글 어절 안 글자 사이에 WORD JOINER(U+2060)를 넣어 띄어쓰기에서만
/// 줄이 바뀌게 한다. 복사하면 U+2060도 같이 복사되므로 선택 가능한 텍스트에는 쓰지 않는다.
String keepAll(String s) {
  final b = StringBuffer();
  final runes = s.runes.toList();
  for (var i = 0; i < runes.length; i++) {
    b.writeCharCode(runes[i]);
    if (i + 1 < runes.length &&
            _isHangul(runes[i]) &&
            _isWordChar(runes[i + 1]) ||
        i + 1 < runes.length &&
            _isWordChar(runes[i]) &&
            _isHangul(runes[i + 1])) {
      b.writeCharCode(0x2060);
    }
  }
  return b.toString();
}

bool _isHangul(int c) =>
    (c >= 0xAC00 && c <= 0xD7A3) || (c >= 0x3131 && c <= 0x318E);

bool _isWordChar(int c) =>
    _isHangul(c) ||
    (c >= 0x30 && c <= 0x39) ||
    (c >= 0x41 && c <= 0x5A) ||
    (c >= 0x61 && c <= 0x7A);
