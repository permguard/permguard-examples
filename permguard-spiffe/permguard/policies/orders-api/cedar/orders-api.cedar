// Copyright (c) 2022 Nitro Agility S.r.l.
// SPDX-License-Identifier: Apache-2.0
//
// The orders API's routes, in Cedar. The API asks one question per call: may this user (the JWT's
// subject, with the token's roles as properties) call this route (the API's own template) with this
// method, from the workload that called it (the SPIFFE ID the mTLS peer presented)?
// The Rego partition beside this one says the same thing in Rego.

@alias("catalog-read-cedar")
permit (
    principal,
    action == Action::"GET",
    resource == Route::"/api/products"
)
when { principal has roles && principal.roles.containsAny(["customer", "support", "admin"]) };

@alias("orders-read-cedar")
permit (
    principal,
    action == Action::"GET",
    resource == Route::"/api/orders"
)
when { principal has roles && principal.roles.containsAny(["customer", "support", "admin"]) };

@alias("orders-create-cedar")
permit (
    principal,
    action == Action::"POST",
    resource == Route::"/api/orders"
)
when { principal has roles && principal.roles.containsAny(["customer", "admin"]) };

@alias("orders-refund-cedar")
permit (
    principal,
    action == Action::"POST",
    resource == Route::"/api/orders/{id}/refund"
)
when { principal has roles && principal.roles.containsAny(["support", "admin"]) };

@alias("orders-delete-cedar")
permit (
    principal,
    action == Action::"DELETE",
    resource == Route::"/api/orders/{id}"
)
when { principal has roles && principal.roles.contains("admin") };

@alias("reports-read-cedar")
permit (
    principal,
    action == Action::"GET",
    resource == Route::"/api/reports/sales"
)
when { principal has roles && principal.roles.contains("admin") };

// Whatever the role: only the shop BFF may call the API. A deny wins over every permit.
@alias("only-the-bff-calls-cedar")
forbid (principal, action, resource)
unless { context has caller && context.caller == "spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/shop-bff" };
