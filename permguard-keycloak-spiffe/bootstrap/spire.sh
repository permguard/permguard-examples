#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Prepares SPIRE for the example:
#   1. generates a join token for the Docker agent;
#   2. registers the demo-api workload (`unix:uid:10002`);
#   3. writes the trust bundle (PEM for the agent, SPIFFE JSON bundle for Keycloak).

set -euo pipefail

trust_domain="${TRUST_DOMAIN:-permguard.demo}"
agent_id="spiffe://${trust_domain}/agent/docker"
api_spiffe_id="spiffe://${trust_domain}/workload/demo-api"
out=/run/spire/bootstrap

log() { printf '%s spire-bootstrap: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }

deadline=$((SECONDS + 120))
until spire-server healthcheck >/dev/null 2>&1; do
    [ "${SECONDS}" -lt "${deadline}" ] || { log "SPIRE Server never became healthy"; exit 1; }
    sleep 1
done

token="$(spire-server token generate -spiffeID "${agent_id}" -ttl 600 -output json | jq -er '.value')"
(umask 077 && printf '%s' "${token}" >"${out}/join-token")
log "join token issued for ${agent_id}"

existing="$(spire-server entry show -spiffeID "${api_spiffe_id}" -output json | jq '.entries // [] | length')"
if [ "${existing}" -eq 0 ]; then
    spire-server entry create \
        -parentID "${agent_id}" \
        -spiffeID "${api_spiffe_id}" \
        -selector "unix:uid:10002" >/dev/null
    log "registered ${api_spiffe_id} (unix:uid:10002) under ${agent_id}"
else
    log "${api_spiffe_id} is already registered"
fi

spire-server bundle show -format pem >"${out}/bundle.pem.tmp"
mv "${out}/bundle.pem.tmp" "${out}/bundle.pem"
spire-server bundle show -format spiffe >"${out}/bundle.json.tmp"
mv "${out}/bundle.json.tmp" "${out}/bundle.json"
log "trust bundles written for ${trust_domain}"
