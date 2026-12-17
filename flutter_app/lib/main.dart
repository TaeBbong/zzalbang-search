import 'package:flutter/material.dart';
import 'package:flutter_web_plugins/url_strategy.dart';
import 'package:go_router/go_router.dart';

import 'actions.dart';
import 'home_page.dart';
import 'theme.dart';

void main() {
  // `#/` 없는 깔끔한 주소. 정적 서버는 모르는 경로에 index.html을 돌려줘야 한다(tool/serve.py).
  usePathUrlStrategy();
  runApp(const ZzalApp());
}

final GoRouter _router = GoRouter(
  routes: [
    GoRoute(path: '/', pageBuilder: (context, state) => buildHomePage(state)),
    GoRoute(
      path: '/jjal/:id',
      pageBuilder: (context, state) =>
          buildHomePage(state, pathId: state.pathParameters['id']),
    ),
  ],
  // 모르는 주소는 첫 화면으로
  redirect: (context, state) {
    final path = state.uri.path;
    if (path == '/' || RegExp(r'^/jjal/\d+$').hasMatch(path)) return null;
    return '/';
  },
);

class ZzalApp extends StatelessWidget {
  const ZzalApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp.router(
      title: '짤찾기',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(),
      scaffoldMessengerKey: messengerKey,
      routerConfig: _router,
    );
  }
}
