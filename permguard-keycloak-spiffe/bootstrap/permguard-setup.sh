#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Configures Permguard (permguard:local) at startup:
#   1. waits for Permguard's development TLS authority and Platform Plane;
#   2. registers Keycloak (`https://keycloak:8443/realms/permguard-demo`) as an OIDC Identity Source,
#      Keycloak's CA as its `tls.anchor`, trusted for that source's fetches alone;
#   3. creates the `demo-api` workload identity mapped from Keycloak's `spiffe_id` claim and grants it
#      Data Plane `evaluator` permission;
#   4. creates zone `commerce` + ledger `orders` and pushes the Cedar policy;
#   5. copies Permguard's CA certificate to `/run/permguard-tls/ca.pem` for `demo-api`.

set -euo pipefail

TLS_DIR="/var/lib/permguard/tls"
OUT_TLS="/run/permguard-tls"
KC_ISSUER="${KEYCLOAK_ISSUER:-https://keycloak:8443/realms/permguard-demo}"
KC_CA="${KEYCLOAK_CA_FILE:-/etc/keycloak-tls/kc-ca.pem}"
WORKLOAD_SPIFFE_ID="spiffe://${TRUST_DOMAIN:-permguard.demo}/global/local-region/platform/identity-pool/default/workload/demo-api"

# Community's defaults: the org `cluster.local`, the partition `global`, the region `local-region`, the
# tenant `platform`, the Control and Data Plane `default` as the configuration names them, and the
# identity pool `default`, which holds the workload.
PARTITION="permguard://cluster.local/global/local-region/platform"
POOL="${PARTITION}/identity-pool/default"
PLATFORM="${PARTITION}/platform-plane"
CONTROL_PLANE="${PARTITION}/control-plane/default"
DATA_PLANE="${PARTITION}/data-plane/default"

