#!/usr/bin/env bash
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# `task up:admin`: the example on Permguard Admin's lab, a cluster with SPIFFE, instead of a SPIRE and
# a Permguard of its own. On this computer, with nothing but Docker:
#   1. the lab, from the `spiffe.json` Permguard Admin writes while a cluster with SPIFFE runs: the
#      newest, or the lab PERMGUARD_ADMIN_LAB names; without one it stops before starting anything
#      and says what to do;
#   2. its SPIRE Server and its Control Plane, which must answer;
#   3. a join token for the example's SPIRE agent, and the two workloads registered under it, each
#      by the Unix user it runs as, under the lab's `workload_prefix`:
#      `…/identity-pool/default/workload/shop-bff` (10001),
#      `…/identity-pool/default/workload/orders-api` (10002). An entry made before is kept;
#   4. the agent's join token, the trust domain's bundle and the lab's CA, into the volume
#      `permguard-spiffe-lab-trust`;
#   5. docker-compose.admin.yml started, and waited for until every service is ready.
#
# It removes nothing of the lab's. It adds the two registrations, and permguard-setup adds the zone,
# its two ledgers and the two services' rights on the lab's Data Plane; `task down` removes what the
# example made on this computer, and leaves those in the lab.

set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"
cd "${here}"

labs="${PERMGUARD_ADMIN_LABS:-${HOME}/.permguard/admin/labs}"
# The lab's trust domain, `cluster.local`, which `lab.sh env` checks spiffe.json names.
agent_id="spiffe://cluster.local/agent/permguard-spiffe"
compose=(docker compose -f docker-compose.admin.yml)

say() { printf '%s\n' "$*" >&2; }
fail() {
    say "up:admin: $*"
    exit 1
}

no_lab() {
    say "up:admin: $1"
    cat >&2 <<'EOF'

This mode runs on the cluster with SPIFFE of Permguard Admin's lab, and finds none running.
  1. Install Permguard Admin from https://github.com/permguard/permguard-admin-releases/releases and
     start it.
  2. Open a workspace, then Deploy Permguard ▾ › Cluster with SPIFFE, and wait until it runs.
  3. Run `task up:admin` again.
Or run the example with a SPIRE and a Permguard of its own: `task up:all`.
EOF
    exit 1
}

command -v docker >/dev/null || fail "Docker is not installed"

# 1. The lab.
if [ -n "${PERMGUARD_ADMIN_LAB:-}" ]; then
    spiffe="${labs}/${PERMGUARD_ADMIN_LAB}/spiffe.json"
    [ -f "${spiffe}" ] || no_lab "the lab ${PERMGUARD_ADMIN_LAB} has no spiffe.json in ${labs}"
else
    # Permguard Admin writes it only while the open workspace's lab is a running cluster with SPIFFE.
    spiffe="$(ls -t "${labs}"/*/spiffe.json 2>/dev/null | head -n 1 || true)"
    [ -n "${spiffe}" ] || no_lab "no spiffe.json in ${labs}"
fi
lab_dir="$(dirname "${spiffe}")"
# The lab's passes: a folder that holds no key, which the decision pipeline mounts whole.
passes="${lab_dir}/passes"
[ -f "${passes}/governance.json" ] ||
    fail "the lab ${lab_dir##*/} holds no passes/governance.json: update Permguard Admin"
say "Permguard Admin's lab ${lab_dir##*/}: ${spiffe}"

# The setup image reads spiffe.json, so this computer needs no JSON tool of its own. Only it is built
# here: the services' images are built when they start (5), once the lab is known to be usable.
"${compose[@]}" build --quiet permguard-setup
values="$(docker run --rm -i --entrypoint lab.sh permguard-spiffe/bootstrap-admin:local env <"${spiffe}")" ||
    fail "the lab's spiffe.json lacks what the example needs: a lab made by an earlier Permguard Admin is made anew with Clean data, or with Remove then Deploy Permguard ▾ › Cluster with SPIFFE (both wipe the lab's data)"
while IFS='=' read -r name value; do
    case "${name}" in
    LAB_[A-Z_]*) export "${name}=${value}" ;;
    *) fail "unexpected line from lab.sh env: ${name}" ;;
    esac
