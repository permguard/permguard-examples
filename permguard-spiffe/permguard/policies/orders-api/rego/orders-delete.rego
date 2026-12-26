# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# The orders API's `orders-delete` rule in Rego: the same rule as the Cedar policy `orders-delete-cedar`.
# Each module is compiled on its own, so each one states the workload it trusts.

# METADATA
# custom:
#   alias: orders-delete-rego
package shop.orders_delete

import rego.v1

default allow := false

# Only admins delete an order. Only the shop BFF may call the API.
allow if {
	input.context.caller == "spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/shop-bff"
	input.action.name == "DELETE"
	input.resource.type == "Route"
	input.resource.id == "/api/orders/{id}"
	some role in input.subject.properties.roles
	role in {"admin"}
}