log() { printf '%s permguard-setup: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }

deadline=$((SECONDS + 120))
until [ -s "${TLS_DIR}/ca.pem" ] && [ -s "${TLS_DIR}/administrator.pem" ] && [ -s "${TLS_DIR}/administrator.key" ]; do
    [ "${SECONDS}" -lt "${deadline}" ] || { log "Permguard TLS files never appeared"; exit 1; }
    sleep 1
done

cp "${TLS_DIR}/ca.pem" "${OUT_TLS}/ca.pem.tmp"
chmod 644 "${OUT_TLS}/ca.pem.tmp"
mv "${OUT_TLS}/ca.pem.tmp" "${OUT_TLS}/ca.pem"

until permguard --platform-endpoint https://localhost:11443 --platform "${PLATFORM}" \
    --platform-anchor "${TLS_DIR}/ca.pem" --tls-ca-file "${TLS_DIR}/ca.pem" \
    platform show >/dev/null 2>&1; do
    [ "${SECONDS}" -lt "${deadline}" ] || { log "Permguard discovery never became ready"; exit 1; }
    sleep 1
done
log "Permguard is ready"

PLATFORM_FLAGS=(
    --platform-endpoint https://localhost:11443
    --platform "${PLATFORM}"
    --platform-anchor "${TLS_DIR}/ca.pem"
    --tls-ca-file "${TLS_DIR}/ca.pem"
)

admin() {
    permguard "${PLATFORM_FLAGS[@]}" \
        --credential-cert "${TLS_DIR}/administrator.pem" \
        --credential-key "${TLS_DIR}/administrator.key" \
        "$@"
}

# The Platform Plane may answer before the Authority Plane listens: wait until the administrator gets a token.
until admin authority whoami >/dev/null 2>&1; do
    [ "${SECONDS}" -lt "${deadline}" ] || { log "Permguard's Authority Plane never issued the administrator a token"; exit 1; }
    sleep 1
done

# 1. Administrator permissions for Control Plane & Host
DISCOVERY="$(permguard --tls-ca-file "${TLS_DIR}/ca.pem" discover http://localhost:5443 || true)"
HOST_ID="$(printf '%s\n' "${DISCOVERY}" | sed -n 's/^  host: *\([0-9a-f-]*\)$/\1/p' | head -n 1)"
HOST="${PARTITION}/host/${HOST_ID}"

NATIVE="plane/control/tenant/platform/profile/native/*"
admin authority identities permissions attach administrator \
    --resource "${HOST}" --permission "operator@host" >/dev/null 2>&1 || true
admin authority identities permissions attach administrator \
    --resource "${CONTROL_PLANE}" \
    --permission "zone-manager@plane/control/*" \
    --permission "ledger-manager@${NATIVE}" \
    --permission "ledger-pusher@${NATIVE}" \
    --permission "evidence-reader@${NATIVE}" >/dev/null 2>&1 || true

# 2. Register Keycloak as an OIDC Identity Source of type `application` (maps Keycloak's `spiffe_id` claim -> the
#    workload's Permguard ID in the pool `default`): it vouches for workloads of type `application` only.
OIDC_FILE="/tmp/keycloak-oidc.yml"
cat >"${OIDC_FILE}" <<EOF
name: keycloak
kind: oidc
issuer: ${KC_ISSUER}
audience: account
# Keycloak's own CA, read by the CLI and sent as the source's `tls.anchor.pem`: Permguard verifies
# Keycloak's discovery document and JWKS under it alone, never under its platform roots.
tls:
  anchor:
    file: ${KC_CA}
algorithms:
  - RS256
claim: spiffe_id
max_lifetime: 10m
map:
  - subject: "spiffe://${TRUST_DOMAIN:-permguard.demo}/global/local-region/platform/identity-pool/default/workload/{name}"
    permguard: "${POOL}/workload/{name}"
EOF

if admin authority identity-sources get keycloak >/dev/null 2>&1; then
    admin authority identity-sources update --file "${OIDC_FILE}" >/dev/null
    log "updated OIDC Identity Source 'keycloak' (issuer=${KC_ISSUER})"
else
    admin authority identity-sources create --file "${OIDC_FILE}" --type application
    log "created OIDC Identity Source 'keycloak' (issuer=${KC_ISSUER})"
fi

# 3. Create `demo-api`, a workload of type `application` in the pool `default` + attach Data Plane evaluator permission
if ! admin authority identities get demo-api >/dev/null 2>&1; then
    admin authority identities create demo-api --type application \
        --source keycloak \
        --subject "${WORKLOAD_SPIFFE_ID}" \
        --description "Demo API attested by SPIRE and federated via Keycloak OIDC" >/dev/null
    log "created identity demo-api -> ${WORKLOAD_SPIFFE_ID}"
else
    log "identity demo-api already exists"
fi

admin authority identities permissions attach demo-api \
    --resource "${PARTITION}/data-plane/" \
    --permission "evaluator@plane/data/tenant/platform/profile/native/*" >/dev/null 2>&1 || true
log "attached Data Plane evaluator permission to demo-api"

# 4. Create zone `commerce`, ledger `orders`, and push the Cedar policy
control() {
    admin --control-plane "${CONTROL_PLANE}" --control-endpoint https://localhost:6443 "$@"
}

control zones create commerce >/dev/null 2>&1 || true
control ledgers create --zone commerce orders >/dev/null 2>&1 || true

IDENTITY="$(admin --host-endpoint https://localhost:5444 -o json host identity show --host "${HOST}" | jq -er '.first_fingerprint')"

WORK="/tmp/orders-ws"
rm -rf "${WORK}"
mkdir -p "${WORK}"

ws() { admin -w "${WORK}" "$@"; }
ws init orders --language cedar >/dev/null
rm -f "${WORK}/manifest.yml" "${WORK}/manifest.json"
ws remote add origin "${CONTROL_PLANE}" --url https://localhost:6443 --identity "${IDENTITY}" >/dev/null
ws checkout origin/tenants/platform/profile/native/zones/commerce/ledgers/orders >/dev/null
rm -rf "${WORK}/cedar"
cp -R /etc/permguard-policy/. "${WORK}/"
ws validate >/dev/null
ws plan >/dev/null
ws apply -m "demo orders cedar policy" >/dev/null
log "pushed Cedar policy to commerce/orders ledger"
