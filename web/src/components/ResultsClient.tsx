"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { type Item, type SearchParams, type SearchResponse, search } from "@/lib/api";
import { DetailModal } from "./DetailModal";
import { GridSkeleton, Masonry } from "./Masonry";

/** 서버가 그린 첫 페이지를 이어받아 무한 스크롤과 상세 모달(?id=)을 담당한다 */
export function ResultsClient({ initial, params }: { initial: SearchResponse; params: SearchParams }) {
  const [items, setItems] = useState(initial.items);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const hasMore = items.length < initial.total;

  const loadMore = useCallback(async () => {
    if (loading || !hasMore) return;
    setLoading(true);
    setError(null);
    try {
      const page = await search(params, items.length);
      setItems((prev) => {
        const seen = new Set(prev.map((i) => i.id));
        return [...prev, ...page.items.filter((i) => !seen.has(i.id))];
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "불러오지 못했어요");
    } finally {
      setLoading(false);
    }
  }, [loading, hasMore, params, items.length]);

  useEffect(() => {
    const el = sentinel.current;
    if (!el || error) return;
    const io = new IntersectionObserver(([e]) => e.isIntersecting && loadMore(), { rootMargin: "1200px 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, [loadMore, error]);

  // 상세 모달: 주소의 ?id= 를 따른다(새로고침·공유해도 열린 상태 유지)
  const sp = useSearchParams();
  const openId = Number(sp.get("id")) || null;
  const pushed = useRef(false);

  const urlWithId = (id: number | null) => {
    const next = new URLSearchParams(window.location.search);
    if (id == null) next.delete("id");
    else next.set("id", String(id));
    const s = next.toString();
    return s ? `?${s}` : window.location.pathname;
  };
  const open = (item: Item) => {
    if (openId) {
      window.history.replaceState(null, "", urlWithId(item.id)); // 모달 안에서 비슷한 짤로 이동
    } else {
      window.history.pushState(null, "", urlWithId(item.id));
      pushed.current = true;
    }
  };
  const close = useCallback(() => {
    if (pushed.current) {
      pushed.current = false;
      window.history.back();
    } else {
      window.history.replaceState(null, "", urlWithId(null));
    }
  }, []);

  return (
    <>
      <Masonry items={items} onOpen={open} />
      <div ref={sentinel} className="h-px" />
      {loading && (
        <div className="mt-3">
          <GridSkeleton count={6} />
        </div>
      )}
      {error && (
        <div className="py-8 text-center text-sm text-neutral-500">
          {error}{" "}
          <button onClick={() => { setError(null); loadMore(); }} className="font-semibold text-neutral-900 underline">
            다시 시도
          </button>
        </div>
      )}
      {!hasMore && items.length > 0 && <p className="py-10 text-center text-sm text-neutral-400">여기까지예요</p>}
      {openId && <DetailModal id={openId} onClose={close} onOpen={open} />}
    </>
  );
}
