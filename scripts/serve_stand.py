"""Serve the stand assets (Spine) over HTTP with CORS, so the browser can load them.

Run by the launcher. Root: app/corpus/stand. Port: 8765.
"""

import http.server
import mimetypes
import os
import re
import socketserver
import sys
from functools import partial
from pathlib import Path

# 发布包可能将脚本放在根目录或 scripts 下。素材位置也可以由启动器传入。
directory = Path(__file__).resolve().parent
package = directory.parent if directory.name == "scripts" else directory
ROOT = Path(os.environ.get("EIDOLON_STAND_ROOT") or package / "app" / "corpus" / "stand")
PORT = 8765
VERSIONED = re.compile(r"^/v/[0-9a-f]{64}(?=/spine/)")

mimetypes.add_type("application/json", ".json")
mimetypes.add_type("application/octet-stream", ".atlas")
mimetypes.add_type("application/octet-stream", ".bin")


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        # The browser asks for /spine/... and /outfits/... at the same level, but the
        # downloaded assets live under source/assets, so rewrite the spine prefix.
        clean = VERSIONED.sub("", path.split("?", 1)[0].split("#", 1)[0])
        if clean.startswith("/spine/"):
            path = "/source/assets" + clean
        return super().translate_path(path)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        path = self.path.split("?")[0]
        if path.startswith(("/outfits/", "/spine/")):
            self.send_header("Cache-Control", "no-cache")
        else:
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        super().end_headers()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.end_headers()

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    if not ROOT.exists():
        print(f"missing {ROOT}", file=sys.stderr)
        raise SystemExit(1)
    handler = partial(Handler, directory=str(ROOT))
    with Server(("127.0.0.1", PORT), handler) as httpd:
        print(f"serving {ROOT} at http://127.0.0.1:{PORT}", file=sys.stderr, flush=True)
        httpd.serve_forever()
