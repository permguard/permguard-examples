#!/usr/bin/env python3
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""Capture a real snapshot from a live permguard-keycloak-spiffe stack."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import urllib.request

BASE_URL = os.environ.get("DEMO_URL", "http://127.0.0.1:18100").rstrip("/")
OUT_PATH = Path(__file__).resolve().parent / "snapshots" / "permguard-keycloak-spiffe.json"


def get_json(path: str) -> dict:
    with urllib.request.urlopen(f"{BASE_URL}{path}", timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def post_json(path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    snapshot = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "source": "permguard-keycloak-spiffe",
        "meta": get_json("/api/meta"),
        "svid": get_json("/api/svid"),
        "config": get_json("/api/config"),
        "scenarios": {
            "read:normal": post_json("/api/exchange-jwt", {"action": "read", "simulate": "normal"}),
            "write:normal": post_json("/api/exchange-jwt", {"action": "write", "simulate": "normal"}),
            "delete:normal": post_json("/api/exchange-jwt", {"action": "delete", "simulate": "normal"}),
            "read:wrong_dpop": post_json("/api/exchange-jwt", {"action": "read", "simulate": "wrong_dpop"}),
        },
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    print(f"Captured snapshot to {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
