#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Configures Keycloak 26.5+ for SPIFFE Federated Client Authentication:
#   1. creates the `permguard-demo` realm;
#   2. creates the `spire-demo` Identity Provider (providerId: `spiffe`) pointing at SPIRE's bundle;
#   3. creates realm roles (`permguard:evaluator`, `orders:read`, `orders:write`);
#   4. creates the `demo-api` client authenticated via `federated-jwt` mapped to
#      `spiffe://permguard.demo/global/local-region/platform/identity-pool/default/workload/demo-api` with Service Account enabled and roles assigned.

set -euo pipefail

KC_URL="${KEYCLOAK_URL:-http://keycloak:8080}"
KC_ADMIN="${KEYCLOAK_ADMIN:-admin}"
KC_PASS="${KEYCLOAK_ADMIN_PASSWORD:-admin}"
REALM="${KEYCLOAK_REALM:-permguard-demo}"
TRUST_DOMAIN="${TRUST_DOMAIN:-permguard.demo}"
BUNDLE_URL="${SPIFFE_BUNDLE_URL:-http://spire-bundle:8085/bundle.json}"
IDP_ALIAS="spire-demo"
CLIENT_ID="demo-api"
WORKLOAD_SPIFFE_ID="spiffe://${TRUST_DOMAIN}/global/local-region/platform/identity-pool/default/workload/demo-api"

log() { printf '%s keycloak-setup: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }

deadline=$((SECONDS + 180))
until curl -fsS "${KC_URL}/realms/master/.well-known/openid-configuration" >/dev/null 2>&1; do
    [ "${SECONDS}" -lt "${deadline}" ] || { log "Keycloak never became ready"; exit 1; }
    sleep 2
done
log "Keycloak is ready at ${KC_URL}"

TOKEN="$(curl -fsS -X POST "${KC_URL}/realms/master/protocol/openid-connect/token" \
    -d "grant_type=password" \
    -d "client_id=admin-cli" \
    -d "username=${KC_ADMIN}" \
    -d "password=${KC_PASS}" | jq -er '.access_token')"

kc_api() {
    local method="$1" path="$2"
    shift 2
    curl -fsS -X "${method}" "${KC_URL}${path}" \
        -H "Authorization: Bearer ${TOKEN}" \
        -H "Content-Type: application/json" \
        "$@"
}

# 1. Realm
if ! curl -fsS -H "Authorization: Bearer ${TOKEN}" "${KC_URL}/admin/realms/${REALM}" >/dev/null 2>&1; then
    kc_api POST "/admin/realms" -d "$(jq -nc --arg r "${REALM}" '{
        realm: $r,
        enabled: true,
        displayName: "Permguard SPIFFE Demo",
        accessTokenLifespan: 300
    }')"
    log "created realm ${REALM}"
else
    log "realm ${REALM} already exists"
fi

# 2. SPIFFE Identity Provider
IDP_PAYLOAD="$(jq -nc \
    --arg alias "${IDP_ALIAS}" \
    --arg td "spiffe://${TRUST_DOMAIN}" \
    --arg bundle "${BUNDLE_URL}" '{
    alias: $alias,
    displayName: "SPIRE Trust Domain (permguard.demo)",
    providerId: "spiffe",
    enabled: true,
    config: {
        trustDomain: $td,
        bundleEndpoint: $bundle
    }
}')"

if curl -fsS -H "Authorization: Bearer ${TOKEN}" "${KC_URL}/admin/realms/${REALM}/identity-provider/instances/${IDP_ALIAS}" >/dev/null 2>&1; then
    kc_api PUT "/admin/realms/${REALM}/identity-provider/instances/${IDP_ALIAS}" -d "${IDP_PAYLOAD}"
    log "updated SPIFFE IdP ${IDP_ALIAS} (bundle=${BUNDLE_URL})"
else
    kc_api POST "/admin/realms/${REALM}/identity-provider/instances" -d "${IDP_PAYLOAD}"
    log "created SPIFFE IdP ${IDP_ALIAS} (bundle=${BUNDLE_URL})"
fi

# 3. Realm roles for the demo workload
for role in "permguard:evaluator" "orders:read" "orders:write"; do
    if ! curl -fsS -H "Authorization: Bearer ${TOKEN}" "${KC_URL}/admin/realms/${REALM}/roles/${role}" >/dev/null 2>&1; then
        kc_api POST "/admin/realms/${REALM}/roles" -d "$(jq -nc --arg name "${role}" '{name: $name, description: ("Demo role " + $name)}')"
        log "created role ${role}"
    fi
done

