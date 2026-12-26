#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Prepares Permguard for the example. The zone holds two ledgers, one per service that asks
# Permguard: `shop-bff` (the BFF's coarse check) and `orders-api` (the API's fine check). For each
# ledger, from /opt/policies/<ledger>:
#   1. its policies, with the example's SPIFFE IDs, proved offline: every user × route × engine of
#      its matrix;
#   2. the zone and the ledger, created when missing;
#   3. its policies applied through a remote pinned to the Control Plane's Host identity;
#   4. the names of its policies by id, and the policies as published, for the services: the Data
#      Plane names a policy by its id.
# In `task up:admin` also:
#   5. each service's identity, a workload of type `application` in the identity pool `default`,
#      `…/platform/identity-pool/default/workload/<service>`, which the lab's SPIFFE Identity Source
#      maps its SVID to, given `evaluator` on the zone at the Data Plane it asks, and nothing else.
#
# The two ways the example runs, by `PERMGUARD_MODE`:
#   all     its own all-in-one, Permguard 0.4.1: its Control Plane proved under the volume's CA, its
#           Data Plane in clear, the development grants, no credential; the Host identity
#           `permguard-init` provisioned
#   admin   the cluster of Permguard Admin's lab: every Plane proved under the lab's CA, the
#           operator's certificate, the Control Plane's Host identity from `spiffe.json`
#
# Every identifier is a Permguard ID of the tenant `platform`: the Control Plane `default` of
# `permguard://cluster.local/global/local-region/platform`, the zone's ledgers under
# `tenants/platform`, the selectors under `plane/<plane>/tenant/platform`.
#
# Safe to run again: an existing zone or ledger is kept, a right set again is the same right, and
# applying unchanged policies changes nothing.

set -euo pipefail

mode="${PERMGUARD_MODE:-all}"
zone="${PERMGUARD_ZONE:-shop}"
control="${PERMGUARD_CONTROL_URL:-https://localhost:6443}"
# The SPIFFE IDs the policies name: the example's own trust domain, or the lab's workload prefix.
# Either way a workload's SPIFFE ID is its Permguard ID's path under the trust domain.
example_prefix="spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/"
spiffe_prefix="${SPIFFE_PREFIX:-${example_prefix}}"
# Each ledger, and the service that asks it.
ledgers=(shop-bff orders-api)
declare -A messages=([shop-bff]="shop BFF policy" [orders-api]="orders API route policies")
shared=/run/permguard

log() { printf '%s permguard-setup: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }
fail() {
    log "$*"
    exit 1
}

# The CLI as the mode asks. `pgw` for a workspace's commands, which reach the Control Plane through
# the workspace's remote; `pg` for the Control Plane's own; `remote` adds the workspace's remote,
# pinned to the Control Plane's Host identity, never to whatever the network presents; `ref` is the
# remote ledger a workspace checks out.
case "${mode}" in
all)
    # Under the development grants, no credential: every Plane proved under the volume's CA, the
    # server's network shared, so each is reached by the name its development certificate holds.
    ca=/var/lib/permguard/tls/ca.pem
    deadline=$((SECONDS + 180))
    until [ -s "${ca}" ]; do
        [ "${SECONDS}" -lt "${deadline}" ] || fail "Permguard never wrote its CA, ${ca}"
        sleep 1
    done
    cp "${ca}" "${shared}/ca.pem.tmp"
    chmod 0644 "${shared}/ca.pem.tmp"
    mv "${shared}/ca.pem.tmp" "${shared}/ca.pem"
    base="permguard://cluster.local/global/local-region/platform"
    control_plane="${base}/control-plane/default"
    pgw() {
        permguard -o json --tls-ca-file "${ca}" --platform-anchor "${ca}" \
            --platform "${base}/platform-plane" --platform-endpoint https://localhost:11443 "$@"
    }
    pg() { pgw --control-plane "${control_plane}" --control-endpoint "${control}" "$@"; }
    remote() {
        pgw -w "$1" remote add origin "${control_plane}" --url "${control}" --identity "$(cat "${shared}/identity")"
    }
    ;;
admin)
    # As the lab's operator, every Plane proved under the lab's CA before anything is sent, the
    # Control Plane named by its identifier.
    control_plane="${PERMGUARD_CONTROL_PLANE:?the Control Plane identifier, from spiffe.json}"
    pgw() {
        permguard -o json --tls-ca-file "${PERMGUARD_CA_FILE:?}" --platform-anchor "${PERMGUARD_CA_FILE}" \
            --platform "${PERMGUARD_PLATFORM:?}" --platform-endpoint "${PERMGUARD_PLATFORM_URL:?}" \
            --credential-cert "${PERMGUARD_OPERATOR_CERT:?}" --credential-key "${PERMGUARD_OPERATOR_KEY:?}" "$@"
    }
    pg() { pgw --control-plane "${control_plane}" --control-endpoint "${control}" "$@"; }
    remote() {
        pgw -w "$1" remote add origin "${control_plane}" --url "${control}" \
            --identity "${PERMGUARD_CONTROL_IDENTITY:?the Control Plane Host identity, from spiffe.json}"
    }
    ;;
*) fail "PERMGUARD_MODE is all or admin, not ${mode}" ;;
esac
ref() { printf 'origin/tenants/platform/profile/native/zones/%s/ledgers/%s' "${zone}" "$1"; }

scratch="$(mktemp -d)"
trap 'rm -rf "${scratch}"' EXIT

