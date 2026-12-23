#!/usr/bin/env python3
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""Serves the live SPIFFE JWKS bundle from SPIRE Server over HTTP for Keycloak."""

from http.server import BaseHTTPRequestHandler, HTTPServer
import subprocess


class BundleHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in ("/", "/bundle", "/bundle.json", "/healthz"):
            self.send_response(404)
            self.end_headers()
            return
        if self.path == "/healthz":
            body = b'{"status":"ok"}\n'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            out = subprocess.check_output(
                ["spire-server", "bundle", "show", "-format", "spiffe"],
                timeout=5,
            )
        except Exception as exc:
            msg = str(exc).encode()
            self.send_response(503)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, fmt: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8085), BundleHandler).serve_forever()
