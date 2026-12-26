#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Writes a ledger's whole decision matrix as `permguard test` cases into its workspace: every user ×
# every route × every engine (Cedar, Rego, both). The expected answers are the tables below, written
# once: the Cedar and the Rego policies must both give them.
#
#   shop-bff     the coarse check: a user with any of the shop's roles may use the shop; the BFF
#                asks it with the browser as the caller.
#   orders-api   the fine check: who may call which route, and only from the shop BFF's workload,
#                plus a call from a workload that is not the shop BFF.
#
#   policy-matrix.sh <workspace> <ledger>

set -euo pipefail

workspace="${1:?the workspace to write the cases into}"
ledger="${2:?the ledger: shop-bff or orders-api}"
# The SPIFFE IDs the published policies name: the example's trust domain, or the lab's prefix.
prefix="${SPIFFE_PREFIX:-spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/}"
bff="${prefix}shop-bff"
case "${ledger}" in
shop-bff) caller=browser ;;
orders-api) caller="${bff}" ;;
*) echo "no matrix for the ledger ${ledger}" >&2 && exit 1 ;;
esac

# The users of the example, as their tokens name them, and their roles.
declare -A roles=([alice]='"customer"' [bob]='"support"' [carol]='"admin"' [dave]='')
users=(alice bob carol dave)
routes=("GET /api/products" "GET /api/orders" "POST /api/orders" "POST /api/orders/{id}/refund"
    "DELETE /api/orders/{id}" "GET /api/reports/sales")

# Who may call what: the tables the policies implement.
permitted() { # user, route
    if [ "${ledger}" = shop-bff ]; then
        [ "$1" != dave ]
        return
    fi
    case "$1|$2" in
    "dave|"*) return 1 ;;
    *"|GET /api/products" | *"|GET /api/orders") return 0 ;;
    "alice|POST /api/orders" | "carol|POST /api/orders") return 0 ;;
    "bob|POST /api/orders/{id}/refund" | "carol|POST /api/orders/{id}/refund") return 0 ;;
    "carol|DELETE /api/orders/{id}" | "carol|GET /api/reports/sales") return 0 ;;
    *) return 1 ;;
    esac
}

request() { # file, profile, user, roles, method, route, caller
    printf '{"profile":"%s","subject":{"type":"User","id":"%s","properties":{"roles":[%s]}},"action":{"name":"%s"},"resource":{"type":"Route","id":"%s"},"context":{"caller":"%s"}}\n' \
        "$2" "$3" "$4" "$5" "$6" "$7" >"$1"
}

mkdir -p "${workspace}/requests" "${workspace}/tests"
cases="${workspace}/tests/matrix.yml"
: >"${cases}"
grep -qx '/requests/' "${workspace}/.permguardignore" 2>/dev/null ||
    printf '/requests/\n/tests/\n' >>"${workspace}/.permguardignore"

n=0
for profile in cedar rego default; do
    for user in "${users[@]}"; do
        for route in "${routes[@]}"; do
            n=$((n + 1))
            request "${workspace}/requests/case-${n}.json" "${profile}" "${user}" "${roles[${user}]}" \
                "${route%% *}" "${route#* }" "${caller}"
            if permitted "${user}" "${route}"; then expect=permit; else expect=deny; fi
            printf -- '- { name: "%s %s %s", request: ../requests/case-%d.json, expect: { decision: %s } }\n' \
                "${profile}" "${user}" "${route}" "${n}" "${expect}" >>"${cases}"
        done
    done
    [ "${ledger}" = orders-api ] || continue
    n=$((n + 1))
    request "${workspace}/requests/case-${n}.json" "${profile}" carol '"admin"' GET /api/products \
        "${prefix}somebody-else"
    printf -- '- { name: "%s a workload that is not the shop BFF", request: ../requests/case-%d.json, expect: { decision: deny } }\n' \
        "${profile}" "${n}" >>"${cases}"
done
echo "${n}"
