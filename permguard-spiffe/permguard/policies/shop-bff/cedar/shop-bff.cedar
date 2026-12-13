// Copyright (c) 2022 Nitro Agility S.r.l.
// SPDX-License-Identifier: Apache-2.0
//
// The shop BFF's rule, in Cedar: the first, coarse check of the two. The BFF asks it for every call
// the UI makes, before it calls the orders API: may this user (the JWT's subject, with the token's
// roles as properties) use the shop at all? The orders API then asks its own ledger the fine
// question, route by route and workload by workload: it does not take the BFF's word for it.
// The Rego partition beside this one says the same thing in Rego.

@alias("shop-use-cedar")
permit (principal, action, resource)
when { principal has roles && principal.roles.containsAny(["customer", "support", "admin"]) };
