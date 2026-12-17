import 'package:flutter/material.dart';

import '../theme.dart';

/// 상단 고정 바: 로고, 검색창, 순한 맛 토글.
class TopBar extends StatelessWidget {
  const TopBar({
    super.key,
    required this.controller,
    required this.focusNode,
    required this.safe,
    required this.onHome,
    required this.onSubmit,
    required this.onSafe,
  });

  final TextEditingController controller;
  final FocusNode focusNode;
  final bool safe;
  final VoidCallback onHome;
  final void Function(String) onSubmit;
  final void Function(bool) onSafe;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.white,
      child: Container(
        decoration: const BoxDecoration(
          border: Border(bottom: BorderSide(color: AppColors.line)),
        ),
        child: LayoutBuilder(
          builder: (context, c) {
            final wide = c.maxWidth >= 900;
            final search = _SearchField(
              controller: controller,
              focusNode: focusNode,
              onSubmit: onSubmit,
              compact: !wide,
            );
            final filters = _SafeToggle(safe: safe, onSafe: onSafe);
            if (wide) {
              return Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 24,
                  vertical: 12,
                ),
                child: Row(
                  children: [
                    _Logo(onTap: onHome),
                    const SizedBox(width: 24),
                    Expanded(
                      child: Align(
                        alignment: Alignment.centerLeft,
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 680),
                          child: search,
                        ),
                      ),
                    ),
                    const SizedBox(width: 20),
                    filters,
                  ],
                ),
              );
            }
            return Padding(
              padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
              child: Column(
                children: [
                  Row(
                    children: [
                      _Logo(onTap: onHome, small: true),
                      const Spacer(),
                      filters,
                    ],
                  ),
                  const SizedBox(height: 8),
                  search,
                ],
              ),
            );
          },
        ),
      ),
    );
  }
}

class _Logo extends StatelessWidget {
  const _Logo({required this.onTap, this.small = false});
  final VoidCallback onTap;
  final bool small;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      link: true,
      label: '짤찾기 처음 화면',
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: Container(
          padding: EdgeInsets.symmetric(
            horizontal: small ? 8 : 10,
            vertical: 4,
          ),
          decoration: BoxDecoration(
            color: AppColors.accent,
            borderRadius: BorderRadius.circular(8),
          ),
          child: Text(
            '짤찾기',
            style: TextStyle(
              fontSize: small ? 17 : 20,
              fontWeight: FontWeight.w700,
              letterSpacing: -0.5,
              color: AppColors.ink,
            ),
          ),
        ),
      ),
    );
  }
}

class _SearchField extends StatelessWidget {
  const _SearchField({
    required this.controller,
    required this.focusNode,
    required this.onSubmit,
    required this.compact,
  });
  final TextEditingController controller;
  final FocusNode focusNode;
  final void Function(String) onSubmit;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(
          child: TextField(
            controller: controller,
            focusNode: focusNode,
            textInputAction: TextInputAction.search,
            onSubmitted: onSubmit,
            style: const TextStyle(fontSize: 15),
            decoration: InputDecoration(
              isDense: true,
              filled: true,
              fillColor: AppColors.surface,
              hintText: compact
                  ? '어떤 상황에 쓸 짤인가요?'
                  : '어떤 상황에 쓸 짤인가요? 예: 월요일 아침 출근하기 싫을 때',
              hintStyle: const TextStyle(color: AppColors.sub, fontSize: 15),
              prefixIcon: const Icon(
                Icons.search_rounded,
                color: AppColors.sub,
                size: 20,
              ),
              suffixIcon: ValueListenableBuilder(
                valueListenable: controller,
                builder: (context, v, _) => v.text.isEmpty
                    ? (compact
                          ? const SizedBox.shrink()
                          : const Padding(
                              padding: EdgeInsets.only(right: 12),
                              child: _KeyHint('/'),
                            ))
                    : IconButton(
                        tooltip: '지우기',
                        icon: const Icon(Icons.close_rounded, size: 18),
                        onPressed: () {
                          controller.clear();
                          focusNode.requestFocus();
                        },
                      ),
              ),
              suffixIconConstraints: const BoxConstraints(
                minWidth: 24,
                minHeight: 24,
              ),
              contentPadding: const EdgeInsets.symmetric(
                horizontal: 12,
                vertical: 12,
              ),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(999),
                borderSide: BorderSide.none,
              ),
              focusedBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(999),
                borderSide: const BorderSide(color: AppColors.ink, width: 1.2),
              ),
            ),
          ),
        ),
        const SizedBox(width: 8),
        FilledButton(
          style: FilledButton.styleFrom(
            backgroundColor: AppColors.accent,
            foregroundColor: AppColors.ink,
            padding: EdgeInsets.symmetric(
              horizontal: compact ? 14 : 20,
              vertical: 14,
            ),
            textStyle: const TextStyle(
              fontFamily: 'Pretendard',
              fontWeight: FontWeight.w700,
              fontSize: 15,
            ),
          ),
          onPressed: () => onSubmit(controller.text),
          child: const Text('검색'),
        ),
      ],
    );
  }
}

class _KeyHint extends StatelessWidget {
  const _KeyHint(this.k);
  final String k;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 1),
    decoration: BoxDecoration(
      border: Border.all(color: AppColors.line),
      borderRadius: BorderRadius.circular(5),
      color: Colors.white,
    ),
    child: Text(k, style: const TextStyle(fontSize: 12, color: AppColors.sub)),
  );
}

class _SafeToggle extends StatelessWidget {
  const _SafeToggle({required this.safe, required this.onSafe});
  final bool safe;
  final void Function(bool) onSafe;

  @override
  Widget build(BuildContext context) {
    return FilterChip(
      label: const Text('순한 맛'),
      tooltip: '비속어가 들어간 짤 빼기',
      selected: safe,
      showCheckmark: true,
      visualDensity: VisualDensity.compact,
      onSelected: onSafe,
    );
  }
}
