# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# The same targets as Taskfile.yml, for those without Task: one pair per example,
# `up-<example>` starts it, `down-<example>` removes everything it created.

.DEFAULT_GOAL := help
.PHONY: help site site-serve site-capture up-permguard-keycloak-spiffe down-permguard-keycloak-spiffe up-permguard-spiffe up-permguard-spiffe-admin down-permguard-spiffe

help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{ printf "  %-30s %s\n", $$1, $$2 }'

site: ## Build the static multi-example snapshot site into ./site/
	@python3 site-gen/build_site.py

site-serve: site ## Build and preview the static site on http://127.0.0.1:18200
	@python3 -m http.server 18200 --bind 127.0.0.1 --directory site

site-capture: ## Refresh the permguard-keycloak-spiffe snapshot from a running stack
	@python3 site-gen/capture_keycloak_spiffe.py

up-permguard-keycloak-spiffe: ## Start the SPIFFE + Keycloak + Permguard DPoP example
	@task -d permguard-keycloak-spiffe local:up

down-permguard-keycloak-spiffe: ## Remove everything the SPIFFE + Keycloak + Permguard example created
	@task -d permguard-keycloak-spiffe local:down

up-permguard-spiffe: ## Start the Permguard and SPIFFE example, with a SPIRE and a Permguard of its own
	@$(MAKE) --no-print-directory -C permguard-spiffe up-all

up-permguard-spiffe-admin: ## Start the Permguard and SPIFFE example on Permguard Admin's lab, a cluster with SPIFFE
	@$(MAKE) --no-print-directory -C permguard-spiffe up-admin

down-permguard-spiffe: ## Remove everything the Permguard and SPIFFE example created
	@$(MAKE) --no-print-directory -C permguard-spiffe down
