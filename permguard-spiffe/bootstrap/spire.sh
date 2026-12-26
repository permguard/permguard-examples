#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Prepares SPIRE for the example, once the server is healthy:
#   1. a join token for the agent, with the agent's SPIFFE ID as its alias;
#   2. the registration entries of the two workloads, each matched by the Unix user it runs as:
#      the shop BFF (uid 10001) and the orders API (uid 10002);
#   3. the server's trust bundle, which the agent verifies its first connection with.
# The token and the bundle go to the volume the agent reads its configuration from.
#
# Safe to run again: an entry is created only when missing; a new token is issued every time.

set -euo pipefail

trust_domain="${TRUST_DOMAIN:-acme-shop.com}"
agent_id="spiffe://${trust_domain}/agent/docker"
# Each workload: its SPIFFE ID's path, and the Unix user its container runs as.
workloads=("shop-bff:10001" "orders-api:10002")
out=/run/spire/bootstrap

log() { printf '%s spire-bootstrap: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }

deadline=$((SECONDS + 120))
until spire-server healthcheck >/dev/null 2>&1; do
    [ "${SECONDS}" -lt "${deadline}" ] || { log "the SPIRE Server never became healthy"; exit 1; }
    sleep 1
done

token="$(spire-server token generate -spiffeID "${agent_id}" -ttl 600 -output json | jq -er '.value')"
(umask 077 && printf '%s' "${token}" >"${out}/join-token")
log "join token issued for ${agent_id}"

for workload in "${workloads[@]}"; do
    id="spiffe://${trust_domain}/global/local-region/platform/identity-pool/default/workload/${workload%%:*}"
    uid="${workload##*:}"
    existing="$(spire-server entry show -spiffeID "${id}" -output json | jq '.entries // [] | length')"
    if [ "${existing}" -eq 0 ]; then
        spire-server entry create -parentID "${agent_id}" -spiffeID "${id}" -selector "unix:uid:${uid}" >/dev/null
        log "registered ${id} (unix:uid:${uid}) under ${agent_id}"
    else
        log "${id} is already registered"
    fi
done

spire-server bundle show -format pem >"${out}/bundle.pem.tmp"
mv "${out}/bundle.pem.tmp" "${out}/bundle.pem"
log "trust bundle of ${trust_domain} written"
