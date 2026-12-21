# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# The same targets as Taskfile.yml, for those without Task: one pair per example,
# `up-<example>` starts it, `down-<example>` removes everything it created.

.DEFAULT_GOAL := help
.PHONY: help up-permguard-spiffe up-permguard-spiffe-admin down-permguard-spiffe

help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{ printf "  %-30s %s\n", $$1, $$2 }'

up-permguard-spiffe: ## Start the Permguard and SPIFFE example, with a SPIRE and a Permguard of its own
	@$(MAKE) --no-print-directory -C permguard-spiffe up-all

up-permguard-spiffe-admin: ## Start the Permguard and SPIFFE example on Permguard Admin's lab, a cluster with SPIFFE
	@$(MAKE) --no-print-directory -C permguard-spiffe up-admin

down-permguard-spiffe: ## Remove everything the Permguard and SPIFFE example created
	@$(MAKE) --no-print-directory -C permguard-spiffe down
