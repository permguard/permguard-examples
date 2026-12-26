# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# The orders API's `catalog-read` rule in Rego: the same rule as the Cedar policy `catalog-read-cedar`.
# Each module is compiled on its own, so each one states the workload it trusts.

# METADATA
# custom:
#   alias: catalog-read-rego
package shop.catalog_read

import rego.v1

default allow := false

# Every signed-in role reads the catalogue. Only the shop BFF may call the API.
allow if {
	input.context.caller == "spiffe://acme-shop.com/global/local-region/platform/identity-pool/default/workload/shop-bff"
	input.action.name == "GET"
	input.resource.type == "Route"
	input.resource.id == "/api/products"
	some role in input.subject.properties.roles
	role in {"customer", "support", "admin"}
}
