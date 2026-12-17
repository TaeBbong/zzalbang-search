import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { getItem } from "@/lib/api";
import { DetailPage } from "./DetailPage";

// 공유용 상세 페이지. 서버에서 그려 검색엔진·메신저 미리보기(og:image)에 잡힌다
export async function generateMetadata({ params }: PageProps<"/jjal/[id]">): Promise<Metadata> {
  const { id } = await params;
  const detail = await getItem(Number(id)).catch(() => null);
  if (!detail) return { title: "짤을 찾을 수 없어요 · 짤찾기" };
  const { item } = detail;
  const description = item.summary ?? item.tags.map((t) => `#${t}`).join(" ");
  return {
    title: `${item.title} · 짤찾기`,
    description,
    openGraph: { title: item.title, description, images: [{ url: item.imageUrl, width: item.width ?? undefined, height: item.height ?? undefined }] },
    twitter: { card: "summary_large_image" },
  };
}

export default function Page({ params }: PageProps<"/jjal/[id]">) {
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 pb-16 pt-6 sm:px-6">
      <Suspense fallback={<div className="h-[60vh] animate-pulse rounded-2xl bg-neutral-200/70" />}>
        <Content params={params} />
      </Suspense>
    </main>
  );
}

async function Content({ params }: { params: PageProps<"/jjal/[id]">["params"] }) {
  const id = Number((await params).id);
  if (!Number.isInteger(id)) notFound();
  const detail = await getItem(id);
  if (!detail) notFound();
  return <DetailPage detail={detail} />;
}
