<!-- Copyright (c) 2022 Nitro Agility S.r.l. -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Permguard examples

Each folder is one example that runs on its own with Docker Compose.
The root [Taskfile](Taskfile.yml) starts and removes each one by name, and the [Makefile](Makefile) beside it does the same with `make`.

| Example                                                   | What it shows                                                                                                                                             | Start                                                                                    | Remove                                |
| --------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- | ------------------------------------- |
| [`permguard-spiffe`](permguard-spiffe/)                   | A BFF and an orders API that each ask Permguard in Cedar and Rego, SPIFFE workloads, an ODL decision pipeline                                             | `task up-permguard-spiffe`, or `task up-permguard-spiffe-admin` on Permguard Admin's lab | `task down-permguard-spiffe`          |
| [`permguard-keycloak-spiffe`](permguard-keycloak-spiffe/) | Zero-secret workload federation: SPIRE SVID → Keycloak `jwt-spiffe` → Permguard Authority OIDC + RFC 9449 DPoP → Data Plane Cedar PDP (`PERMIT`/`DENY`/401) | `task up-permguard-keycloak-spiffe`                                                      | `task down-permguard-keycloak-spiffe` |

## Interactive Static Site (GitHub Pages)

Every example can also be explored in the browser without Docker via a generated static multi-example site backed by real snapshots captured from a live Permguard stack (`site-gen/`):

```bash
task site          # Build the static multi-example site into ./site/
task site:serve    # Build and preview locally on http://127.0.0.1:18200
task site:capture  # Refresh the permguard-keycloak-spiffe snapshot from a live stack
```

The [GitHub Pages workflow](.github/workflows/pages.yml) builds `./site/` and publishes it automatically on every push to `main` (requires **Settings → Pages → Source: GitHub Actions**).
