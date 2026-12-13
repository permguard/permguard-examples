# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# The shop BFF's rule in Rego: the same rule as the Cedar policy `shop-use-cedar`.
# A user with one of the shop's roles may use the shop; a user with none is refused by the BFF, and
# the orders API is never called.

# METADATA
# custom:
#   alias: shop-use-rego
package shop.shop_use

import rego.v1

default allow := false

allow if {
	input.resource.type == "Route"
	some role in input.subject.properties.roles
	role in {"customer", "support", "admin"}
}
