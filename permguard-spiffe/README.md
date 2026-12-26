<!-- Copyright (c) 2022 Nitro Agility S.r.l. -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Permguard and SPIFFE

A shop where two services ask Permguard before they act, called by workloads that SPIFFE identifies, with the decision logs read by a pipeline that reports in Open Decision Lineage.

```text
browser ──► shop-bff ══ mTLS, SPIFFE SVIDs ══► orders-api
               │ asks ledger shop-bff               │ asks ledger orders-api
               └──────────► Permguard Data Plane ◄──┘
                                     │ decision logs of both ledgers
             decision-pipeline ◄── Control Plane
               ├──► the UI's Decision logs page
               └──► ODL spans to Permguard Admin, when it listens
```

## Run it

You need Docker, and [Task](https://taskfile.dev) or Make.
The example runs in one of two modes:

| Mode  | Command         | SPIRE and Permguard                                                                  |
| ----- | --------------- | ------------------------------------------------------------------------------------ |
| All   | `task up:all`   | Its own: a SPIRE Server, a SPIRE Agent, and Permguard's all-in-one                   |
| Admin | `task up:admin` | Permguard Admin's lab, a cluster with SPIFFE: its SPIRE Server and its Planes decide |

```sh
task up:all     # or task up:admin: build, start, and wait until every service is ready
task logs       # follow every service's logs, in the mode running
task down       # remove every container, volume and locally built image, in either mode
```

`make up-all`, `make up-admin`, `make logs` and `make down` do the same.
From the repository root the same is `task up-permguard-spiffe`, `task up-permguard-spiffe-admin` and `task down-permguard-spiffe`, or the `make` targets of the same names.

Then open <http://127.0.0.1:18000>.
The UI speaks English, Italian, Spanish, French and German, and starts in your browser's language.

## Two services, two questions

Every call of the UI is asked of Permguard twice, by two services, each in its own ledger of the zone `shop`:

| Order | Service      | Ledger       | Called by                           | The question                                                     |
| ----: | ------------ | ------------ | ----------------------------------- | ---------------------------------------------------------------- |
|     1 | `shop-bff`   | `shop-bff`   | the browser, with the user's JWT    | may this user use the shop at all?                               |
|     2 | `orders-api` | `orders-api` | `shop-bff`, proven by its mTLS SVID | may this user call this route, from the workload that called it? |

The BFF (backend for frontend) serves the UI and calls the orders API for it.
It asks the coarse question first, and calls the API only on a permit: Dave, who has no role, is refused there, and the API never sees his calls.
The API does not take the BFF's word for it and asks the fine question, route by route: Alice gets through the BFF, and the API refuses her a refund.

A browser is not a workload and has no SPIFFE ID.
The BFF and the API are workloads: SPIRE gives each a SPIFFE ID, and they call each other over mutual TLS.
So the API learns who the user is from the JWT, and which workload is calling from SPIFFE, and puts both in one question.

## The UI

One page with two views, switched from the sidebar.

**Application** shows the call path at its top, with the SPIFFE IDs of both workloads, and three panes below it that fill the window:

1. Who calls: the user (Alice the customer, Bob from support, Carol the administrator, or Dave, who has no role), the policy engine (Cedar, Rego, or both combined), and the user's token, opened in place.
2. The routes to call.
3. The response, and the recent calls in a second tab.

The separators between the panes move, by mouse or with the arrow keys; a double click puts them back, and the page remembers where they were.
On a narrow screen the panes stack.

The response says how the call ended, and keeps that line and the switch between the two services pinned while the rest scrolls.
For the chosen service it shows its ledger, its SPIFFE ID, who called it, the decision, the policies that made it, and the time Permguard took to decide, as its decision log recorded it, without the network.
Below, in Monaco, two groups of views:

| Group     | View     | What it shows                                                                            |
| --------- | -------- | ---------------------------------------------------------------------------------------- |
| Permguard | Request  | The question the service sent to Permguard                                               |
| Permguard | Response | Permguard's answer, as it came                                                           |
| Permguard | Policies | The ledger's policies in Cedar or in Rego, with the ones that decided marked             |
| Permguard | SDK      | The same question written with a Permguard SDK: Python, Go, TypeScript, Java, C# or Rust |
| Call      | Request  | The HTTP request the service received: the browser's to the BFF, or the BFF's to the API |
| Call      | Response | The HTTP response it gave, with its status, its headers and its body                     |

**Decision logs** shows what the decision pipeline read from both ledgers: the decisions and which service asked for each, the pipeline's five steps, and its findings, in two tabs.
It is a simple view, and a banner at its top says where to see more: Permguard Admin, which receives the pipeline's spans, and whether it is receiving them now.

The shop, Acme Shop, is invented: its name, its icon and its trust domain `acme-shop.com` are the example's own.
On Permguard Admin's lab the trust domain is the lab's, `cluster.local`.
In either, a workload's SPIFFE ID is its Permguard ID's path under the trust domain, `…/global/local-region/platform/identity-pool/default/workload/<name>`.
Monaco, the editor of VS Code, is served from the image with its MIT licence: the page fetches nothing from the Internet.

## The token is an example

The browser creates the user's JWT itself, signed with a demo key, and both services decode it **without validating it, on purpose**.
The UI says so next to the token.

In production each service validates every token with the identity provider before using any claim: its signature against the provider's published keys (JWKS), its issuer, its audience and its expiry.
Nothing else in the example changes: the validated claims are converted to Permguard's question the same way.

## What runs: `task up:all`

| Service             | Kind     | What it does                                                                         |
| ------------------- | -------- | ------------------------------------------------------------------------------------ |
| `spire-server`      | server   | The trust domain `acme-shop.com`: its CA and its registration entries                |
| `spire-bootstrap`   | one-shot | Issues the agent's join token, registers the two workloads, exports the trust bundle |
| `spire-agent`       | server   | Attests itself with the token, then serves the Workload API on a shared socket       |
| `permguard-init`    | one-shot | Provisions the Host identity, writes the admin listener's certificate                |
| `permguard`         | server   | The all-in-one: every Plane, the Data Plane in clear for the two services            |
| `permguard-setup`   | one-shot | Proves both ledgers' policies offline, publishes them, names them for the services   |
| `orders-api`        | server   | The REST API: mTLS with its SVID, every route asked of its ledger                    |
| `shop-bff`          | server   | Serves the UI, asks its ledger, calls the API with its SVID                          |
| `decision-pipeline` | server   | Reads both decision logs, detects, reports in ODL, feeds the UI's second view        |

The one-shots are safe to run again, so `task up:all` can be repeated on a running example.

## What runs: `task up:admin`

This mode starts no SPIRE Server and no Permguard: it runs on the cluster with SPIFFE of [Permguard Admin](https://github.com/permguard/permguard-admin-releases/releases)'s lab.
It needs the releases of Permguard Admin and of the Python SDK that name every Plane and workload by its Permguard ID, as Permguard 0.4.1 does.
Start Permguard Admin, open a workspace, choose Deploy Permguard ▾ › Cluster with SPIFFE, and wait until the cluster runs.
While it runs, Permguard Admin writes the lab's `spiffe.json` under `~/.permguard/admin/labs/<lab>/`: `task up:admin` reads the newest, or the one `PERMGUARD_ADMIN_LAB=<lab>` names, and stops before starting anything when it finds none.

| Service             | Kind     | What it does                                                                                    |
| ------------------- | -------- | ----------------------------------------------------------------------------------------------- |
| `shop-spire-agent`  | server   | The example's own agent, joined to the lab's SPIRE Server with a join token                     |
| `permguard-setup`   | one-shot | Proves both ledgers' policies offline, publishes them on the lab, gives each service its rights |
| `orders-api`        | server   | As in the other mode, asking the lab's Data Plane                                               |
| `shop-bff`          | server   | As in the other mode, asking the lab's Data Plane                                               |
| `decision-pipeline` | server   | As in the other mode, reading the lab's decision logs                                           |

Before it starts them, [`scripts/up-admin.sh`](scripts/up-admin.sh) checks that the lab's SPIRE Server and Platform Plane answer, asks the SPIRE Server for the agent's join token, and registers the two workloads.
It puts the token, the trust domain's bundle and the lab's CA in the volume `permguard-spiffe-lab-trust`.

The example adds to the lab, and removes nothing of it:

- the two registrations, under the agent `spiffe://cluster.local/agent/permguard-spiffe`;
- the zone (`shop`, or the one `PERMGUARD_ZONE` names), its two ledgers and their policies;
- an identity for each service, a workload of type `application` that the lab's SPIFFE Identity Source proves by its SVID, given `evaluator` on that zone toward the lab's Data Plane.

`task down` removes what the example made on this computer, and leaves those in the lab.

Three things of the lab's are used, each by one service only:

| What                                   | Where Permguard Admin keeps it     | Used by             | For                                          |
| -------------------------------------- | ---------------------------------- | ------------------- | -------------------------------------------- |
| The operator's certificate and its key | `tls/operator.pem`, `operator.key` | `permguard-setup`   | Publishing the policies, granting the rights |
| `lab-reader`'s token                   | `passes/governance.json`           | `decision-pipeline` | Reading the decision logs                    |
| The lab's CA                           | `spiffe.json`                      | every service       | Trusting the lab's Planes                    |

They are mounted read only.
Permguard Admin rewrites `lab-reader`'s token every 30 seconds, so the pipeline mounts the `passes` folder and reads the file again for every page.

## SPIFFE

Two workloads are registered, each selected by the Unix user its container runs as:

| Workload     | `task up:all`                                  | `task up:admin`                                | Selector         |
| ------------ | ---------------------------------------------- | ---------------------------------------------- | ---------------- |
| `shop-bff`   | `spiffe://acme-shop.com/…/workload/shop-bff`   | `spiffe://cluster.local/…/workload/shop-bff`   | `unix:uid:10001` |
| `orders-api` | `spiffe://acme-shop.com/…/workload/orders-api` | `spiffe://cluster.local/…/workload/orders-api` | `unix:uid:10002` |

The path elided, `…`, is the same in both: `global/local-region/platform/identity-pool/default`, the workload's place in the identity pool `default` of the tenant `platform`.
On the lab, its SPIFFE Identity Source maps each to its Permguard ID, `permguard://cluster.local/global/local-region/platform/identity-pool/default/workload/<name>`.

The orders API serves mutual TLS only, so every caller presents an SVID of the trust domain, and the API reads the caller's SPIFFE ID from it.
The BFF, in the same handshake, checks that the server is the orders API's SPIFFE ID before it sends the token.
The API does not hard-code which workload may call it: it passes the caller's SPIFFE ID to Permguard, and the policies decide.

## Permguard

Both services ask Permguard with its Python SDK, [`permguard`](https://pypi.org/project/permguard/) 0.4.0, and build their question the same way, in [`permguard_client.py`](services/permguard_client.py):

| Request field        | Taken from                                                                     |
| -------------------- | ------------------------------------------------------------------------------ |
| `ledger`             | the asking service's own: `shop-bff` or `orders-api`                           |
| `subject.id`         | the JWT's `sub`                                                                |
| `subject.properties` | the JWT's `roles`                                                              |
| `action.name`        | the HTTP method                                                                |
| `resource`           | the route's template, as `Route::"/api/orders/{id}"`                           |
| `context.caller`     | who called the service: `browser` for the BFF, the BFF's SPIFFE ID for the API |
| `profile`            | the engine chosen in the UI: `cedar`, `rego`, `default`                        |

Each ledger holds its rules twice, in Cedar and in Rego, one partition each.
The `cedar` and `rego` profiles ask one partition; `default` asks both, where a deny wins and otherwise a permit wins.

The [`shop-bff`](permguard/policies/shop-bff) ledger has one rule: a user with any of the shop's roles may use it.
The [`orders-api`](permguard/policies/orders-api) ledger has a rule per route:

| Route                          | Customer | Support | Administrator | No role |
| ------------------------------ | :------: | :-----: | :-----------: | :-----: |
| `GET /api/products`            | ✓        | ✓       | ✓             |         |
| `GET /api/orders`              | ✓        | ✓       | ✓             |         |
| `POST /api/orders`             | ✓        |         | ✓             |         |
| `POST /api/orders/{id}/refund` |          | ✓       | ✓             |         |
| `DELETE /api/orders/{id}`      |          |         | ✓             |         |
| `GET /api/reports/sales`       |          |         | ✓             |         |

Only the BFF's SPIFFE ID may call the API, whatever the user's role.
The policies are written with `spiffe://acme-shop.com/…/workload/`; on the lab, `permguard-setup` publishes a copy with the lab's prefix, `spiffe://cluster.local/…/workload/`, and proves the copy.

Before publishing, `permguard-setup` proves both ledgers offline with `permguard test`: 72 cases for `shop-bff` and 75 for `orders-api`, covering every user, route and engine, plus a call from another workload.
The first decision in each log is its readiness check: each service waits, before it serves, until the Data Plane answers it with a permit.

How each mode reaches Permguard:

| What                    | `task up:all`                                                                                     | `task up:admin`                                                   |
| ----------------------- | ------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| Permguard               | The all-in-one, 0.4.1                                                                             | The lab's cluster, the release Permguard Admin deploys            |
| Transport               | The Data Plane in plain HTTP; the Control Plane over TLS, proved under the volume's CA            | TLS, trusting the lab's CA                                        |
| Who may ask             | Anyone: public grants                                                                             | Each service, with a token the Authority Plane gives for its SVID |
| Publishing the policies | A remote to the Control Plane `default`, pinned to the Host identity `permguard-init` provisioned | The lab's Control Plane, as the lab's operator                    |

On the lab the SDK takes the service's SVID from the Workload API, finds the Authority Plane through the Platform Plane, and asks the Data Plane with the token it gets there.
The service holds no secret of its own.

The all-in-one runs the release's development configuration: a sandbox for a laptop, never a template for a deployment.
The decision logs keep the user pseudonymised; the configuration records the roles and the caller in clear, by name.

## The decision pipeline

Every two seconds the pipeline reads, for each ledger, the next page of its decision log from the Control Plane, and runs it through five steps:

| Step             | ODL kind    | What it does                                                  |
| ---------------- | ----------- | ------------------------------------------------------------- |
| `read-decisions` | `source`    | Reads the page, where it left off                             |
| `verify-chain`   | `transform` | Checks that each record names the digest of the one before it |
| `enrich`         | `enrich`    | Names the policies, the engine, the caller and the service    |
| `detect`         | `detect`    | Finds repeated denials, and privileged routes refused         |
| `publish`        | `sink`      | Keeps the results for the UI                                  |

Each page is one ODL 0.1 batch: a trace of six spans, with heartbeats while the run is alive and a run span when it stops.
The spans name the decisions by id and never carry their content.

The spans go over OTLP/HTTP to `http://host.docker.internal:14318`, where Permguard Admin's ODL receiver listens once it is turned on in Settings › Observability.
The UI shows whether they are delivered.
`ODL_OTLP_ENDPOINT` sends them elsewhere, and an empty value turns the export off.

## Ports

Every port is on the host's loopback, each Permguard port being its usual one plus 10000, so the example runs beside a Permguard already on the usual ones.
On the lab only the UI's port is the example's: the Planes are the lab's.

|    Port | Service                    | Variable                   |
| ------: | -------------------------- | -------------------------- |
| `18000` | The UI                     | `APP_PORT`                 |
| `15443` | Permguard Host (discovery) | `PERMGUARD_HOST_PORT`      |
| `16443` | Permguard Control Plane    | `PERMGUARD_CONTROL_PORT`   |
| `17443` | Permguard Data Plane       | `PERMGUARD_DATA_PORT`      |
| `18443` | Permguard Authority Plane  | `PERMGUARD_AUTHORITY_PORT` |

`SPIRE_VERSION` (default `1.16.0`) and `PERMGUARD_VERSION` (default `0.4.1`) choose the releases, and `PERMGUARD_IMAGE` and `PERMGUARD_CLI_IMAGE` name other images of Permguard's all-in-one and command line, a local build for instance; on the lab, `LAB_PERMGUARD_VERSION` (default `0.4.1`) chooses the CLI `permguard-setup` runs, which must be the lab's release.

With `task up:all`, read the decision logs from the host with the `permguard` CLI, the Control Plane `default` proved under the CA of Permguard's volume:

```sh
docker compose cp permguard:/var/lib/permguard/tls/ca.pem ./permguard-ca.pem
CP=permguard://cluster.local/global/local-region/platform/control-plane/default
permguard --tls-ca-file permguard-ca.pem --control-plane "$CP" --control-endpoint https://localhost:16443 \
  decisions list --zone shop --ledger shop-bff
permguard --tls-ca-file permguard-ca.pem --control-plane "$CP" --control-endpoint https://localhost:16443 \
  decisions list --zone shop --ledger orders-api
```

With `task up:admin`, Permguard Admin shows them, in the lab's zone.
