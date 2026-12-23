<!-- Copyright (c) 2022 Nitro Agility S.r.l. -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Permguard · SPIFFE → Keycloak JWT Exchange

A self-contained local example showing **secretless workload authentication** using **SPIRE** and **Keycloak 26.5+** with **SPIFFE Federated Client Authentication** (`client-auth-federated`, `spiffe`).

## Flow

```text
  Web UI (:18100)
        │  POST /api/exchange-jwt
        ▼
  demo-api (SPIFFE ID: spiffe://permguard.demo/workload/demo-api)
        │  1. Fetch short-lived JWT-SVID from SPIRE Workload API
        ▼
  SPIRE Agent / Server (trust domain: permguard.demo)
        │  2. POST /realms/permguard-demo/protocol/openid-connect/token
        │     client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-spiffe
        ▼
  Keycloak (:18080) ── validates JWT-SVID against SPIRE JWKS bundle
        │  3. Issues signed Access Token JWT (with service-account realm roles)
        ▼
  Web UI displays the encoded & decoded JWT in a jwt.io-style debugger
        │
        └─► Next step (in progress): exchange Keycloak JWT at Permguard Authority Plane
```

## Quick Start

```bash
task up
```

Then open:

- **Web UI (JWT Debugger):** http://127.0.0.1:18100
- **Keycloak Admin Console:** http://127.0.0.1:18080 (`admin` / `admin`, realm `permguard-demo`)

Click **Generate JWT** to have `demo-api` fetch a fresh JWT-SVID from SPIRE and exchange it at Keycloak without any `client_secret`.

## Cleanup

```bash
task down
```