done <<<"${values}"
export LAB_DIR="${lab_dir}" LAB_PASSES="${passes}"
# The operator's certificate and key, which spiffe.json names where Permguard Admin keeps them.
for file in "${LAB_OPERATOR_CERT}" "${LAB_OPERATOR_KEY}"; do
    [ -f "${file}" ] || no_lab "the lab ${lab_dir##*/} holds no ${file}"
done

# The Planes must be named, https://<name>.localhost:<port>, the same inside the lab's network and on
# this computer: a lab made before Permguard Admin named them publishes 127.0.0.1, which in a
# container is the container itself. Admin keeps an existing lab's addresses.
for url in "${LAB_PLATFORM_URL}" "${LAB_CONTROL_URL}" "${LAB_DATA_URL}"; do
    case "${url}" in
    https://*.localhost:*) ;;
    *)
        say "up:admin: the lab ${lab_dir##*/} publishes ${url}, which the example's containers cannot reach."
        say "Make the lab anew in Permguard Admin, with Clean data or with Remove then Deploy Permguard ▾ ›"
        say "Cluster with SPIFFE; both wipe the lab's data. Then run \`task up:admin\` again."
        exit 1
        ;;
    esac
done

# 2. The lab answers: its SPIRE Server here, its Platform Plane once its CA is written (4).
[ "$(docker inspect -f '{{.State.Running}}' "${LAB_SPIRE_SERVER}" 2>/dev/null)" = true ] ||
    no_lab "the lab's SPIRE Server ${LAB_SPIRE_SERVER} is not running"
spire() { docker exec "${LAB_SPIRE_SERVER}" /opt/spire/bin/spire-server "$@"; }
spire healthcheck >/dev/null 2>&1 || no_lab "the lab's SPIRE Server does not answer its health check"

# 3. A join token for the example's agent, and its two workloads registered under it.
token="$(spire token generate -spiffeID "${agent_id}" -ttl 600 | sed -n 's/^Token: *//p')"
[ -n "${token}" ] || fail "the lab's SPIRE Server gave no join token"
say "join token issued for ${agent_id}"
for workload in shop-bff:10001 orders-api:10002; do
    id="${LAB_WORKLOAD_PREFIX}${workload%%:*}"
    entries="$(spire entry show -spiffeID "${id}" -parentID "${agent_id}")" ||
        fail "the lab's SPIRE Server could not list the entries of ${id}"
    if grep -q '^Found 0 entries' <<<"${entries}"; then
        spire entry create -parentID "${agent_id}" -spiffeID "${id}" -selector "unix:uid:${workload##*:}" \
            -x509SVIDTTL 3600 >/dev/null
        say "registered ${id} (unix:uid:${workload##*:}) under ${agent_id}"
    else
        say "${id} is already registered under ${agent_id}"
    fi
done

# 4. What the agent and the services start from.
docker volume create permguard-spiffe-lab-trust >/dev/null
{ printf '%s\n' "${token}"; cat "${spiffe}"; } |
    docker run --rm -i -u 0 -v permguard-spiffe-lab-trust:/run/lab --entrypoint lab.sh \
        permguard-spiffe/bootstrap-admin:local trust
say "join token, trust bundle and the lab's CA written"
# curl sends every *.localhost name to loopback (RFC 6761) without asking DNS: the address is taken
# from the network's DNS, where the name is the Plane's alias, and given to curl, which still checks
# the certificate against the name.
platform="${LAB_PLATFORM_URL#https://}"
platform="${platform%%/*}"
# shellcheck disable=SC2016 # expanded by the probe's shell, from its arguments
docker run --rm --network "${LAB_NETWORK}" -v permguard-spiffe-lab-trust:/run/lab:ro --entrypoint sh \
    permguard-spiffe/bootstrap-admin:local -c '
        address="$(getent hosts "${2%:*}" | cut -d " " -f 1 | head -n 1)"
        [ -n "${address}" ] || exit 1
        curl -fsS -o /dev/null --cacert /run/lab/permguard/ca.pem --resolve "$2:${address}" \
            "$1/.well-known/permguard-platform"' \
    probe "${LAB_PLATFORM_URL}" "${platform}" ||
    no_lab "the lab's Platform Plane does not answer at ${LAB_PLATFORM_URL} on the network ${LAB_NETWORK}"

# 5. The example, on the lab. A new join token is a new attestation: the agent is made again.
"${compose[@]}" up -d --build --wait --force-recreate --remove-orphans
"${compose[@]}" ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'
say ""
say "Open http://127.0.0.1:${APP_PORT:-18000}"
