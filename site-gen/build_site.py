#!/usr/bin/env python3
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
"""Builds the static multi-example GitHub Pages site into ./site/."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent.parent
GEN = Path(__file__).resolve().parent
OUT = ROOT / "site"


def build_keycloak_spiffe() -> None:
    src_ui = ROOT / "permguard-keycloak-spiffe" / "services" / "ui"
    dst = OUT / "permguard-keycloak-spiffe"
    shutil.copytree(src_ui, dst)

    snap_src = GEN / "snapshots" / "permguard-keycloak-spiffe.json"
    if not snap_src.is_file():
        raise FileNotFoundError(
            f"Missing snapshot {snap_src}. Run `task site:capture` against a live stack first."
        )
    shutil.copy2(snap_src, dst / "snapshot.json")
    shutil.copy2(GEN / "keycloak_spiffe_shim.js", dst / "static-shim.js")

    index_path = dst / "index.html"
    html = index_path.read_text(encoding="utf-8")
    shim_tag = '  <script src="./static-shim.js"></script>\n  <script src="https://cdn.jsdelivr.net/npm/monaco-editor'
    html = html.replace('  <script src="https://cdn.jsdelivr.net/npm/monaco-editor', shim_tag, 1)
    index_path.write_text(html, encoding="utf-8")


def build_spiffe() -> None:
    src_ui = ROOT / "permguard-spiffe" / "services" / "ui"
    dst = OUT / "permguard-spiffe"
    shutil.copytree(src_ui, dst)

    policies_root = ROOT / "permguard-spiffe" / "permguard" / "policies"
    policies: dict[str, dict[str, str]] = {}
    for ledger in ("shop-bff", "orders-api"):
        cedar_files = sorted((policies_root / ledger / "cedar").glob("*.cedar"))
        rego_files = sorted((policies_root / ledger / "rego").glob("*.rego"))
        policies[ledger] = {
            "cedar": "\n\n".join(p.read_text(encoding="utf-8") for p in cedar_files),
            "rego": "\n\n".join(p.read_text(encoding="utf-8") for p in rego_files),
        }

    spiffe_snap = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "identity": {
            "spiffe_id": "spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/shop-bff",
            "api_spiffe_id": "spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/orders-api",
            "trust_domain": "acme-shop.com",
            "permguard_transport": "mtls",
        },
        "policies": policies,
    }
    (dst / "snapshot.json").write_text(json.dumps(spiffe_snap, indent=2) + "\n", encoding="utf-8")
    shutil.copy2(GEN / "spiffe_shim.js", dst / "static-shim.js")

    index_path = dst / "index.html"
    html = index_path.read_text(encoding="utf-8")
    # Use jsDelivr Monaco in static Pages build (since vendor/monaco is only copied in Docker image)
    html = html.replace(
        'src="vendor/monaco/vs/loader.js"',
        'src="https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs/loader.js"',
    )
    html = html.replace(
        '  <script src="app.js" defer></script>',
        '  <script src="./static-shim.js"></script>\n  <script src="app.js" defer></script>',
        1,
    )
    index_path.write_text(html, encoding="utf-8")

    # Point Monaco vs path in app.js to jsDelivr when running in static Pages build
    app_path = dst / "app.js"
    app_js = app_path.read_text(encoding="utf-8").replace(
        'vs: "vendor/monaco/vs"',
        'vs: "https://cdn.jsdelivr.net/npm/monaco-editor@0.52.2/min/vs"',
    )
    app_path.write_text(app_js, encoding="utf-8")


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    # Landing hub
    landing = (GEN / "landing.html").read_text(encoding="utf-8")
    built_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    landing = landing.replace(
        '<span id="build-meta"></span>',
        f'<span id="build-meta">Built {built_at}</span>',
    )
    (OUT / "index.html").write_text(landing, encoding="utf-8")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")

    build_keycloak_spiffe()
    build_spiffe()
    print(f"Static site generated in {OUT}")


if __name__ == "__main__":
    main()
