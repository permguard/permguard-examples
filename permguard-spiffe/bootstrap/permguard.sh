#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Prepares Permguard for the example, once every plane serves. The zone `shop` holds two ledgers,
# one per service that asks Permguard: `shop-bff` (the BFF's coarse check) and `orders-api` (the
# API's fine check). For each ledger, from /opt/policies/<ledger>:
#   1. its policies proved offline: every user × route × engine of its matrix;
#   2. the zone and the ledger, created when missing;
#   3. its policies applied through a remote pinned to the Host identity `permguard-init`
#      provisioned;
#   4. the names of its policies by id, for the services: the Data Plane names a policy by its id;
#   5. the Data Plane asked once, until it serves the ledger.
#
# Safe to run again: an existing zone or ledger is kept, and applying unchanged policies changes
# nothing.

set -euo pipefail

host_url="${PERMGUARD_HOST_URL:-http://permguard:5443}"
zone="${PERMGUARD_ZONE:-shop}"
# Each ledger, and the caller its service sees: the BFF is called by the browser, the API by the BFF.
ledgers=(shop-bff orders-api)
declare -A callers=([shop-bff]=browser [orders-api]=spiffe://acme-shop.com/shop-bff)
declare -A messages=([shop-bff]="shop BFF policy" [orders-api]="orders API route policies")
# Passed per command rather than exported: a workspace talks to its own remote, and the CLI refuses
# an endpoint from the environment that would contradict it.
control="${PERMGUARD_CONTROL_URL:-http://permguard:6443}"
data="${PERMGUARD_DATA_URL:-http://permguard:7443}"
shared=/run/permguard

log() { printf '%s permguard-setup: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }
fail() {
    log "$*"
    exit 1
}

scratch="$(mktemp -d)"
trap 'rm -rf "${scratch}"' EXIT

# 1. Offline, before anything is published: the same engines and decision algebra as the Data Plane.
for ledger in "${ledgers[@]}"; do
    proving="${scratch}/proving-${ledger}"
    cp -R "/opt/policies/${ledger}/." "${proving}"
    cases="$(policy-matrix.sh "${proving}" "${ledger}")"
    permguard -w "${proving}" init >/dev/null
    report="${scratch}/report-${ledger}.txt"
    permguard -w "${proving}" test >"${report}" 2>&1 ||
        fail "the ${ledger} policies do not decide what the matrix says: $(grep -v '^ *ok' "${report}")"
    log "the ${ledger} policies decide all ${cases} cases of the matrix, in Cedar, in Rego and in both"
done

# Every plane reports `serving` once it is ready.
deadline=$((SECONDS + 180))
until curl -fsS "${host_url}/.well-known/server-configuration" 2>/dev/null |
    jq -e '.planes | length > 0 and all(.[]; .state == "serving")' >/dev/null 2>&1; do
    [ "${SECONDS}" -lt "${deadline}" ] || fail "Permguard never reported every plane serving"
    sleep 2
done
log "every plane is serving"

# 2. The zone.
if permguard -o json --control-endpoint "${control}" zones list | jq -e --arg zone "${zone}" '.zones[] | select(.name == $zone)' >/dev/null; then
    log "zone ${zone} exists"
else
    permguard -o json --control-endpoint "${control}" zones create "${zone}" >/dev/null
    log "zone ${zone} created"
fi

names="{}"
for ledger in "${ledgers[@]}"; do
    # 2. The ledger.
    if permguard -o json --control-endpoint "${control}" ledgers list --zone "${zone}" | jq -e --arg ledger "${ledger}" '.ledgers[] | select(.name == $ledger)' >/dev/null; then
        log "ledger ${zone}/${ledger} exists"
    else
        permguard -o json --control-endpoint "${control}" ledgers create "${ledger}" --zone "${zone}" >/dev/null
        log "ledger ${zone}/${ledger} created"
    fi

    # 3. Its policies, through a remote pinned to the identity `permguard-init` provisioned.
    workspace="${scratch}/workspace-${ledger}"
    cp -R "/opt/policies/${ledger}/." "${workspace}"
    permguard -w "${workspace}" init >/dev/null
    permguard -w "${workspace}" remote add origin "${control}" --identity "$(cat "${shared}/identity")" >/dev/null
    permguard -w "${workspace}" checkout "origin/${zone}/${ledger}" >/dev/null
    permguard -w "${workspace}" apply -m "${messages[${ledger}]}" >/dev/null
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

# 5. The Data Plane mirrors each new head within its interval: one question per ledger until it
# answers. It is recorded like any other decision: each log starts with this readiness check.
for ledger in "${ledgers[@]}"; do
    probe="$(jq -cn --arg zone "${zone}" --arg ledger "${ledger}" --arg caller "${callers[${ledger}]}" \
        '{zone: $zone, ledger: $ledger, subject: {type: "User", id: "readiness-check", properties: {roles: ["customer"]}},
          action: {name: "GET"}, resource: {type: "Route", id: "/api/products"}, context: {caller: $caller}}')"
    deadline=$((SECONDS + 120))
    until curl -fsS -X POST "${data}/access/v1/evaluation" -H 'content-type: application/json' --data "${probe}" 2>/dev/null |
        jq -e '.decision == true' >/dev/null 2>&1; do
        [ "${SECONDS}" -lt "${deadline}" ] || fail "the Data Plane never served ${zone}/${ledger}"
        sleep 2
    done
    log "the Data Plane serves ${zone}/${ledger}"
done
