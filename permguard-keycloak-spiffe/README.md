<!-- Copyright (c) 2022 Nitro Agility S.r.l. -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Permguard · SPIFFE → Keycloak → Permguard

A self-contained local example demonstrating **4-stage secretless workload authentication and authorization** using **SPIRE**, **Keycloak 26.5+** (`client-auth-federated`, `spiffe`), and **Permguard** (OIDC Identity Source + DPoP + Cedar PDP).

## Flow

```text
  Web UI (:18100)
        │  POST /api/exchange-jwt
        ▼
  demo-api (SPIFFE ID: spiffe://permguard.demo/global/local-region/platform/identity-pool/default/workload/demo-api)
        │  1. Fetch short-lived JWT-SVID from SPIRE Workload API
        ▼
  SPIRE Agent / Server (trust domain: permguard.demo)
        │  2. POST https://keycloak:8443/realms/permguard-demo/protocol/openid-connect/token
        │     client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-spiffe
        ▼
  Keycloak (:18080 HTTP / :8443 HTTPS) ── validates JWT-SVID against SPIRE JWKS bundle
        │  3. POST https://permguard:8443/authority/v1/token
        │     client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer + DPoP
        ▼
  Permguard Authority Plane ── validates Keycloak JWT against OIDC Identity Source (`keycloak`)
        │  4. POST https://permguard:7443/access/v1/evaluation
        │     Authorization: DPoP <permguard-jwt> + DPoP proof (ath)
        ▼
  Permguard Data Plane PDP ── evaluates Cedar policy (`commerce/orders`) -> PERMIT / DENY
```

Keycloak serves HTTPS under the example's own CA.
Permguard is given that CA as the `keycloak` Identity Source's `tls.anchor`, so it trusts Keycloak's certificate for that source's fetches alone, the discovery document and the JWKS, and nothing else of Permguard trusts it.

## Quick Start

```bash
task local:up
```

Then open:

- **Web UI (SVID live, Requests + Snapshot Drawer + Monaco Git Diff, Configurations):** http://127.0.0.1:18100
- **Keycloak Admin Console:** http://127.0.0.1:18080 (`admin` / `admin`, realm `permguard-demo`)

Click **Send Request** to execute the full 4-stage pipeline and inspect or diff every token and trust snapshot.

### Testing with a local Permguard build

By default, `docker-compose.yml` uses `ghcr.io/permguard/permguard/all-in-one:0.4.3` and `ghcr.io/permguard/permguard/cli:0.4.3`; 0.4.2 is the first release whose `oidc` Identity Source takes `tls.anchor`, the CA certificates Keycloak is served under; its identifiers are Permguard IDs (`permguard://cluster.local/global/local-region/platform/…`).
To test against locally built images:

```bash
PERMGUARD_IMAGE=permguard:local PERMGUARD_CLI_IMAGE=permguard-cli:local task local:up
```

## Cleanup

```bash
task local:down
```
