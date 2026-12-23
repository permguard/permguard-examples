# syntax=docker/dockerfile:1
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0

ARG SPIRE_VERSION=1.16.0
FROM ghcr.io/spiffe/spire-server:${SPIRE_VERSION} AS spire

FROM alpine:3.21
RUN apk add --no-cache bash curl jq python3
COPY --from=spire /opt/spire/bin/spire-server /usr/local/bin/spire-server
COPY spire.sh keycloak.sh bundle_server.py /usr/local/bin/
RUN chmod +x /usr/local/bin/spire.sh /usr/local/bin/keycloak.sh /usr/local/bin/bundle_server.py \
    && mkdir -p /run/spire/bootstrap \
    && chown 1000:1000 /run/spire/bootstrap
