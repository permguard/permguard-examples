# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""What the shop BFF and the orders API share to ask Permguard: the token's claims, the routes, the
question, and the answer.

Both services ask the same Data Plane, each in its own ledger of the zone `shop`:

    shop-bff     asked by the BFF for every call of the UI: may this user use the shop at all?
    orders-api   asked by the API for every call it serves: may this user call this route, from
                 the workload that called it?

!! The JWT is NOT validated here, on purpose: this is an example. Its claims are read as they are.
!! In production each service validates the token with the identity provider before using any
!! claim: its signature against the IdP's published keys (JWKS), its issuer, its audience and its
!! expiry.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

DATA_PLANE_URL = os.environ.get("PERMGUARD_DATA_URL", "http://permguard:7443")
ZONE = os.environ.get("PERMGUARD_ZONE", "shop")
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


def ask(request_body: dict) -> dict:
    """Asks the Data Plane. Any failure is a refusal: the caller fails closed."""
    request = Request(
        f"{DATA_PLANE_URL}/access/v1/evaluation",
        data=json.dumps(request_body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urlopen(request, timeout=5) as response:
            answer = json.load(response)
    except (URLError, OSError, ValueError) as error:
        return {"decision": "error", "reason": f"Permguard did not answer: {error}", "permguard_request": request_body}
    context = answer.get("context") or {}
    return {
        "decision": "permit" if answer.get("decision") is True else "deny",
        "decision_id": context.get("id"),
        "policies": policy_names(context.get("policies") or []),
        "reason": (context.get("reason_user") or {}).get("message", ""),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        # The exchange as it went, for the UI to show: what was asked, and what Permguard answered.
        "permguard_request": request_body,
        "permguard_response": answer,
    }
