# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# The same targets as Taskfile.yml, for those without Task: one pair per example,
# `up-<example>` starts it, `down-<example>` removes everything it created.

.DEFAULT_GOAL := help
.PHONY: help up-permguard-spiffe down-permguard-spiffe

help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{ printf "  %-24s %s\n", $$1, $$2 }'

up-permguard-spiffe: ## Start the Permguard and SPIFFE example
	@$(MAKE) --no-print-directory -C permguard-spiffe up

down-permguard-spiffe: ## Remove everything the Permguard and SPIFFE example created
	@$(MAKE) --no-print-directory -C permguard-spiffe down
