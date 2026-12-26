# syntax=docker/dockerfile:1
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# The example's one-shot setup image: the `spire-server` and `permguard` command lines, both static
# binaries taken from their release images, on a small Alpine with the shell, curl, jq and openssl
# the setup scripts run on. The release images themselves carry no shell.

ARG SPIRE_VERSION=1.16.0
ARG PERMGUARD_VERSION=0.4.1
ARG PERMGUARD_CLI_IMAGE=ghcr.io/permguard/permguard/cli:${PERMGUARD_VERSION}

FROM ghcr.io/spiffe/spire-server:${SPIRE_VERSION} AS spire
FROM ${PERMGUARD_CLI_IMAGE} AS permguard

FROM alpine:3.23

RUN apk add --no-cache bash curl jq openssl \
 && addgroup -g 1000 bootstrap \
 && adduser -D -H -u 1000 -G bootstrap -s /sbin/nologin bootstrap \
 && mkdir -p /run/spire/bootstrap /tmp/spire-server/private \
 && chown 1000:1000 /run/spire/bootstrap /tmp/spire-server/private \
 && mkdir -p /var/lib/permguard /run/permguard /etc/permguard/tls \
 && chown 65532:65532 /var/lib/permguard /run/permguard /etc/permguard/tls \
 && chmod 0700 /var/lib/permguard

COPY --from=spire /opt/spire/bin/spire-server /usr/local/bin/spire-server
COPY --from=permguard /usr/local/bin/permguard /usr/local/bin/permguard
COPY --chmod=0755 spire.sh permguard-init.sh permguard.sh policy-matrix.sh lab.sh /usr/local/bin/

# The CLI keeps its configuration under HOME. The SPIRE steps run as the SPIRE Server's user (1000),
# the Permguard ones as the all-in-one's (65532): each owns the volumes it writes.
ENV HOME=/tmp
USER 1000:1000
