import Link from "next/link";
import { Suspense } from "react";
import { EXAMPLE_QUERIES, type SearchResponse, pageHref, parseSearchParams, search, searchQuery } from "@/lib/api";
import { GridSkeleton } from "@/components/Masonry";
import { ResultsClient } from "@/components/ResultsClient";

export default function Home({ searchParams }: PageProps<"/">) {
  return (
    <main className="mx-auto w-full max-w-[1600px] flex-1 px-3 pb-16 pt-5 sm:px-6">
      <Suspense fallback={<GridSkeleton />}>
        <Results searchParams={searchParams} />
      </Suspense>
    </main>
  );
}

async function Results({ searchParams }: { searchParams: PageProps<"/">["searchParams"] }) {
  const params = parseSearchParams(await searchParams);
  let data: SearchResponse;
  try {
    data = await search(params);
  } catch {
    return (
      <Notice title="검색 서버에 연결하지 못했어요" body="잠시 뒤 다시 시도해 주세요.">
        <Link href={pageHref(params)} className="font-semibold underline">새로고침</Link>
      </Notice>
    );
  }

  return (
    <>
      {params.q ? (
        <h1 className="mb-4 text-[15px] text-neutral-600">
          <span className="font-bold text-neutral-900">‘{params.q}’</span> 검색 결과 {data.total.toLocaleString()}개
        </h1>
      ) : (
        <Intro />
      )}
      {data.items.length === 0 ? (
        <Notice title="딱 맞는 짤을 못 찾았어요" body="다른 말로 상황을 설명해 보세요.">
          <ExampleChips />
        </Notice>
      ) : (
        <ResultsClient key={searchQuery(params)} initial={data} params={params} />
      )}
    </>
  );
}

function Intro() {
  return (
    <section className="mb-6 mt-2">
      <h1 className="text-2xl font-extrabold tracking-tight sm:text-3xl">상황을 말하면, 딱 맞는 짤을 찾아드려요</h1>
      <p className="mt-1.5 text-neutral-500">블로그·카드뉴스·영상에 바로 붙여 쓰세요. 이미지 복사 한 번이면 끝.</p>
      <div className="mt-4">
        <ExampleChips />
      </div>
      <h2 className="mb-3 mt-8 text-base font-bold">새로 들어온 짤</h2>
    </section>
  );
}

function ExampleChips() {
  return (
    <div className="flex flex-wrap justify-center gap-2 sm:justify-start">
      {EXAMPLE_QUERIES.map((q) => (
        <Link key={q} href={pageHref({ q })} className="rounded-full border border-neutral-300 bg-white px-3.5 py-1.5 text-sm hover:border-neutral-900 hover:bg-accent">
          {q}
        </Link>
      ))}
    </div>
  );
}

function Notice({ title, body, children }: { title: string; body: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-3 py-24 text-center">
      <p className="text-lg font-bold">{title}</p>
      <p className="text-neutral-500">{body}</p>
      {children}
    </div>
  );
}
