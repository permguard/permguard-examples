# Copyright (c) 2022 Nitro Agility S.r.l.
# SPDX-License-Identifier: Apache-2.0
#
# Permguard and SPIFFE: the shop BFF, the orders API, their UI and a decision pipeline. See README.md.
# The same targets as Taskfile.yml, for those without Task.

.DEFAULT_GOAL := help
.PHONY: help up down logs

help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{ printf "  %-8s %s\n", $$1, $$2 }'

up: ## Start SPIRE, Permguard, the shop BFF, the orders API and the decision pipeline, and wait until they are ready
	docker compose up -d --build --wait
	@docker compose ps -a --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'
	@echo
	@echo "Open http://127.0.0.1:$${APP_PORT:-18000}"

down: ## Remove every container, volume and locally built image of the example
	docker compose down --volumes --remove-orphans
	docker image rm --force permguard-spiffe/bootstrap:local permguard-spiffe/services:local

logs: ## Follow the logs of every service
	docker compose logs --follow
