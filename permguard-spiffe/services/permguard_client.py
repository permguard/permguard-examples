# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""What the shop BFF and the orders API share to ask Permguard: the token's claims, the routes, the
question, and the answer.

Both services ask the same Data Plane, each in its own ledger of the zone `shop`:

    shop-bff     asked by the BFF for every call of the UI: may this user use the shop at all?
    orders-api   asked by the API for every call it serves: may this user call this route, from
                 the workload that called it?

They ask with the Permguard Python SDK, in one of two ways the example runs in:

    task up:all     the example's own all-in-one, its Data Plane in clear, its development grants: no
                    credential
    task up:admin   the cluster of Permguard Admin's lab: the Data Plane's identifier names the
                    destination, and the service's own SVID, from the Workload API, gets the token
                    the SDK proves on every call

!! The JWT is NOT validated here, on purpose: this is an example. Its claims are read as they are.
!! In production each service validates the token with the identity provider before using any
!! claim: its signature against the IdP's published keys (JWKS), its issuer, its audience and its
!! expiry.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import os
import re
import threading
import time
from pathlib import Path

from permguard import Action, Client, Credentials, Entity, EvaluateRequest, Refusal

DATA_PLANE_URL = os.environ.get("PERMGUARD_DATA_URL", "http://permguard:7443")
# The Data Plane's identifier: set, the service asks with the credential the environment names,
# its SVID (`SPIFFE_ENDPOINT_SOCKET`), at the Authority Plane `PERMGUARD_PLATFORM_ENDPOINT` names.
DATA_PLANE = os.environ.get("PERMGUARD_DATA_PLANE") or None
# The authority the Data Plane's TLS certificate is checked under; none for plain HTTP.
CA_FILE = os.environ.get("PERMGUARD_CA_FILE") or None
ZONE = os.environ.get("PERMGUARD_ZONE", "shop")
# How the services reach the Data Plane, as the page says it: `mtls` when the lab demands a client
# certificate, which the SDK answers with the SVID by itself; `tls` with the SVID's token and a DPoP
# proof; `http` for `task up:all`'s own all-in-one, in clear.
TRANSPORT = "mtls" if os.environ.get("PERMGUARD_MTLS") == "true" else ("tls" if DATA_PLANE else "http")
POLICY_MAP = Path(os.environ.get("PERMGUARD_POLICY_MAP", "/run/permguard/policies.json"))

# The engine the UI asks for, as a profile of the ledger: one partition, or both combined.
PROFILES = {"cedar": "cedar", "rego": "rego", "both": "default"}

TOKEN_NOTE = (
    "Example only: this token was decoded without validation. In production each service validates "
    "it with the identity provider (signature, issuer, audience, expiry) before using any claim."
)

# The orders API's routes, by method and template: the template is what Permguard's policies name.
ROUTES = [
    ("GET", "/api/products"),
    ("GET", "/api/orders"),
    ("POST", "/api/orders"),
    ("POST", "/api/orders/{id}/refund"),
    ("DELETE", "/api/orders/{id}"),
    ("GET", "/api/reports/sales"),
]


def route_of(method: str, path: str) -> tuple[str, dict] | None:
    """The route a request matches: its template and its parameters."""
    for route_method, template in ROUTES:
        if route_method != method:
            continue
        pattern = "^" + re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(template)) + "$"
        match = re.match(pattern, path)
        if match:
            return template, match.groupdict()
    return None


