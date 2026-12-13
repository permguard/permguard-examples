# syntax=docker/dockerfile:1
# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# The example's three Python services in one image: the orders API, the shop BFF with its UI, and
# the decision pipeline. Compose picks the one to run, and the Unix user it runs as: the user is
# how SPIRE tells the shop BFF (10001) from the orders API (10002).

# The UI shows JSON in Monaco, the editor of VS Code (MIT), served from this image: the page fetches
# nothing from the Internet. The package is checked against its published digest.
FROM alpine:3.23 AS monaco
ARG MONACO_VERSION=0.58.0
ADD --checksum=sha256:253af1cef64c21ada6743ab7b6786116fa00e30a0a42107f860e7a745d0ebfde \
    https://registry.npmjs.org/monaco-editor/-/monaco-editor-${MONACO_VERSION}.tgz /tmp/monaco.tgz
RUN mkdir -p /monaco && tar -xzf /tmp/monaco.tgz -C /monaco

FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY spiffe_tls.py permguard_client.py orders_api.py shop_bff.py pipeline.py ./
COPY ui ./ui
COPY --from=monaco /monaco/package/min/vs ./ui/vendor/monaco/vs
COPY --from=monaco /monaco/package/LICENSE /monaco/package/ThirdPartyNotices.txt ./ui/vendor/monaco/

USER 65534:65534
