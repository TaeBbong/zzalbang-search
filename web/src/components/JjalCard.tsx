"use client";

import type { Item } from "@/lib/api";
import { copyImage, downloadItem } from "@/lib/actions";
import { useToast } from "./Toast";

export function JjalCard({ item, onOpen, eager = false }: { item: Item; onOpen: (item: Item) => void; eager?: boolean }) {
  const toast = useToast();
  const ratio = item.width && item.height ? `${item.width} / ${item.height}` : "1 / 1";

  const run = (fn: () => Promise<void>, ok: string) => async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await fn();
      toast(ok);
    } catch (err) {
      toast(err instanceof Error ? err.message : "실패했어요", "error");
    }
  };

  return (
    <div className="group relative overflow-hidden rounded-xl bg-neutral-200/70">
      <button
        type="button"
        onClick={() => onOpen(item)}
        className="block w-full cursor-zoom-in focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-accent focus-visible:ring-inset"
        aria-label={item.title}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- 원본 비율 그대로, 최적화 불필요 */}
        <img
          src={item.imageUrl}
          alt={item.title}
          loading={eager ? "eager" : "lazy"}
          fetchPriority={eager ? "high" : "auto"}
          decoding="async"
          className="block h-auto w-full"
          style={{ aspectRatio: ratio }}
        />
      </button>
      {item.mediaType === "video" && (
        <span className="pointer-events-none absolute left-2 top-2 rounded-md bg-black/65 px-1.5 py-0.5 text-[11px] font-bold text-white">
          움짤
        </span>
      )}
      {/* 데스크톱 hover 오버레이 */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 hidden translate-y-1 bg-gradient-to-t from-black/75 via-black/35 to-transparent p-2.5 pt-8 opacity-0 transition group-hover:translate-y-0 group-hover:opacity-100 [@media(hover:hover)]:block">
        <p className="line-clamp-2 text-[13px] font-semibold leading-snug text-white">{item.title}</p>
        <div className="pointer-events-auto mt-2 flex gap-1.5">
          <button onClick={run(() => copyImage(item), "클립보드에 복사했어요")} className="rounded-md bg-white/95 px-2.5 py-1 text-xs font-bold text-neutral-900 hover:bg-accent">
            복사
          </button>
          <button onClick={run(() => downloadItem(item), "다운로드했어요")} className="rounded-md bg-white/25 px-2.5 py-1 text-xs font-bold text-white hover:bg-white/40">
            저장
          </button>
        </div>
      </div>
    </div>
  );
}
