#!/usr/bin/env python3
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""Web UI server: serves the jwt.io-style interface and proxies /api/* to demo-api."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

DEMO_API_URL = os.environ.get("DEMO_API_URL", "http://demo-api:8001").rstrip("/")
KEYCLOAK_PUBLIC_URL = os.environ.get("KEYCLOAK_PUBLIC_URL", "http://127.0.0.1:18080").rstrip("/")
KEYCLOAK_REALM = os.environ.get("KEYCLOAK_REALM", "permguard-demo")
PORT = int(os.environ.get("PORT", "8000"))
UI_DIR = Path(__file__).resolve().parent / "ui"


class UiHandler(BaseHTTPRequestHandler):
    def _send(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _proxy(self, method: str) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length > 0 else None
        req = urllib.request.Request(f"{DEMO_API_URL}{self.path}", data=body, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                self._send(resp.status, "application/json", resp.read())
        except urllib.error.HTTPError as err:
            self._send(err.code, "application/json", err.read())
        except Exception as exc:
            self._send(502, "application/json", json.dumps({"error": str(exc)}).encode("utf-8"))

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._send(200, "application/json", b'{"status":"ok"}\n')
            return
        if self.path == "/api/meta":
            meta = {
                "keycloak_console_url": f"{KEYCLOAK_PUBLIC_URL}/admin/master/console/#/{KEYCLOAK_REALM}",
                "keycloak_realm": KEYCLOAK_REALM,
            }
            self._send(200, "application/json", json.dumps(meta).encode("utf-8"))
            return
        if self.path.startswith("/api/"):
            self._proxy("GET")
            return
        if self.path in ("/", "/index.html"):
            self._send(200, "text/html; charset=utf-8", (UI_DIR / "index.html").read_bytes())
            return
        if self.path in ("/i18n/en.json", "/i18n/it.json", "/i18n/es.json", "/i18n/fr.json"):
            lang_file = UI_DIR / self.path.lstrip("/")
            if lang_file.is_file():
                self._send(200, "application/json; charset=utf-8", lang_file.read_bytes())
                return
        self._send(404, "text/plain", b"Not found\n")

    def do_POST(self) -> None:
        if self.path.startswith("/api/"):
            self._proxy("POST")
            return
        self._send(404, "text/plain", b"Not found\n")

    def log_message(self, fmt: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    print(f"web-ui listening on :{PORT} (api={DEMO_API_URL})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), UiHandler).serve_forever()
