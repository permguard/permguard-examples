# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""The shop BFF (backend for frontend): it serves the web UI, and calls the orders API for it.

A browser is not a workload and cannot hold a SPIFFE identity, so the UI talks to this server. For
each call it first asks Permguard, in its own ledger `shop-bff`, whether the user may use the shop
at all; on a permit it forwards the call to the orders API over mutual TLS, presenting its own SVID,
and the API asks its own ledger the finer question. The UI gets both exchanges back. It checks the API's
SPIFFE ID before sending anything: a server that is not the orders API is never sent the token.

    GET  /                       the UI
    GET  /bff/identity           this workload's SPIFFE ID
    POST /bff/call               a call to the orders API: {method, path, token, engine}; answers
                                 {status, body, error?, bff, api}, where `bff` and `api` are each
                                 service's exchange with Permguard (`api` is null when the BFF
                                 refused, or the API did not answer)
    GET  /bff/decision-logs      what the decision pipeline has seen, for the UI's second page
    GET  /bff/policies           the policies of both ledgers, as published, by language
"""

from __future__ import annotations

import http.client
import json
import logging
import mimetypes
import os
import signal
import ssl
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from permguard_client import PROFILES, TOKEN_NOTE, TRANSPORT, ask, claims_of, question, route_of, wait_until_served
from spiffe_tls import Workload, peer_spiffe_id

log = logging.getLogger("shop-bff")

PORT = int(os.environ.get("PORT", "8000"))
API_HOST = os.environ.get("ORDERS_API_HOST", "orders-api")
API_PORT = int(os.environ.get("ORDERS_API_PORT", "8443"))
API_SPIFFE_ID = os.environ.get("ORDERS_API_SPIFFE_ID", "spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/orders-api")
PIPELINE_URL = os.environ.get("PIPELINE_URL", "http://decision-pipeline:8080")
LEDGER = os.environ.get("PERMGUARD_LEDGER", "shop-bff")
# The policies `permguard-setup` published, mounted read-only, for the UI to show beside a decision.
POLICIES = Path(os.environ.get("POLICIES_DIR", "/opt/policies"))
LEDGERS = ("shop-bff", "orders-api")
LANGUAGES = {"cedar": ("cedar", "//"), "rego": ("rego", "#")}


def without_licence(text: str, comment: str) -> str:
    """The policy without its file's licence header: it stays in the file, the UI does not need it."""
    lines = text.splitlines()
    while lines and lines[0].startswith(comment) and ("Copyright" in lines[0] or "SPDX-License-Identifier" in lines[0]):
        lines.pop(0)
    while lines and lines[0].strip() == comment:
        lines.pop(0)
    return "\n".join(lines).strip("\n") + "\n"


def policies() -> dict:
    """Each ledger's policy files, joined per language, each file under a comment naming it."""
    found = {}
    for ledger in LEDGERS:
        found[ledger] = {}
        for language, (suffix, comment) in LANGUAGES.items():
            files = sorted((POLICIES / ledger / language).glob(f"*.{suffix}"))
            found[ledger][language] = "\n".join(
                f"{comment} ── {language}/{path.name} ──\n{without_licence(path.read_text(), comment)}" for path in files
            )
    return found
UI = Path(__file__).with_name("ui")

METHODS = {"GET", "POST", "DELETE"}
ENGINES = {"cedar", "rego", "both"}


