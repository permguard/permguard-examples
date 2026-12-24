# syntax=docker/dockerfile:1
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0

ARG SPIRE_VERSION=1.16.0
ARG PERMGUARD_VERSION=latest
ARG PERMGUARD_CLI_IMAGE=ghcr.io/permguard/permguard/cli:${PERMGUARD_VERSION}

FROM ghcr.io/spiffe/spire-server:${SPIRE_VERSION} AS spire
FROM ${PERMGUARD_CLI_IMAGE} AS permguard-cli

FROM alpine:3.21
RUN apk add --no-cache bash curl jq openssl python3
COPY --from=spire /opt/spire/bin/spire-server /usr/local/bin/spire-server
COPY --from=permguard-cli /usr/local/bin/permguard /usr/local/bin/permguard
COPY spire.sh keycloak.sh permguard-setup.sh bundle_server.py /usr/local/bin/
RUN chmod +x /usr/local/bin/spire.sh /usr/local/bin/keycloak.sh /usr/local/bin/permguard-setup.sh /usr/local/bin/bundle_server.py \
    && mkdir -p /run/spire/bootstrap /etc/keycloak-tls /run/permguard-tls \
    && chown 1000:1000 /run/spire/bootstrap /etc/keycloak-tls \
    && chown 65532:65532 /run/permguard-tls