# The policies as they are published: the example's SPIFFE IDs rewritten under the mode's prefix.
published="${scratch}/published"
cp -R /opt/policies/. "${published}"
find "${published}" -type f -exec sed -i "s#${example_prefix}#${spiffe_prefix}#g" {} +

# 1. Offline, before anything is published: the same engines and decision algebra as the Data Plane.
for ledger in "${ledgers[@]}"; do
    proving="${scratch}/proving-${ledger}"
    cp -R "${published}/${ledger}/." "${proving}"
    cases="$(SPIFFE_PREFIX="${spiffe_prefix}" policy-matrix.sh "${proving}" "${ledger}")"
    permguard -w "${proving}" init >/dev/null
    report="${scratch}/report-${ledger}.txt"
    permguard -w "${proving}" test >"${report}" 2>&1 ||
        fail "the ${ledger} policies do not decide what the matrix says: $(grep -v '^ *ok' "${report}")"
    log "the ${ledger} policies decide all ${cases} cases of the matrix, in Cedar, in Rego and in both"
done

# The Control Plane answers once it serves: its Host's Planes are ready.
deadline=$((SECONDS + 180))
until answer="$(pg zones list 2>&1)"; do
    [ "${SECONDS}" -lt "${deadline}" ] || fail "the Control Plane does not answer: ${answer}"
    sleep 2
done
log "the Control Plane ${control} answers"

# 2. The zone.
if jq -e --arg zone "${zone}" '.zones[] | select(.name == $zone)' >/dev/null <<<"${answer}"; then
    log "zone ${zone} exists"
else
    pg zones create "${zone}" >/dev/null
    log "zone ${zone} created"
fi
zone_id="$(pg zones list | jq -er --arg zone "${zone}" '.zones[] | select(.name == $zone) | .id')"

names="{}"
for ledger in "${ledgers[@]}"; do
    # 2. The ledger.
    if pg ledgers list --zone "${zone}" | jq -e --arg ledger "${ledger}" '.ledgers[] | select(.name == $ledger)' >/dev/null; then
        log "ledger ${zone}/${ledger} exists"
    else
        pg ledgers create "${ledger}" --zone "${zone}" >/dev/null
        log "ledger ${zone}/${ledger} created"
    fi

    # 3. Its policies, through a remote pinned to the Control Plane's Host identity.
    workspace="${scratch}/workspace-${ledger}"
    cp -R "${published}/${ledger}/." "${workspace}"
    pgw -w "${workspace}" init >/dev/null
    remote "${workspace}" >/dev/null
    pgw -w "${workspace}" checkout "$(ref "${ledger}")" >/dev/null
    pgw -w "${workspace}" apply -m "${messages[${ledger}]}" >/dev/null
    log "policies applied to ${zone}/${ledger}"

    # 4. Each policy's alias and language, by the id the Data Plane names it with: read from the
    # annotations of the workspace's partition trees.
    while read -r digest partition; do
        names="$(permguard -w "${workspace}" objects cat "${digest}" |
            awk -v language="${partition}" '
                $1 == "permguard.policy.alias" { alias = $3 }
                $1 == "permguard.policy.id"    { printf "%s\t%s\t%s\n", $3, alias, language }' |
            jq -R -s --argjson names "${names}" '
                reduce (split("\n")[] | select(length > 0) | split("\t")) as [$id, $alias, $language]
                    ($names; .[$id] = {alias: $alias, language: $language})')"
    done < <(permguard -o json -w "${workspace}" objects list |
        jq -r '.objects[] | select(.kind == "tree" and (.label == "cedar" or .label == "rego")) | "\(.digest) \(.label)"')
done
jq -e 'length > 0' >/dev/null <<<"${names}" || fail "no policy names were found in the workspaces"
jq . <<<"${names}" >"${shared}/policies.json.tmp"
chmod 0644 "${shared}/policies.json.tmp"
mv "${shared}/policies.json.tmp" "${shared}/policies.json"
log "$(jq length <<<"${names}") policy names written for the services"

# 4. The policies as published, for the UI to show beside each decision.
rm -rf "${shared}/policies.tmp"
cp -R "${published}" "${shared}/policies.tmp"
chmod -R a+rX "${shared}/policies.tmp"
rm -rf "${shared}/policies"
mv "${shared}/policies.tmp" "${shared}/policies"

# 5. In the lab, each service decides on the zone with its own SVID's token, and on nothing else:
# an exact identity of its own, a workload of type `application` the lab's SPIFFE Identity Source
# proves by its SVID, given `evaluator` on the zone toward the Data Plane it asks.
if [ "${mode}" = admin ]; then
    for workload in shop-bff orders-api; do
        identifier="${PERMGUARD_WORKLOAD_IDENTIFIERS:?}${workload}"
        if ! pgw authority identities get "${workload}" >/dev/null 2>&1; then
            pgw authority identities create "${workload}" --type application \
                --source "${PERMGUARD_IDENTITY_SOURCE:?the SPIFFE Identity Source of the lab, from spiffe.json}" \
                --subject "${spiffe_prefix}${workload}" \
                --description "permguard-examples: the shop's ${workload}" >/dev/null ||
                fail "the identity ${identifier} was not made"
        fi
        pgw authority identities permissions attach "${workload}" --resource "${PERMGUARD_DATA_PLANE:?}" \
            --permission "evaluator@plane/data/tenant/platform/profile/native/zone/${zone_id}/*" >/dev/null ||
            fail "${identifier} was not given evaluator toward ${PERMGUARD_DATA_PLANE}"
        log "${identifier}: evaluator on zone ${zone} at ${PERMGUARD_DATA_PLANE}"
    done
fi
