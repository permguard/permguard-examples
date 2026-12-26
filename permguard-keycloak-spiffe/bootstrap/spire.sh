#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Prepares SPIRE and Keycloak's local HTTPS certificate:
#   1. generates a join token for the Docker agent;
#   2. registers the demo-api workload (`unix:uid:10002`);
#   3. writes the SPIRE trust bundles (PEM + SPIFFE JSON);
#   4. generates a local CA + TLS cert for Keycloak (:8443) so Permguard's OIDC Identity Source
#      can fetch Keycloak's JWKS over HTTPS.

set -euo pipefail

trust_domain="${TRUST_DOMAIN:-permguard.demo}"
agent_id="spiffe://${trust_domain}/agent/docker"
api_spiffe_id="spiffe://${trust_domain}/global/local-region/platform/identity-pool/default/workload/demo-api"
out=/run/spire/bootstrap
kc_tls=/etc/keycloak-tls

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

if [ ! -s "${kc_tls}/kc-server.pem" ]; then
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 \
        -subj "/CN=Permguard Demo Keycloak CA" \
        -addext "basicConstraints=critical,CA:TRUE" \
        -addext "keyUsage=critical,keyCertSign,cRLSign" \
        -keyout "${kc_tls}/kc-ca.key" -out "${kc_tls}/kc-ca.pem" 2>/dev/null
    openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes \
        -subj "/CN=keycloak" \
        -keyout "${kc_tls}/kc-server.key" -out "${kc_tls}/kc-server.csr" 2>/dev/null
    printf 'subjectAltName=DNS:keycloak,DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n' >"${kc_tls}/kc-server.ext"
    openssl x509 -req -in "${kc_tls}/kc-server.csr" \
        -CA "${kc_tls}/kc-ca.pem" -CAkey "${kc_tls}/kc-ca.key" -CAcreateserial \
        -days 365 -extfile "${kc_tls}/kc-server.ext" \
        -out "${kc_tls}/kc-server.pem" 2>/dev/null
    chmod 644 "${kc_tls}/kc-ca.pem" "${kc_tls}/kc-server.pem" "${kc_tls}/kc-server.key"
    rm -f "${kc_tls}/kc-server.csr" "${kc_tls}/kc-server.ext" "${kc_tls}/kc-ca.key" "${kc_tls}/kc-ca.srl"
    log "generated Keycloak local HTTPS certificate (${kc_tls}/kc-server.pem)"
fi
