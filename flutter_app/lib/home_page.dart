import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:go_router/go_router.dart';

import 'api.dart';
import 'theme.dart';
import 'web_actions.dart' show markPerf;
import 'widgets/detail_overlay.dart';
import 'widgets/grid.dart';
import 'widgets/top_bar.dart';

/// 주소에 담기는 화면 상태. `/?q=&safe=1`, 상세는 `/jjal/:id?...`(또는 `?id=`).
/// (형식 필터는 명세 변경으로 없앴다. 예전 주소의 `media=`는 무시한다.)
@immutable
class RouteParams {
  const RouteParams({this.q = '', this.safe = false, this.id});

  factory RouteParams.fromUri(Uri uri, {String? pathId}) {
    final qp = uri.queryParameters;
    return RouteParams(
      q: (qp['q'] ?? '').trim(),
      safe: qp['safe'] == '1' || qp['safe'] == 'true',
      id: int.tryParse(pathId ?? qp['id'] ?? ''),
    );
  }

  final String q;
  final bool safe;
  final int? id;

  RouteParams copyWith({String? q, bool? safe}) =>
      RouteParams(q: q ?? this.q, safe: safe ?? this.safe);

  RouteParams withId(int? id) => RouteParams(q: q, safe: safe, id: id);

  bool sameSearch(RouteParams o) => q == o.q && safe == o.safe;

  String toLocation() {
    final query = <String, String>{
      if (q.isNotEmpty) 'q': q,
      if (safe) 'safe': '1',
    };
    return Uri(
      path: id == null ? '/' : '/jjal/$id',
      queryParameters: query.isEmpty ? null : query,
    ).toString();
  }
}

class HomePage extends StatefulWidget {
  const HomePage({super.key, required this.params});
  final RouteParams params;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  static const _pageSize = 40;

  final _searchCtl = TextEditingController();
  final _searchFocus = FocusNode(debugLabel: 'search');
  final _scroll = ScrollController();

  List<Jjal> _items = [];
  int _total = 0;
  bool _loading = true;
  bool _loadingMore = false;
  String? _error;
  int _generation = 0;

  RouteParams get p => widget.params;
  bool get _hasMore => _items.length < _total;

  @override
  void initState() {
    super.initState();
    _searchCtl.text = p.q;
    _scroll.addListener(_onScroll);
    HardwareKeyboard.instance.addHandler(_onKey);
    _fetch(reset: true);
  }

  @override
  void didUpdateWidget(HomePage old) {
    super.didUpdateWidget(old);
    if (!p.sameSearch(old.params)) {
      if (_searchCtl.text != p.q) _searchCtl.text = p.q;
      if (_scroll.hasClients) _scroll.jumpTo(0);
      _fetch(reset: true);
    }
  }

  @override
  void dispose() {
    HardwareKeyboard.instance.removeHandler(_onKey);
    _searchCtl.dispose();
    _searchFocus.dispose();
    _scroll.dispose();
    super.dispose();
  }

  // ---- 키보드: `/` 검색창 포커스, Esc 상세 닫기 ----
  bool _onKey(KeyEvent e) {
    if (e is! KeyDownEvent) return false;
    if (e.logicalKey == LogicalKeyboardKey.escape) {
      if (p.id != null) {
        _go(p.withId(null));
        return true;
      }
      if (_searchFocus.hasFocus) {
        _searchFocus.unfocus();
        return true;
      }
      return false;
    }
    if (e.character == '/' && !_searchFocus.hasFocus) {
      _searchFocus.requestFocus();
      _searchCtl.selection = TextSelection(
        baseOffset: 0,
        extentOffset: _searchCtl.text.length,
      );
      return true;
    }
    return false;
  }

  // ---- 데이터 ----
  Future<void> _fetch({required bool reset}) async {
    final gen = reset ? ++_generation : _generation;
    final params = p;
    setState(() {
      if (reset) {
        _items = [];
        _total = 0;
        _loading = true;
        _error = null;
      } else {
        _loadingMore = true;
      }
    });
    try {
      final page = await Api.search(
        q: params.q,
        safe: params.safe,
        offset: reset ? 0 : _items.length,
        limit: _pageSize,
      );
      if (!mounted || gen != _generation) return;
      setState(() {
        _items = reset ? page.items : [..._items, ...page.items];
        _total = page.total;
        _loading = false;
        _loadingMore = false;
        // 페이지가 비었는데 total이 남아 있으면 더 부르지 않도록 맞춘다.
        if (page.items.isEmpty) _total = _items.length;
      });
      WidgetsBinding.instance.addPostFrameCallback((_) {
        markPerf('firstResults');
        _maybeLoadMore();
      });
    } on ApiException catch (e) {
      if (!mounted || gen != _generation) return;
      setState(() {
        _loading = false;
        _loadingMore = false;
        if (reset) {
          _error = e.message;
        }
      });
      if (!reset) showErrorRetry(e.message);
    }
  }

  void showErrorRetry(String message) {
    ScaffoldMessenger.maybeOf(context)?.showSnackBar(
      SnackBar(
        content: Text('더 불러오지 못했어요: $message'),
        behavior: SnackBarBehavior.floating,
        width: 360,
        action: SnackBarAction(
          label: '다시 시도',
          onPressed: () => _fetch(reset: false),
        ),
      ),
    );
  }

  void _onScroll() => _maybeLoadMore();

  void _maybeLoadMore() {
    if (!mounted || _loading || _loadingMore || !_hasMore || _error != null) {
      return;
    }
    if (!_scroll.hasClients) return;
    final pos = _scroll.position;
    if (pos.pixels >= pos.maxScrollExtent - 1200) _fetch(reset: false);
  }

