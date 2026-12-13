#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Prepares Permguard's volume, offline, before the server's first start:
#   1. the Host identity, provisioned on the volume, and its first fingerprint kept where
#      `permguard-setup` reads it: the workspace's remote is pinned to the identity the volume holds,
#      never to whatever the network happens to present;
#   2. a certificate for the Host's admin listener, which the server opens on its own loopback only.
#      A Host ships its decisions to its own Control Plane through that listener's machinery, so the
#      decision log stays empty without it; and the listener refuses to serve without TLS.
#
# Safe to run again, the server running or not: a volume that holds its identity, with the
# fingerprint its provisioning wrote, is left as it is. The volume is claimed only to provision it,
# never while the server holds it.

set -euo pipefail

volume=/var/lib/permguard
pin=/run/permguard/identity
tls=/etc/permguard/tls

log() { printf '%s permguard-init: %s\n' "$(date -u +%H:%M:%S)" "$*" >&2; }

if [ ! -s "${tls}/admin.pem" ]; then
    (
        umask 077
        openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 \
            -subj "/CN=permguard-admin" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
            -keyout "${tls}/admin.key" -out "${tls}/admin.pem.tmp" 2>/dev/null
        mv "${tls}/admin.pem.tmp" "${tls}/admin.pem"
    )
    log "admin listener certificate written"
fi

# The fingerprint on file holds only while the volume still holds the identity it was taken from:
# a volume removed or made again without the shared one is provisioned again, and the fingerprint
# replaced. The identity's file is checked, never claimed: the server may hold the volume.
if [ -s "${pin}" ] && [ -f "${volume}/host/identity/identity.cose" ]; then
    log "Host identity already provisioned: $(cat "${pin}")"
    exit 0
fi
rm -f "${pin}"

answer="$(permguard -o json --volume "${volume}" host identity provision --if-missing \
    --server-config /etc/permguard/config.yml)"

if jq -e 'has("first_fingerprint")' >/dev/null <<<"${answer}"; then
    jq -er '.first_fingerprint' <<<"${answer}" >"${pin}.tmp"
    mv "${pin}.tmp" "${pin}"
    log "Host identity provisioned: $(cat "${pin}")"
else
    log "the volume holds an identity whose fingerprint was not kept: run 'task down' and start again"
    exit 1
fi
