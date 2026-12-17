"""Pretendard 가변 TTF에서 Regular(400)/Bold(700) 정적 서브셋을 만든다.

KS X 1001 한글 2350자 + 라틴/기호만 남겨 굵기당 약 480KB.
목록에 없는 한글(예: 똠, 뷁)은 Flutter 엔진이 Google Fonts의 Noto Sans KR로 대체해 그린다.

    curl -L -o PretendardVariable.ttf https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/packages/pretendard/dist/public/variable/PretendardVariable.ttf
    uv run --with fonttools python flutter_app/tool/make_font_subset.py PretendardVariable.ttf
"""
from __future__ import annotations

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

OUT = Path(__file__).resolve().parent.parent / "assets" / "fonts"
EXTRA = [*range(0x20, 0x7F), *range(0xA0, 0x100), 0x200B, 0x2060, *range(0x2010, 0x2028),
         *range(0x2030, 0x203B), *range(0x2190, 0x2194), *range(0x3000, 0x3040),
         *range(0x3131, 0x318F), *range(0xFF01, 0xFF5F), 0x25CF, 0x2605, 0x2606, 0x2661, 0x2665]


def ksx1001_hangul() -> list[int]:
    out = []
    for cp in range(0xAC00, 0xD7A4):
        try:
            if len(chr(cp).encode("euc-kr")) == 2:  # 조합형 8바이트 시퀀스 제외
                out.append(cp)
        except UnicodeEncodeError:
            pass
    return out


def main(src: str) -> None:
    unicodes = ksx1001_hangul() + EXTRA
    for name, weight in (("Regular", 400), ("Bold", 700)):
        font = TTFont(src)
        instancer.instantiateVariableFont(font, {"wght": weight}, inplace=True)
        opts = subset.Options()
        opts.layout_features = ["kern", "liga", "calt"]
        sub = subset.Subsetter(opts)
        sub.populate(unicodes=unicodes)
        sub.subset(font)
        dst = OUT / f"Pretendard-{name}.ttf"
        font.save(dst)
        print(dst, dst.stat().st_size)


if __name__ == "__main__":
    main(sys.argv[1])