# 4. Client with Federated JWT (SPIFFE) client authentication + Service Account
CLIENT_PAYLOAD="$(jq -nc \
    --arg cid "${CLIENT_ID}" \
    --arg idp "${IDP_ALIAS}" \
    --arg sub "${WORKLOAD_SPIFFE_ID}" '{
    clientId: $cid,
    name: "Demo API (SPIFFE Federated)",
    enabled: true,
    protocol: "openid-connect",
    publicClient: false,
    standardFlowEnabled: false,
    directAccessGrantsEnabled: false,
    serviceAccountsEnabled: true,
    clientAuthenticatorType: "federated-jwt",
    attributes: {
        "jwt.credential.issuer": $idp,
        "jwt.credential.sub": $sub
    }
}')"

EXISTING_UUID="$(kc_api GET "/admin/realms/${REALM}/clients?clientId=${CLIENT_ID}" | jq -r '.[0].id // empty')"
if [ -n "${EXISTING_UUID}" ]; then
    kc_api PUT "/admin/realms/${REALM}/clients/${EXISTING_UUID}" -d "${CLIENT_PAYLOAD}"
    CLIENT_UUID="${EXISTING_UUID}"
    log "updated client ${CLIENT_ID} (${CLIENT_UUID}) -> ${WORKLOAD_SPIFFE_ID}"
else
    kc_api POST "/admin/realms/${REALM}/clients" -d "${CLIENT_PAYLOAD}"
    CLIENT_UUID="$(kc_api GET "/admin/realms/${REALM}/clients?clientId=${CLIENT_ID}" | jq -er '.[0].id')"
    log "created client ${CLIENT_ID} (${CLIENT_UUID}) -> ${WORKLOAD_SPIFFE_ID}"
fi

# 5. Assign realm roles to the client's service account user
SA_USER_ID="$(kc_api GET "/admin/realms/${REALM}/clients/${CLIENT_UUID}/service-account-user" | jq -er '.id')"
ROLES_JSON="$(jq -nc '[]')"
for role in "permguard:evaluator" "orders:read" "orders:write"; do
    ROLE_OBJ="$(kc_api GET "/admin/realms/${REALM}/roles/${role}")"
    ROLES_JSON="$(jq -nc --argjson arr "${ROLES_JSON}" --argjson item "${ROLE_OBJ}" '$arr + [$item]')"
done
kc_api POST "/admin/realms/${REALM}/users/${SA_USER_ID}/role-mappings/realm" -d "${ROLES_JSON}"
log "assigned roles [permguard:evaluator, orders:read, orders:write] to service account of ${CLIENT_ID}"

# 6. Protocol mapper: include the workload's SPIFFE ID as a custom `spiffe_id` claim in access tokens
MAPPER_NAME="spiffe-id-claim"
MAPPER_PAYLOAD="$(jq -nc \
    --arg name "${MAPPER_NAME}" \
    --arg spiffe_id "${WORKLOAD_SPIFFE_ID}" '{
    name: $name,
    protocol: "openid-connect",
    protocolMapper: "oidc-hardcoded-claim-mapper",
    consentRequired: false,
    config: {
        "claim.name": "spiffe_id",
        "claim.value": $spiffe_id,
        "jsonType.label": "String",
        "id.token.claim": "false",
        "access.token.claim": "true",
        "userinfo.token.claim": "false",
        "access.tokenResponse.claim": "false",
        "introspection.token.claim": "true"
    }
}')"

EXISTING_MAPPER_ID="$(kc_api GET "/admin/realms/${REALM}/clients/${CLIENT_UUID}/protocol-mappers/models" \
    | jq -r --arg name "${MAPPER_NAME}" '.[] | select(.name == $name) | .id' | head -n 1)"
if [ -n "${EXISTING_MAPPER_ID}" ]; then
    kc_api PUT "/admin/realms/${REALM}/clients/${CLIENT_UUID}/protocol-mappers/models/${EXISTING_MAPPER_ID}" \
        -d "$(jq -nc --arg id "${EXISTING_MAPPER_ID}" --argjson m "${MAPPER_PAYLOAD}" '$m + {id: $id}')"
    log "updated protocol mapper ${MAPPER_NAME} (spiffe_id=${WORKLOAD_SPIFFE_ID})"
else
    kc_api POST "/admin/realms/${REALM}/clients/${CLIENT_UUID}/protocol-mappers/models" -d "${MAPPER_PAYLOAD}"
    log "created protocol mapper ${MAPPER_NAME} (spiffe_id=${WORKLOAD_SPIFFE_ID})"
fi
