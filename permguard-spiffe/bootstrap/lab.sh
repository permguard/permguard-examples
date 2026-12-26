#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# What `task up:admin` reads of Permguard Admin's lab, from the `spiffe.json` Admin writes while a
# cluster with SPIFFE runs (Permguard Admin's 13-lab § 10, Workloads outside the lab). It holds
# nothing secret. Run in this image so the computer needs nothing but Docker:
#
#   lab.sh env     spiffe.json on stdin; prints `NAME=value` lines, one per value the example's
#                  Compose file and `scripts/up-admin.sh` read, every value checked first
#   lab.sh trust   the join token on stdin's first line, spiffe.json after it; writes what the
#                  example's SPIRE agent and services start from into /run/lab:
#                    spire/join-token    the token, good for one attestation, readable by root only
#                    spire/bundle.pem    the trust domain's bundle, which the agent starts from
#                    permguard/ca.pem    the lab's CA, which every Plane is proved under

set -euo pipefail

fail() {
    printf 'lab.sh: %s\n' "$*" >&2
    exit 1
}

# A value of spiffe.json, required, one line of printable text.
value() { # json, jq path, what it is
    local found
    found="$(jq -er "$2 // empty" <<<"$1" 2>/dev/null)" || fail "spiffe.json gives no $3 ($2)"
    case "${found}" in
    *[![:print:]]* | *"'"* | *'"'* | *'\'*) fail "spiffe.json's $3 is not one line of plain text" ;;
    esac
    printf '%s' "${found}"
}

# One `NAME=value` line, of the lab held in ${lab}. The value is assigned first, so a value missing
# stops the script: a failure inside printf's arguments would not.
emit() { # name, jq path, what it is
    local found
    found="$(value "${lab}" "$2" "$3")"
    printf '%s=%s\n' "$1" "${found}"
}

# A PEM value of spiffe.json, required.
pem() { # json, jq path, what it is
    local found
    found="$(jq -er "$2 // empty" <<<"$1" 2>/dev/null)" || fail "spiffe.json gives no $3 ($2)"
    grep -q -- '-----BEGIN CERTIFICATE-----' <<<"${found}" || fail "spiffe.json's $3 is not a PEM certificate"
    printf '%s\n' "${found}"
}

case "${1:-}" in
env)
    lab="$(cat)"
    jq -e 'type == "object"' >/dev/null 2>&1 <<<"${lab}" || fail "spiffe.json is not a JSON object"
    domain="$(value "${lab}" .trust_domain "trust domain")"
    [ "${domain}" = cluster.local ] ||
        fail "the lab's trust domain is ${domain}: the example's SPIRE agent is configured for cluster.local"
    printf 'LAB_TRUST_DOMAIN=%s\n' "${domain}"
    emit LAB_NETWORK .network "Docker network"
    emit LAB_SPIRE_SERVER .spire_server_container "SPIRE server's container"
    # A registered workload's SPIFFE ID, `spiffe://cluster.local/global/local-region/platform/
    # identity-pool/default/workload/<name>`, and the Permguard ID the lab's SPIFFE Identity Source
    # maps it to, the same path under `permguard://`.
    emit LAB_WORKLOAD_PREFIX .workload_prefix "workload prefix"
    emit LAB_WORKLOAD_IDENTIFIERS .workload_identifier_prefix "workload identifier prefix"
    emit LAB_IDENTITY_SOURCE .identity_source "SPIFFE Identity Source"
    # The operator's certificate and key, where Permguard Admin keeps them on this computer.
    emit LAB_OPERATOR_CERT .operator.certificate "operator's certificate"
    emit LAB_OPERATOR_KEY .operator.key "operator's key"
    emit LAB_PLATFORM .permguard.platform_plane.identifier "Platform Plane"
    emit LAB_PLATFORM_URL .permguard.platform_plane.url "Platform Plane's URL"
    emit LAB_CONTROL_PLANE .permguard.control_plane.identifier "Control Plane"
    emit LAB_CONTROL_URL .permguard.control_plane.url "Control Plane's URL"
    emit LAB_CONTROL_IDENTITY .permguard.control_plane.host_identity "Control Plane's Host identity"
    emit LAB_DATA_PLANE .permguard.data_plane.identifier "Data Plane"
    emit LAB_DATA_URL .permguard.data_plane.url "Data Plane's URL"
    # Whether the lab's Planes demand a client certificate on every connection: a lab made before
    # Permguard Admin said so demands none.
    mtls="$(jq -r '.permguard.mtls // false' <<<"${lab}")"
    case "${mtls}" in
    true | false) printf 'LAB_MTLS=%s\n' "${mtls}" ;;
    *) fail "spiffe.json's permguard.mtls is neither true nor false: ${mtls}" ;;
    esac
    ;;
trust)
    read -r token
    lab="$(cat)"
    case "${token}" in
    "" | *[!A-Za-z0-9-]*) fail "the join token is not one" ;;
    esac
    bundle="$(pem "${lab}" .bundle "trust domain's bundle")"
    ca="$(pem "${lab}" .permguard.ca "lab's CA")"
    mkdir -p /run/lab/spire /run/lab/permguard
    (umask 077 && printf '%s' "${token}" >/run/lab/spire/join-token)
    printf '%s' "${bundle}" >/run/lab/spire/bundle.pem
    printf '%s' "${ca}" >/run/lab/permguard/ca.pem
    chmod 0755 /run/lab /run/lab/spire /run/lab/permguard
    chmod 0644 /run/lab/spire/bundle.pem /run/lab/permguard/ca.pem
    ;;
*) fail "usage: lab.sh env|trust" ;;
esac
