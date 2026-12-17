// 짤 복사·다운로드 동작(브라우저 전용). 이미지는 같은 출처(/media 프록시)에서 받아야 캔버스 변환이 막히지 않는다.
import type { Item } from "./api";

async function toPng(blob: Blob): Promise<Blob> {
  if (blob.type === "image/png") return blob;
  const bitmap = await createImageBitmap(blob); // webp·jpeg, 움짤 포스터. gif는 첫 프레임
  const canvas = document.createElement("canvas");
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0);
  bitmap.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("PNG 변환 실패"))), "image/png"),
  );
}

/** 클립보드에 이미지(PNG)를 넣는다. 블로그 에디터에 바로 붙여넣기용 */
export async function copyImage(item: Item): Promise<void> {
  if (!navigator.clipboard?.write || typeof ClipboardItem === "undefined") {
    throw new Error("이 브라우저는 이미지 복사를 지원하지 않아요");
  }
  // Safari는 사용자 동작 직후 동기적으로 ClipboardItem을 만들어야 하므로 Promise를 그대로 넘긴다
  const png = fetch(item.imageUrl)
    .then((r) => {
      if (!r.ok) throw new Error("이미지를 불러오지 못했어요");
      return r.blob();
    })
    .then(toPng);
  await navigator.clipboard.write([new ClipboardItem({ "image/png": png })]);
}

function safeFileName(title: string): string {
  return title.replace(/[\\/:*?"<>|]/g, "").replace(/\s+/g, "_").slice(0, 60) || "jjal";
}

/** 파일로 저장. 움짤은 받아둔 영상이 있으면 mp4, 없으면 포스터 이미지 */
export async function downloadItem(item: Item): Promise<void> {
  const url = item.mediaType === "video" && item.videoUrl ? item.videoUrl : item.imageUrl;
  const res = await fetch(url);
  if (!res.ok) throw new Error("파일을 불러오지 못했어요");
  const blob = await res.blob();
  const ext = url.split(".").pop()?.split("?")[0] ?? "jpg";
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${safeFileName(item.title)}.${ext}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export function absoluteUrl(path: string): string {
  return new URL(path, window.location.origin).toString();
}

export async function copyText(text: string): Promise<void> {
  await navigator.clipboard.writeText(text);
}
