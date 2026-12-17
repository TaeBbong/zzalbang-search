"use client";

import Link from "next/link";
import { useState } from "react";
import { type Item, type ItemDetail, pageHref } from "@/lib/api";
import { absoluteUrl, copyImage, copyText, downloadItem } from "@/lib/actions";
import { Masonry } from "./Masonry";
import { useToast } from "./Toast";

/** 상세 내용. 모달과 /jjal/[id] 페이지가 함께 쓴다 */
export function DetailView({ detail, onOpenRelated }: { detail: ItemDetail; onOpenRelated: (item: Item) => void }) {
  const { item, related } = detail;
  const toast = useToast();
  const [videoFailed, setVideoFailed] = useState(false);
  const showVideo = item.mediaType === "video" && item.videoUrl && !videoFailed;

  const run = async (fn: () => Promise<void>, ok: string) => {
    try {
      await fn();
      toast(ok);
    } catch (err) {
      toast(err instanceof Error ? err.message : "실패했어요", "error");
    }
  };

  return (
    <div className="flex flex-col gap-8">
      <div className="grid gap-6 md:grid-cols-[minmax(0,1.3fr)_minmax(280px,1fr)]">
        <div className="flex items-center justify-center overflow-hidden rounded-2xl bg-neutral-100">
          {showVideo ? (
            <video
              src={item.videoUrl!}
              poster={item.imageUrl}
              autoPlay
              loop
              muted
              playsInline
              controls
              onError={() => setVideoFailed(true)}
              className="max-h-[70vh] w-full object-contain"
            />
          ) : (
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={item.imageUrl}
              alt={item.title}
              className="max-h-[70vh] w-full object-contain"
              style={item.width && item.height ? { aspectRatio: `${item.width} / ${item.height}` } : undefined}
            />
          )}
        </div>

        <div className="flex min-w-0 flex-col gap-4">
          <div>
            <h1 className="text-xl font-bold leading-snug break-keep">{item.title}</h1>
            <p className="mt-1 text-sm text-neutral-500">
              {[item.memeName && `밈: ${item.memeName}`, item.uploadDate, item.profanity && "비속어 포함"]
                .filter(Boolean)
                .join(" · ")}
            </p>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <button
              onClick={() => run(() => copyImage(item), "클립보드에 복사했어요. 에디터에 붙여넣으세요")}
              className="col-span-2 rounded-xl bg-accent px-4 py-3 text-[15px] font-bold text-neutral-900 hover:brightness-95"
            >
              이미지 복사
            </button>
            <button onClick={() => run(() => downloadItem(item), "다운로드했어요")} className="rounded-xl border border-neutral-300 px-4 py-2.5 text-sm font-semibold hover:bg-neutral-50">
              {item.mediaType === "video" && item.videoUrl ? "영상 저장" : "저장"}
            </button>
            <button
              onClick={() => run(() => copyText(absoluteUrl(item.imageUrl)), "이미지 주소를 복사했어요")}
              className="rounded-xl border border-neutral-300 px-4 py-2.5 text-sm font-semibold hover:bg-neutral-50"
            >
              주소 복사
            </button>
          </div>

          {item.mediaType === "video" && !showVideo && (
            <p className="rounded-xl bg-neutral-100 px-3 py-2 text-sm text-neutral-600">
              움짤 영상은 아직 준비 중이에요. 지금은 대표 이미지만 보여드려요.{" "}
              <a href={item.sourceUrl} target="_blank" rel="noreferrer" className="font-semibold text-neutral-900 underline underline-offset-2">
                원본에서 움짤 보기
              </a>
            </p>
          )}

          {item.situations.length > 0 && (
            <section>
              <h2 className="mb-1.5 text-xs font-bold text-neutral-400">이럴 때 쓰세요</h2>
              <ul className="flex flex-col gap-1">
                {item.situations.map((s) => (
                  <li key={s} className="flex gap-2 text-[15px] leading-snug text-neutral-800">
                    <span aria-hidden className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />
                    {s}
                  </li>
                ))}
              </ul>
              {item.emotions.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {item.emotions.map((e) => (
                    <Link key={e} href={pageHref({ q: e })} className="rounded-md bg-amber-50 px-2 py-0.5 text-[13px] font-medium text-amber-800 hover:bg-accent hover:text-neutral-900">
                      {e}
                    </Link>
                  ))}
                </div>
              )}
            </section>
          )}
          {item.summary && (
            <section>
              <h2 className="mb-1 text-xs font-bold text-neutral-400">어떤 짤인가요</h2>
              <p className="text-[15px] leading-relaxed text-neutral-800">{item.summary}</p>
            </section>
          )}
          {item.textInImage && (
            <section>
              <h2 className="mb-1 text-xs font-bold text-neutral-400">짤 속 글자</h2>
              <p className="whitespace-pre-line rounded-lg bg-neutral-50 px-3 py-2 text-sm text-neutral-700">{item.textInImage}</p>
            </section>
          )}
          {item.tags.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {item.tags.map((t) => (
                <Link key={t} href={pageHref({ q: t })} className="rounded-full bg-neutral-100 px-2.5 py-1 text-[13px] text-neutral-700 hover:bg-accent">
                  #{t}
                </Link>
              ))}
            </div>
          )}
          <div className="mt-auto flex gap-3 text-sm text-neutral-500">
            <a href={item.sourceUrl} target="_blank" rel="noreferrer" className="hover:text-neutral-900 hover:underline">
              원본 보기 ↗
            </a>
            <Link href={`/jjal/${item.id}`} className="hover:text-neutral-900 hover:underline">
              공유용 페이지
            </Link>
          </div>
        </div>
      </div>

      {related.length > 0 && (
        <section>
          <h2 className="mb-3 text-base font-bold">비슷한 짤</h2>
          <Masonry items={related} onOpen={onOpenRelated} maxColumns={5} />
        </section>
      )}
    </div>
  );
}