def call_api(context: ssl.SSLContext, method: str, path: str, token: str, engine: str) -> dict:
    """One call to the orders API, over mutual TLS."""
    connection = http.client.HTTPSConnection(API_HOST, API_PORT, context=context, timeout=10)
    started = time.perf_counter()
    try:
        connection.connect()
        server = peer_spiffe_id(connection.sock)
        if server != API_SPIFFE_ID:
            return {"status": 502, "error": f"the server presented {server}, not {API_SPIFFE_ID}"}
        headers = {"X-Policy-Engine": engine, "Content-Length": "0"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        connection.request(method, path, headers=headers)
        response = connection.getresponse()
        answer = json.loads(response.read() or b"{}")
        return {
            "status": response.status,
            # The HTTP exchange with the API, as it went, for the UI to show.
            "http": {
                "request": {"method": method, "path": path, "headers": [["Host", f"{API_HOST}:{API_PORT}"], *headers.items()]},
                "response": {"status": response.status, "reason": response.reason, "headers": response.getheaders(), "body": answer},
            },
            "body": answer.get("body"),
            "authorization": answer.get("authorization"),
            "server": server,
            "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        }
    except (OSError, ValueError) as error:
        return {"status": 502, "error": f"the orders API did not answer: {error}"}
    finally:
        connection.close()


def make_handler(workload: Workload) -> type[BaseHTTPRequestHandler]:
    # One client context for every call: it follows the SVID as SPIRE rotates it.
    client = workload.client_context()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802 - the names http.server dispatches to
            path = self.path.split("?", 1)[0]
            if path == "/bff/identity":
                self.json(200, {"spiffe_id": workload.spiffe_id, "trust_domain": workload.trust_domain,
                                "svid_expires_at": workload.expires_at, "api_spiffe_id": API_SPIFFE_ID,
                                "permguard_transport": TRANSPORT})
            elif path == "/bff/decision-logs":
                self.decision_logs()
            elif path == "/bff/policies":
                try:
                    self.json(200, policies())
                except OSError as error:
                    self.json(503, {"error": f"the policies cannot be read: {error}"})
            elif path == "/healthz":
                self.json(200, {"status": "ok", "spiffe_id": workload.spiffe_id})
            else:
                self.static(path)

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/bff/call":
                self.json(404, {"error": "not found"})
                return
            try:
                call = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except ValueError:
                self.json(400, {"error": "the body is not JSON"})
                return
            method, path = str(call.get("method", "")).upper(), str(call.get("path", ""))
            engine = str(call.get("engine", "both")).lower()
            # Only the orders API's own routes: never an open proxy.
            matched = route_of(method, path) if method in METHODS and path.startswith("/api/") else None
            if matched is None or engine not in ENGINES:
                self.json(400, {"error": "not a call to the orders API"})
                return
            template, _ = matched
            token = str(call.get("token", ""))
            claims = claims_of(f"Bearer {token}") if token else None

            # 1. The BFF's own question, in its own ledger: may this user use the shop at all? The
            # browser called it: it has no SPIFFE ID, only the user's token.
            bff = {
                "ledger": LEDGER,
                "route": f"{method} {template}",
                "engine": engine,
                "workload": workload.spiffe_id,
                "caller": "browser",
                "server": API_SPIFFE_ID,
                "token": {"validated": False, "note": TOKEN_NOTE, "claims": claims},
            }
            if claims is None:
                bff.update(decision="deny", reason="no bearer token")
                self.json(401, {"status": 401, "body": {"error": "a bearer token is required"}, "bff": bff, "api": None})
                return
            bff.update(ask(question(LEDGER, claims, method, template, "browser", PROFILES[engine])))
            log.info("%s %s as %s with %s: %s", method, template, claims.get("sub"), engine, bff["decision"])
            if bff["decision"] == "error":
                self.json(503, {"status": 503, "body": {"error": "the authorization service is unavailable"}, "bff": bff, "api": None})
                return
            if bff["decision"] != "permit":
                self.json(403, {"status": 403, "body": {"error": "forbidden by the shop BFF"}, "bff": bff, "api": None})
                return

            # 2. On a permit, the call to the orders API, which asks its own ledger in turn.
            result = call_api(client, method, path, token, engine)
            # The API's status is the BFF's own: the UI sees on the wire what the API answered.
            self.json(result["status"], {
                "status": result["status"],
                "body": result.get("body"),
                "api_http": result.get("http"),
                "error": result.get("error"),
                "bff": bff,
                "api": result.get("authorization"),
            })

        def decision_logs(self) -> None:
            try:
                with urlopen(f"{PIPELINE_URL}/api/state", timeout=3) as response:
                    self.json(200, json.load(response))
            except (URLError, OSError, ValueError) as error:
                self.json(503, {"error": f"the decision pipeline does not answer: {error}"})

        def static(self, path: str) -> None:
            name = "index.html" if path in ("", "/") else path.lstrip("/")
            target = (UI / name).resolve()
            if UI.resolve() not in target.parents or not target.is_file():
                self.json(404, {"error": "not found"})
                return
            payload = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(payload)

        def json(self, status: int, body: dict) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args) -> None:  # noqa: A002 - http.server's signature
            pass

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    mimetypes.add_type("text/javascript", ".js")
    workload = Workload()
    log.info("serving as %s", workload.spiffe_id)
    # Ready once Permguard answers this service's own question, asked as the browser's calls are.
    wait_until_served(LEDGER, "browser")
    log.info("Permguard serves %s", LEDGER)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), make_handler(workload))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log.info("listening on :%d", PORT)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        workload.close()


if __name__ == "__main__":
    main()