  // ---- 이동 ----
  void _go(RouteParams next) => GoRouter.of(context).go(next.toLocation());

  void _search(String q) {
    _searchFocus.unfocus();
    _go(p.copyWith(q: q.trim()).withId(null));
  }

  void _open(Jjal j) => _go(p.withId(j.id));

  Jjal? _findLoaded(int id) {
    for (final j in _items) {
      if (j.id == id) return j;
    }
    return null;
  }

  // ---- 화면 ----
  @override
  Widget build(BuildContext context) {
    final title = p.q.isEmpty ? '짤찾기' : '${p.q} - 짤찾기';
    return Title(
      title: title,
      color: AppColors.ink,
      child: Scaffold(
        body: Stack(
          children: [
            ExcludeSemantics(
              excluding: p.id != null,
              child: Column(
                children: [
                  TopBar(
                    controller: _searchCtl,
                    focusNode: _searchFocus,
                    safe: p.safe,
                    onHome: () => _go(const RouteParams()),
                    onSubmit: _search,
                    onSafe: (s) => _go(p.copyWith(safe: s).withId(null)),
                  ),
                  Expanded(child: _body()),
                ],
              ),
            ),
            if (p.id != null)
              Positioned.fill(
                child: DetailOverlay(
                  key: ValueKey(p.id),
                  id: p.id!,
                  initial: _findLoaded(p.id!),
                  onClose: () => _go(p.withId(null)),
                  onTag: (t) => _search(t),
                  onOpenRelated: _open,
                ),
              ),
          ],
        ),
      ),
    );
  }

  Widget _body() {
    return LayoutBuilder(
      builder: (context, c) {
        final cols = gridColumnsFor(c.maxWidth);
        final hPad = c.maxWidth < 600 ? 10.0 : 24.0;
        return Scrollbar(
          controller: _scroll,
          child: CustomScrollView(
            controller: _scroll,
            slivers: [
              SliverPadding(
                padding: EdgeInsets.fromLTRB(hPad, 20, hPad, 14),
                sliver: SliverToBoxAdapter(child: _heading(c.maxWidth < 600)),
              ),
              ..._results(cols, hPad),
              const SliverToBoxAdapter(child: SizedBox(height: 48)),
            ],
          ),
        );
      },
    );
  }

  Widget _heading(bool narrow) {
    if (p.q.isEmpty) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            keepAll('상황을 말로 설명하면 딱 맞는 짤을 찾아드려요'),
            semanticsLabel: '상황을 말로 설명하면 딱 맞는 짤을 찾아드려요',
            style: TextStyle(
              fontSize: narrow ? 19 : 22,
              fontWeight: FontWeight.w700,
              height: 1.35,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            keepAll('블로그·카드뉴스·영상에 바로 붙여넣을 수 있게 복사와 다운로드를 지원해요'),
            semanticsLabel: '블로그·카드뉴스·영상에 바로 붙여넣을 수 있게 복사와 다운로드를 지원해요',
            style: const TextStyle(fontSize: 14, color: AppColors.sub),
          ),
          const SizedBox(height: 16),
          ExampleChips(onTap: _search),
          const SizedBox(height: 28),
          const Text(
            '새로 들어온 짤',
            style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700),
          ),
        ],
      );
    }
    return Text.rich(
      TextSpan(
        children: [
          TextSpan(
            text: '‘${p.q}’',
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
          const TextSpan(text: ' 검색 결과 '),
          TextSpan(
            text: _loading ? '…' : '$_total개',
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
        ],
      ),
      style: const TextStyle(fontSize: 18),
    );
  }

  List<Widget> _results(int cols, double hPad) {
    if (_error != null) {
      return [
        SliverToBoxAdapter(
          child: MessageState(
            icon: Icons.cloud_off_rounded,
            title: '짤을 불러오지 못했어요',
            body: _error,
            child: FilledButton(
              onPressed: () => _fetch(reset: true),
              child: const Text('다시 시도'),
            ),
          ),
        ),
      ];
    }
    if (!_loading && _items.isEmpty) {
      return [
        SliverToBoxAdapter(
          child: MessageState(
            icon: Icons.search_off_rounded,
            title: p.q.isEmpty ? '아직 짤이 없어요' : '‘${p.q}’에 맞는 짤이 없어요',
            body: '다른 말로 설명해 보세요',
            child: ExampleChips(onTap: _search, center: true),
          ),
        ),
      ];
    }
    return [
      SliverPadding(
        padding: EdgeInsets.symmetric(horizontal: hPad),
        sliver: JjalGridSliver(
          items: _items,
          columns: cols,
          skeletons: _loading ? cols * 4 : (_loadingMore ? cols * 2 : 0),
          onOpen: _open,
        ),
      ),
      if (!_loading && !_hasMore && _items.length > _pageSize)
        const SliverToBoxAdapter(
          child: Padding(
            padding: EdgeInsets.only(top: 28),
            child: Center(
              child: Text(
                '마지막 짤까지 다 봤어요',
                style: TextStyle(color: AppColors.sub, fontSize: 13),
              ),
            ),
          ),
        ),
    ];
  }
}

// go_router에서 쓰는 페이지 빌더: 홈과 상세가 같은 키를 써서 State(그리드·스크롤)를 유지한다.
Page<void> buildHomePage(GoRouterState state, {String? pathId}) {
  return NoTransitionPage<void>(
    key: const ValueKey('home'),
    child: HomePage(params: RouteParams.fromUri(state.uri, pathId: pathId)),
  );
}
