import type { NextConfig } from "next";

// 검색 API(FastAPI) 주소. 브라우저는 같은 출처의 /api, /media로 요청하고 Next가 프록시한다.
// 같은 출처여야 이미지를 캔버스로 PNG 변환해 클립보드에 복사할 수 있다.
const API_ORIGIN = process.env.API_ORIGIN ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  rewrites() {
    return [
      { source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` },
      { source: "/media/:path*", destination: `${API_ORIGIN}/media/:path*` },
    ];
  },
};

export default nextConfig;
