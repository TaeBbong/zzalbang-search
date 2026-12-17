"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { type SearchParams, pageHref, parseSearchParams } from "@/lib/api";

// 움짤(mp4)은 서비스 범위에서 빠져 형식 필터는 두지 않는다(API의 media 파라미터는 호환용으로 유지)

export function Header() {
  const router = useRouter();
  const params = parseSearchParams(useSearchParams());
  return <HeaderBar key={params.q} params={params} onNavigate={(p) => router.push(pageHref(p))} />;
}

/** useSearchParams 없이 그리는 정적 버전(프리렌더 셸과 Suspense 대체 화면) */
export function HeaderFallback() {
  return <HeaderBar params={{ q: "", media: "all", safe: false }} onNavigate={() => {}} />;
}

function HeaderBar({ params, onNavigate }: { params: SearchParams; onNavigate: (p: SearchParams) => void }) {
  const [text, setText] = useState(params.q);
  const inputRef = useRef<HTMLInputElement>(null);

  // "/" 키로 검색창 포커스
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.key === "/" && !["INPUT", "TEXTAREA"].includes(el.tagName) && !el.isContentEditable) {
        e.preventDefault();
        inputRef.current?.focus();
        inputRef.current?.select();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <header className="sticky top-0 z-40 border-b border-neutral-200/80 bg-white/90 backdrop-blur">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 sm:px-6">
        <Link href="/" className="flex shrink-0 items-center gap-1.5 text-xl font-extrabold tracking-tight">
          <span className="grid h-8 w-8 place-items-center rounded-lg bg-accent text-base">짤</span>
          짤찾기
        </Link>

        <form
          role="search"
          className="order-3 flex w-full min-w-0 sm:order-none sm:w-auto sm:flex-1"
          onSubmit={(e) => {
            e.preventDefault();
            inputRef.current?.blur();
            onNavigate({ ...params, q: text.trim() });
          }}
        >
          <div className="flex w-full items-center rounded-full border border-neutral-300 bg-white pl-4 transition focus-within:border-neutral-900 focus-within:ring-2 focus-within:ring-accent">
            <svg aria-hidden viewBox="0 0 24 24" className="h-5 w-5 shrink-0 text-neutral-400" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="11" cy="11" r="7" />
              <path d="m20 20-3.5-3.5" />
            </svg>
            <input
              ref={inputRef}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="어떤 상황에 쓸 짤인가요? 예: 월요일 아침 출근하기 싫을 때"
              aria-label="짤 검색"
              enterKeyHint="search"
              className="min-w-0 flex-1 bg-transparent px-3 py-2.5 text-[15px] outline-none placeholder:text-neutral-400"
            />
            {text && (
              <button
                type="button"
                aria-label="검색어 지우기"
                onClick={() => {
                  setText("");
                  inputRef.current?.focus();
                }}
                className="mr-1 grid h-7 w-7 place-items-center rounded-full text-neutral-400 hover:bg-neutral-100 hover:text-neutral-700"
              >
                ✕
              </button>
            )}
            <button type="submit" className="m-1 shrink-0 rounded-full bg-accent px-4 py-1.5 text-sm font-bold text-neutral-900 hover:brightness-95">
              찾기
            </button>
          </div>
        </form>

        <div className="ml-auto flex items-center gap-2 sm:ml-0">
          <label className="flex cursor-pointer select-none items-center gap-1.5 text-sm text-neutral-600" title="욕설·비속어가 들어간 짤을 빼고 보여줘요">
            <input
              type="checkbox"
              checked={params.safe}
              onChange={(e) => onNavigate({ ...params, q: text.trim(), safe: e.target.checked })}
              className="peer sr-only"
            />
            <span className="relative h-5 w-9 rounded-full bg-neutral-300 transition peer-checked:bg-neutral-900 peer-focus-visible:ring-2 peer-focus-visible:ring-accent after:absolute after:left-0.5 after:top-0.5 after:h-4 after:w-4 after:rounded-full after:bg-white after:transition peer-checked:after:translate-x-4" />
            순한 맛
          </label>
        </div>
      </div>
    </header>
  );
}
