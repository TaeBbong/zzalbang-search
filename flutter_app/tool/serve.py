"""Flutter 웹 빌드용 정적 서버(SPA fallback).

path URL strategy(`/jjal/123`) 딥링크를 새로고침해도 index.html을 돌려준다.

    uv run python flutter_app/tool/serve.py 3100 flutter_app/build/web
"""
from __future__ import annotations

import gzip
import http.server
import io
import os
import sys
from functools import partial

MIME = {
    ".wasm": "application/wasm",
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".json": "application/json",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".webp": "image/webp",
}


COMPRESSIBLE = {".js", ".mjs", ".wasm", ".json", ".html", ".ttf", ".otf", ".css", ".bin", ".symbols"}
_gz_cache: dict[tuple[str, float], bytes] = {}


class SpaHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **MIME}

    def send_head(self):  # noqa: D401
        path = self.translate_path(self.path)
        if not os.path.exists(path):
            # 확장자 없는 경로(/jjal/123 등)는 앱 라우트로 보고 index.html
            last = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            if "." not in last:
                self.path = "/index.html"
                path = self.translate_path(self.path)
        ext = os.path.splitext(path)[1].lower()
        if (
            ext in COMPRESSIBLE
            and os.path.isfile(path)
            and "gzip" in self.headers.get("Accept-Encoding", "")
        ):
            # 실제 배포(CDN/nginx)처럼 gzip으로 보낸다. 측정값이 비압축 전송에 끌려가지 않게.
            key = (path, os.path.getmtime(path))
            body = _gz_cache.get(key)
            if body is None:
                with open(path, "rb") as f:
                    body = gzip.compress(f.read(), 6)
                _gz_cache[key] = body
            self.send_response(200)
            self.send_header("Content-Type", self.guess_type(path))
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return io.BytesIO(body)
        return super().send_head()

    def end_headers(self):
        p = self.path.split("?", 1)[0]
        if p.endswith("/") or p.endswith(".html") or p.endswith("flutter_bootstrap.js") or p.endswith("version.json"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, fmt, *args):  # 조용히
        pass


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3100
    root = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), "..", "build", "web")
    handler = partial(SpaHandler, directory=os.path.abspath(root))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"serving {os.path.abspath(root)} on http://localhost:{port}", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
