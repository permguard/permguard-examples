#!/usr/bin/env python3
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""Demo API attested by SPIRE: fetches its own SPIFFE JWT-SVID and exchanges it at Keycloak."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import urllib.error
import urllib.parse
import urllib.request

import jwt
from spiffe import WorkloadApiClient

KEYCLOAK_URL = os.environ.get("KEYCLOAK_URL", "http://keycloak:8080").rstrip("/")
KEYCLOAK_REALM = os.environ.get("KEYCLOAK_REALM", "permguard-demo")
KEYCLOAK_CLIENT_ID = os.environ.get("KEYCLOAK_CLIENT_ID", "demo-api")
SPIFFE_BUNDLE_URL = os.environ.get("SPIFFE_BUNDLE_URL", "http://spire-bundle:8085/bundle.json")
PORT = int(os.environ.get("PORT", "8001"))

ISSUER_URL = f"{KEYCLOAK_URL}/realms/{KEYCLOAK_REALM}"
TOKEN_ENDPOINT = f"{ISSUER_URL}/protocol/openid-connect/token"
JWKS_ENDPOINT = f"{ISSUER_URL}/protocol/openid-connect/certs"
WELL_KNOWN_ENDPOINT = f"{ISSUER_URL}/.well-known/openid-configuration"
SPIFFE_ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-spiffe"


def _b64url_json(segment: str) -> dict:
    padded = segment + "=" * (-len(segment) % 4)
    return json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))


def decode_jwt_parts(token: str) -> tuple[dict, dict]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("not a 3-segment JWT")
    return _b64url_json(parts[0]), _b64url_json(parts[1])


def fetch_svid_info(audience: str = ISSUER_URL) -> dict:
    with WorkloadApiClient() as client:
        jwt_svid = client.fetch_jwt_svid(audience={audience})
        x509_svid = client.fetch_x509_svid()
    raw = jwt_svid.token
    header, payload = decode_jwt_parts(raw)
    return {
        "spiffe_id": str(jwt_svid.spiffe_id),
        "trust_domain": str(jwt_svid.spiffe_id.trust_domain),
        "audience": audience,
        "token": raw,
        "header": header,
        "payload": payload,
        "x509": {
            "spiffe_id": str(x509_svid.spiffe_id),
            "serial": format(x509_svid.leaf.serial_number, "x"),
            "not_after": x509_svid.leaf.not_valid_after_utc.isoformat(),
        },
    }


def verify_keycloak_jwt(access_token: str) -> tuple[bool, str | None]:
    try:
        jwk_client = jwt.PyJWKClient(JWKS_ENDPOINT)
        signing_key = jwk_client.get_signing_key_from_jwt(access_token)
        jwt.decode(
            access_token,
            signing_key.key,
            algorithms=[signing_key.algorithm_name or "RS256", "RS256", "ES256", "PS256"],
            issuer=ISSUER_URL,
            options={"verify_aud": False},
        )
        return True, signing_key.key_id
    except Exception:
        return False, None


def exchange_svid_for_keycloak_jwt() -> dict:
    svid = fetch_svid_info(audience=ISSUER_URL)
    form = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_assertion_type": SPIFFE_ASSERTION_TYPE,
            "client_assertion": svid["token"],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        TOKEN_ENDPOINT,
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            kc_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Keycloak token endpoint returned HTTP {err.code}: {detail}") from err

    access_token = kc_data["access_token"]
    header, payload = decode_jwt_parts(access_token)
    verified, kid = verify_keycloak_jwt(access_token)
    trust_snapshot = {
        "spiffe_bundle": _fetch_json(SPIFFE_BUNDLE_URL),
        "keycloak_jwks": _fetch_json(JWKS_ENDPOINT),
        "keycloak_discovery": _fetch_json(WELL_KNOWN_ENDPOINT),
    }
    return {
        "svid": svid,
        "keycloak": {
            "issuer": ISSUER_URL,
            "token_endpoint": TOKEN_ENDPOINT,
            "client_id": KEYCLOAK_CLIENT_ID,
            "grant_type": "client_credentials",
            "client_assertion_type": SPIFFE_ASSERTION_TYPE,
            "access_token": access_token,
            "token_type": kc_data.get("token_type", "Bearer"),
            "expires_in": kc_data.get("expires_in"),
            "scope": kc_data.get("scope", ""),
            "header": header,
            "payload": payload,
            "signature_verified": verified,
            "jwks_kid": kid,
        },
        "trust_snapshot": trust_snapshot,
    }


def _fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_configurations() -> dict:
    svid = fetch_svid_info()
    spiffe_bundle = _fetch_json(SPIFFE_BUNDLE_URL)
    kc_jwks = _fetch_json(JWKS_ENDPOINT)
    kc_discovery = _fetch_json(WELL_KNOWN_ENDPOINT)
    return {
        "spiffe": {
            "trust_domain": svid["trust_domain"],
            "spiffe_id": svid["spiffe_id"],
            "selector": "unix:uid:10002",
            "bundle_endpoint": SPIFFE_BUNDLE_URL,
            "workload_socket": os.environ.get("SPIFFE_ENDPOINT_SOCKET", "unix:///run/spire/sockets/agent.sock"),
            "bundle": spiffe_bundle,
        },
        "keycloak": {
            "realm": KEYCLOAK_REALM,
            "issuer": ISSUER_URL,
            "client_id": KEYCLOAK_CLIENT_ID,
            "client_authenticator": "federated-jwt",
            "idp_alias": "spire-demo",
            "client_assertion_type": SPIFFE_ASSERTION_TYPE,
            "token_endpoint": TOKEN_ENDPOINT,
            "jwks_endpoint": JWKS_ENDPOINT,
            "well_known_endpoint": WELL_KNOWN_ENDPOINT,
            "jwks": kc_jwks,
            "discovery": kc_discovery,
        },
    }


class ApiHandler(BaseHTTPRequestHandler):
    def _send_json(self, status: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._send_json(200, {"status": "ok"})
            return
        if self.path == "/api/svid":
            try:
                self._send_json(200, fetch_svid_info())
            except Exception as exc:
                self._send_json(502, {"error": str(exc)})
            return
        if self.path == "/api/config":
            try:
                self._send_json(200, fetch_configurations())
            except Exception as exc:
                self._send_json(502, {"error": str(exc)})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path == "/api/exchange-jwt":
            try:
                self._send_json(200, exchange_svid_for_keycloak_jwt())
            except Exception as exc:
                self._send_json(502, {"error": str(exc)})
            return
        self._send_json(404, {"error": "not found"})

    def log_message(self, fmt: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    print(f"demo-api listening on :{PORT} (Keycloak issuer={ISSUER_URL})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), ApiHandler).serve_forever()