def claims_of(authorization: str | None) -> dict | None:
    """The JWT's claims, read WITHOUT validation: see the note at the top of this file."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    parts = authorization[len("Bearer ") :].split(".")
    if len(parts) != 3:
        return None
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    return claims if isinstance(claims, dict) else None


def question(ledger: str, claims: dict, method: str, template: str, caller: str, profile: str) -> dict:
    """The JWT, converted to Permguard's question: the subject is the token's `sub`, its roles are
    the subject's properties; the action is the HTTP method, the resource the route's template; who
    called the asking service is context."""
    roles = claims.get("roles")
    return {
        "zone": ZONE,
        "ledger": ledger,
        "profile": profile,
        "subject": {
            "type": "User",
            "id": str(claims.get("sub", "")),
            "properties": {"roles": [str(role) for role in roles] if isinstance(roles, list) else []},
        },
        "action": {"name": method},
        "resource": {"type": "Route", "id": template},
        "context": {"caller": caller},
    }


class PolicyNames:
    """The aliases of the ledgers' policies by id, as `permguard-setup` wrote them: the Data Plane
    names a policy by its id."""

    def __init__(self, path: Path) -> None:
        self.path, self.mtime, self.names = path, 0.0, {}

    def __call__(self, ids: list[str]) -> list[str]:
        try:
            mtime = self.path.stat().st_mtime
            if mtime != self.mtime:
                self.names = json.loads(self.path.read_text())
                self.mtime = mtime
        except (OSError, json.JSONDecodeError):
            pass
        return [self.names.get(policy, {}).get("alias", policy) for policy in ids]


policy_names = PolicyNames(POLICY_MAP)


class DataPlane:
    """One SDK client for the service's life, made at its first question: with a credential it holds
    the token and renews it before it expires. One question at a time goes through it."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.client: Client | None = None

    def evaluate(self, request: EvaluateRequest):
        with self.lock:
            if self.client is None:
                credentials = Credentials.from_env() if DATA_PLANE else None
                self.client = Client(DATA_PLANE_URL, resource=DATA_PLANE, credentials=credentials, ca_file=CA_FILE)
            return self.client.evaluate(request)


data_plane = DataPlane()


def evaluate_request(body: dict) -> EvaluateRequest:
    """The question as the SDK takes it."""

    def entity(value: dict) -> Entity:
        return Entity(type=value["type"], id=value["id"], properties=value.get("properties") or {})

    return EvaluateRequest(
        zone=body["zone"],
        ledger=body["ledger"],
        profile=body.get("profile"),
        subject=entity(body["subject"]),
        resource=entity(body["resource"]),
        action=Action(name=body["action"]["name"], properties=body["action"].get("properties") or {}),
        context=body.get("context"),
    )


def wait_until_served(ledger: str, caller: str, within: float = 300) -> None:
    """Asks the service's own ledger one readiness question, with the service's own credential,
    until the Data Plane permits it: its token obtained, the ledger mirrored and served. It is
    recorded like any other decision: each log starts with it. Raises when it never is."""
    probe = {
        "zone": ZONE,
        "ledger": ledger,
        "subject": {"type": "User", "id": "readiness-check", "properties": {"roles": ["customer"]}},
        "action": {"name": "GET"},
        "resource": {"type": "Route", "id": "/api/products"},
        "context": {"caller": caller},
    }
    deadline = time.monotonic() + within
    while True:
        answer = ask(probe)
        if answer["decision"] == "permit":
            return
        if time.monotonic() > deadline:
            raise RuntimeError(f"Permguard never served {ZONE}/{ledger}: {answer.get('reason') or answer['decision']}")
        time.sleep(2)


def ask(request_body: dict) -> dict:
    """Asks the Data Plane. Any failure is a refusal: the caller fails closed."""
    started = time.perf_counter()
    try:
        response = data_plane.evaluate(evaluate_request(request_body))
    except Refusal as refusal:
        reason = f"Permguard refused the question: {refusal.error_class}/{refusal.code}: {refusal.message}"
        return {"decision": "error", "reason": reason, "permguard_request": request_body}
    except Exception as error:  # noqa: BLE001 - whatever it is, the service fails closed
        return {"decision": "error", "reason": f"Permguard did not answer: {error}", "permguard_request": request_body}
    answer = dataclasses.asdict(response)
    context = answer.get("context") or {}
    return {
        "decision": "permit" if response.decision is True else "deny",
        "decision_id": context.get("id"),
        "policies": policy_names(context.get("policies") or []),
        "reason": (context.get("reason_user") or {}).get("message", ""),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        # The exchange as it went, for the UI to show: what was asked, and what Permguard answered.
        "permguard_request": request_body,
        "permguard_response": answer,
    }
