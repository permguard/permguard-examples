# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""The orders API: a small REST service that asks Permguard before it runs any route.

It serves mutual TLS only, with its SPIFFE SVID, so every caller is a workload of the trust domain
and is known by the SPIFFE ID it presented. For each call it asks Permguard's Data Plane one
question:

    may this user          the JWT's subject, its roles as properties
    call this route        the route's template, e.g. /api/orders/{id}, and the HTTP method
    from this workload     the caller's SPIFFE ID, from the mTLS handshake

and runs the route only on a permit. The shop BFF has already asked its own ledger whether the
user may use the shop at all: the API does not take its word for it, and asks its own question.

!! The JWT is NOT validated here, on purpose: this is an example. See `permguard_client.py`.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from permguard_client import PROFILES, TOKEN_NOTE, ask, claims_of, question, route_of, wait_until_served
from spiffe_tls import Workload, peer_spiffe_id

log = logging.getLogger("orders-api")

PORT = int(os.environ.get("PORT", "8443"))
LEDGER = os.environ.get("PERMGUARD_LEDGER", "orders-api")
# The one workload the API's policies admit, which its readiness question names as the caller.
BFF_SPIFFE_ID = os.environ.get("SHOP_BFF_SPIFFE_ID", "spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/shop-bff")
# Written once Permguard serves the ledger: the container's health check.
READY = Path("/tmp/ready")

# ---------------------------------------------------------------------------------------------
# The shop's data: in memory, as an example's is.
# ---------------------------------------------------------------------------------------------

PRODUCTS = [
    {"sku": "PG-TEE", "name": "Permguard T-shirt", "price": 24.0},
    {"sku": "PG-MUG", "name": "Policy-as-code mug", "price": 12.5},
    {"sku": "PG-HOOD", "name": "Zero-trust hoodie", "price": 49.0},
    {"sku": "PG-STK", "name": "SPIFFE sticker pack", "price": 4.0},
]

orders_lock = threading.Lock()
ORDERS = {
    "1001": {"id": "1001", "customer": "alice", "items": ["PG-TEE", "PG-STK"], "total": 28.0, "status": "paid"},
    "1002": {"id": "1002", "customer": "alice", "items": ["PG-MUG"], "total": 12.5, "status": "shipped"},
    "1003": {"id": "1003", "customer": "erin", "items": ["PG-HOOD"], "total": 49.0, "status": "paid"},
    "1004": {"id": "1004", "customer": "frank", "items": ["PG-TEE", "PG-MUG"], "total": 36.5, "status": "paid"},
}
next_order = [1005]


def list_products(_: dict, __: dict) -> tuple[int, dict]:
    return 200, {"products": PRODUCTS}


def list_orders(_: dict, __: dict) -> tuple[int, dict]:
    with orders_lock:
        return 200, {"orders": list(ORDERS.values())}


def create_order(_: dict, claims: dict) -> tuple[int, dict]:
    with orders_lock:
        order_id = str(next_order[0])
        next_order[0] += 1
        order = {"id": order_id, "customer": claims.get("sub", ""), "items": ["PG-STK"], "total": 4.0, "status": "paid"}
        ORDERS[order_id] = order
    return 201, {"order": order}


def refund_order(params: dict, _: dict) -> tuple[int, dict]:
    with orders_lock:
        order = ORDERS.get(params["id"])
        if order is None:
            return 404, {"error": f"order {params['id']} does not exist"}
        order["status"] = "refunded"
        return 200, {"order": order}


def cancel_order(params: dict, _: dict) -> tuple[int, dict]:
    with orders_lock:
        order = ORDERS.get(params["id"])
        if order is None:
            return 404, {"error": f"order {params['id']} does not exist"}
        order["status"] = "cancelled"
        return 200, {"order": order}


def sales_report(_: dict, __: dict) -> tuple[int, dict]:
    with orders_lock:
        paid = [order for order in ORDERS.values() if order["status"] in ("paid", "shipped")]
    return 200, {"orders": len(paid), "revenue": round(sum(order["total"] for order in paid), 2)}


# Each route's handler, by the route's method and template (`permguard_client.ROUTES`).
HANDLERS = {
    ("GET", "/api/products"): list_products,
    ("GET", "/api/orders"): list_orders,
    ("POST", "/api/orders"): create_order,
    ("POST", "/api/orders/{id}/refund"): refund_order,
    ("DELETE", "/api/orders/{id}"): cancel_order,
    ("GET", "/api/reports/sales"): sales_report,
}


# ---------------------------------------------------------------------------------------------
# The server.
# ---------------------------------------------------------------------------------------------


def make_handler(workload: Workload) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802 - the names http.server dispatches to
            self.handle_call()

        def do_POST(self) -> None:  # noqa: N802
            self.handle_call()

        def do_DELETE(self) -> None:  # noqa: N802
            self.handle_call()

        def handle_call(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            caller = peer_spiffe_id(self.connection)
            path = self.path.split("?", 1)[0]
            matched = route_of(self.command, path)
            if matched is None:
                self.reply(404, {"error": f"no route {self.command} {path}"}, None)
                return
            template, params = matched
            handler = HANDLERS[(self.command, template)]

            engine = (self.headers.get("X-Policy-Engine") or "both").lower()
            profile = PROFILES.get(engine, "default")
            claims = claims_of(self.headers.get("Authorization"))
            authorization = {
                "route": f"{self.command} {template}",
                "engine": engine if engine in PROFILES else "both",
                "ledger": LEDGER,
                "workload": workload.spiffe_id,
                "caller": caller,
                "token": {"validated": False, "note": TOKEN_NOTE, "claims": claims},
            }
            if claims is None:
                authorization.update(decision="deny", reason="no bearer token")
                self.reply(401, {"error": "a bearer token is required"}, authorization)
                return

            authorization.update(ask(question(LEDGER, claims, self.command, template, caller or "", profile)))
            log.info(
                "%s %s as %s from %s with %s: %s",
                self.command, template, claims.get("sub"), caller, engine, authorization["decision"],
            )
            if authorization["decision"] == "error":
                self.reply(503, {"error": "the authorization service is unavailable"}, authorization)
            elif authorization["decision"] != "permit":
                self.reply(403, {"error": "forbidden by policy"}, authorization)
            else:
                status, body = handler(params, claims)
                self.reply(status, body, authorization)

        def reply(self, status: int, body: dict, authorization: dict | None) -> None:
            payload = json.dumps({"status": status, "body": body, "authorization": authorization}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args) -> None:  # noqa: A002 - http.server's signature
            pass

    return Handler


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    workload = Workload()
    log.info("serving as %s", workload.spiffe_id)
    # Ready once Permguard answers this service's own question, asked as the BFF's calls are.
    wait_until_served(LEDGER, BFF_SPIFFE_ID)
    READY.write_text("ready\n")
    log.info("Permguard serves %s", LEDGER)

    server = ThreadingHTTPServer(("0.0.0.0", PORT), make_handler(workload))
    context = workload.server_context()
    server.socket = context.wrap_socket(server.socket, server_side=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    log.info("listening on :%d, mutual TLS", PORT)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        workload.close()


if __name__ == "__main__":
    main()
