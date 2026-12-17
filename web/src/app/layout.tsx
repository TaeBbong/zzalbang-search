import type { Metadata } from "next";
import { Suspense } from "react";
import { Header, HeaderFallback } from "@/components/Header";
import { ToastProvider } from "@/components/Toast";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.SITE_URL ?? "http://localhost:3000"),
  title: "짤찾기 · 상황을 말하면 딱 맞는 짤",
  description: "블로그·카드뉴스·영상에 쓸 짤을 상황 설명으로 찾고 바로 복사하세요.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ko" className="h-full antialiased">
      <head>
        <link
          rel="stylesheet"
          href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css"
        />
      </head>
      <body className="flex min-h-full flex-col">
        <ToastProvider>
          <Suspense fallback={<HeaderFallback />}>
            <Header />
          </Suspense>
          {children}
        </ToastProvider>
      </body>
    </html>
  );
}
