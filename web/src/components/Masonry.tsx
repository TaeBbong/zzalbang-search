"use client";

import { useEffect, useRef, useState } from "react";
import type { Item } from "@/lib/api";
import { JjalCard } from "./JjalCard";

function columnsFor(width: number): number {
  if (width < 640) return 2;
  if (width < 900) return 3;
  if (width < 1200) return 4;
  if (width < 1500) return 5;
  return 6;
}

/** 이미지 비율(width/height)로 가장 짧은 열에 차례로 쌓는 메이슨리. 순서가 위→아래, 왼→오른쪽으로 자연스럽다 */
export function Masonry({ items, onOpen, maxColumns }: { items: Item[]; onOpen: (item: Item) => void; maxColumns?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [cols, setCols] = useState(0);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setCols(columnsFor(entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const n = Math.min(cols || 4, maxColumns ?? 6);
  const columns: { item: Item; index: number }[][] = Array.from({ length: n }, () => []);
  const heights = new Array(n).fill(0);
  items.forEach((item, index) => {
    const ratio = item.width && item.height ? item.height / item.width : 1;
    const i = heights.indexOf(Math.min(...heights));
    columns[i].push({ item, index });
    heights[i] += ratio + 0.08; // 카드 간격 몫
  });

  return (
    <div ref={ref} className="flex items-start gap-2 sm:gap-3" style={{ visibility: cols ? "visible" : "hidden" }}>
      {columns.map((col, i) => (
        <div key={i} className="flex min-w-0 flex-1 flex-col gap-2 sm:gap-3">
          {col.map(({ item, index }) => (
            <JjalCard key={item.id} item={item} onOpen={onOpen} eager={index < 12} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function GridSkeleton({ count = 18 }: { count?: number }) {
  const heights = [180, 240, 150, 210, 260, 170];
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-3 md:grid-cols-4 lg:grid-cols-5 2xl:grid-cols-6" aria-hidden>
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="animate-pulse rounded-xl bg-neutral-200/70" style={{ height: heights[i % heights.length] }} />
      ))}
    </div>
  );
}
