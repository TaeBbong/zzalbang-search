// 검색 API 타입과 호출 함수. 서버 컴포넌트는 API에 직접, 브라우저는 같은 출처 프록시로 요청한다.

export type MediaFilter = "all" | "image" | "video";

export interface Item {
  id: number;
  title: string;
  tags: string[];
  summary: string | null;
  textInImage: string | null;
  mediaType: "image" | "video";
  imageUrl: string;
  videoUrl: string | null;
  sourceUrl: string;
  uploadDate: string | null;
  profanity: boolean;
  width: number | null;
  height: number | null;
  situations: string[];
  emotions: string[];
  memeName: string | null;
}

export interface SearchResponse {
  query: string;
  total: number;
  offset: number;
  items: Item[];
}

export interface ItemDetail {
  item: Item;
  related: Item[];
}

export interface SearchParams {
  q: string;
  media: MediaFilter;
  safe: boolean;
}

export const PAGE_SIZE = 40;

const SERVER_API = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";

function base(): string {
  return typeof window === "undefined" ? SERVER_API : "";
}

export function searchQuery(p: SearchParams, offset = 0, limit = PAGE_SIZE): string {
  const qs = new URLSearchParams({ q: p.q, offset: String(offset), limit: String(limit), media: p.media });
  if (p.safe) qs.set("safe", "true");
  return qs.toString();
}

export async function search(p: SearchParams, offset = 0, signal?: AbortSignal): Promise<SearchResponse> {
  const res = await fetch(`${base()}/api/search?${searchQuery(p, offset)}`, { signal });
  if (!res.ok) throw new Error(`검색 실패 (${res.status})`);
  return res.json();
}

export async function getItem(id: number, signal?: AbortSignal): Promise<ItemDetail | null> {
  const res = await fetch(`${base()}/api/items/${id}`, { signal });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`불러오기 실패 (${res.status})`);
  return res.json();
}

/** 페이지 주소의 검색 파라미터 → API 파라미터 */
export function parseSearchParams(sp: Record<string, string | string[] | undefined> | URLSearchParams): SearchParams {
  const get = (k: string) => (sp instanceof URLSearchParams ? sp.get(k) : [sp[k]].flat()[0]) ?? "";
  const media = get("media");
  return {
    q: get("q").trim(),
    media: media === "image" || media === "video" ? media : "all",
    safe: get("safe") === "1",
  };
}

/** API 파라미터 → 페이지 주소 */
export function pageHref(p: Partial<SearchParams>): string {
  const qs = new URLSearchParams();
  if (p.q) qs.set("q", p.q);
  if (p.media && p.media !== "all") qs.set("media", p.media);
  if (p.safe) qs.set("safe", "1");
  const s = qs.toString();
  return s ? `/?${s}` : "/";
}

export const EXAMPLE_QUERIES = ["퇴근하고 싶을 때", "어이없음", "칭찬", "당황", "분노", "월요일", "배고픔", "축하"];
