"use client";

import { useEffect, useRef, useState } from "react";
import { type Item, type ItemDetail, getItem } from "@/lib/api";
import { DetailView } from "./DetailView";

type State = { id: number; detail: ItemDetail | null; error: string | null };

/** ?id= 로 여는 상세 모달. 목록 위에 겹쳐 띄워 스크롤 위치를 유지한다 */
export function DetailModal({ id, onClose, onOpen }: { id: number; onClose: () => void; onOpen: (item: Item) => void }) {
  const [state, setState] = useState<State>({ id, detail: null, error: null });
  const panelRef = useRef<HTMLDivElement>(null);
  const current = state.id === id ? state : { id, detail: null, error: null };

  useEffect(() => {
    const ctrl = new AbortController();
    getItem(id, ctrl.signal)
      .then((detail) => setState({ id, detail, error: detail ? null : "짤을 찾을 수 없어요" }))
      .catch((e) => {
        if (!ctrl.signal.aborted) setState({ id, detail: null, error: e instanceof Error ? e.message : "불러오지 못했어요" });
      });
    panelRef.current?.scrollTo({ top: 0 });
    return () => ctrl.abort();
  }, [id]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = prev;
    };
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/55 sm:items-center sm:p-6" onClick={onClose} role="dialog" aria-modal="true">
      <div
        ref={panelRef}
        onClick={(e) => e.stopPropagation()}
        className="animate-pop relative max-h-[92vh] w-full max-w-6xl overflow-y-auto rounded-t-3xl bg-white p-4 shadow-2xl sm:rounded-3xl sm:p-6"
      >
        {/* 높이 0인 sticky 줄에 버튼을 띄워 본문 폭을 차지하지 않게 한다 */}
        <div className="sticky top-0 z-10 flex h-0 justify-end">
          <button
            onClick={onClose}
            aria-label="닫기"
            className="-mr-1 -mt-1 grid h-9 w-9 place-items-center rounded-full bg-white/90 text-lg text-neutral-500 shadow-md hover:bg-neutral-100 hover:text-neutral-900"
          >
            ✕
          </button>
        </div>
        {current.detail ? (
          <DetailView key={current.detail.item.id} detail={current.detail} onOpenRelated={onOpen} />
        ) : current.error ? (
          <p className="py-20 text-center text-neutral-500">{current.error}</p>
        ) : (
          <div className="grid gap-6 md:grid-cols-[1.3fr_1fr]" aria-busy>
            <div className="h-[50vh] animate-pulse rounded-2xl bg-neutral-200/70" />
            <div className="flex flex-col gap-3">
              <div className="h-7 w-3/4 animate-pulse rounded bg-neutral-200/70" />
              <div className="h-12 animate-pulse rounded-xl bg-neutral-200/70" />
              <div className="h-24 animate-pulse rounded bg-neutral-200/70" />
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
