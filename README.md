<!-- Copyright (c) 2022 Nitro Agility S.r.l. -->
<!-- SPDX-License-Identifier: Apache-2.0 -->

# Permguard examples

Each folder is one example that runs on its own with Docker Compose.
The root [Taskfile](Taskfile.yml) starts and removes each one by name, and the [Makefile](Makefile) beside it does the same with `make`.

| Example                                 | What it shows                                                                                                 | Start                                                                                    | Remove                       |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- | ---------------------------- |
| [`permguard-spiffe`](permguard-spiffe/) | A BFF and an orders API that each ask Permguard in Cedar and Rego, SPIFFE workloads, an ODL decision pipeline | `task up-permguard-spiffe`, or `task up-permguard-spiffe-admin` on Permguard Admin's lab | `task down-permguard-spiffe` |
