#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# `docker compose` with the Compose file of the mode the example runs in: docker-compose.admin.yml
# while its SPIRE agent of `task up:admin` exists, docker-compose.yml otherwise.

set -euo pipefail
cd "$(dirname "$0")/.."

file=docker-compose.yml
if [ -n "$(docker ps -aq --filter label=com.docker.compose.project=permguard-spiffe \
    --filter label=com.docker.compose.service=shop-spire-agent)" ]; then
    file=docker-compose.admin.yml
fi
exec docker compose -f "${file}" "$@"
