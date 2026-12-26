// Copyright (c) 2022 Nitro Agility S.r.l.
// SPDX-License-Identifier: Apache-2.0

@alias("demo-api-orders-read")
permit (
    principal == Workload::"spiffe://permguard.demo/global/local-region/platform/identity-pool/default/workload/demo-api",
    action == Action::"read",
    resource
) when {
    context has roles && context.roles.contains("orders:read")
};

@alias("demo-api-orders-write")
permit (
    principal == Workload::"spiffe://permguard.demo/global/local-region/platform/identity-pool/default/workload/demo-api",
    action == Action::"write",
    resource
) when {
    context has roles && context.roles.contains("orders:write")
};
