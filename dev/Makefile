# On the host, from an independent SSH session:
#   make check          validate configuration and refuse old workspace writers
#   make build          build the one dev image
#   make up             check, build and start
#   make shell          break-glass shell as dev
#   make status         Compose state
#   make verify         SSH listeners, OpenCode API and GitHub token
#   make logs           workspace log
#   make tunnel-log     connector log
#   make stop / restart / down    preserve volumes

SUDO := $(if $(filter 0,$(shell id -u)),,sudo)
DOCKER := $(SUDO) docker
COMPOSE := $(DOCKER) compose

.PHONY: help check check-context check-names build up dev shell status verify logs tunnel-log stop restart down
help:
	@awk '/^#/ { sub(/^# ?/, ""); print; next } { exit }' Makefile

check-names:
	@names=$$($(DOCKER) ps -a --filter label=com.docker.compose.project=dev --format '{{.Names}}') || exit 1; \
	for name in $$names; do \
	  case $$name in dev|dev-cloudflared|dev-github) ;; \
	    *) echo "Old dev project container $$name still exists. Resolve the conflict before cutover." >&2; exit 1 ;; \
	  esac; \
	done

check-context:
	@python3 check.py --context

check: check-context
	@test -f .env || { echo "no $(CURDIR)/.env — see .env.example" >&2; exit 1; }
	@$(COMPOSE) config -q
	@$(MAKE) --no-print-directory check-names
	@$(DOCKER) volume inspect or3-dev_or3-ssh-host >/dev/null
	@$(COMPOSE) config --format json | python3 check.py

build: check-context
	$(COMPOSE) build dev
dev: up
up: check
	$(COMPOSE) up --build -d --wait
shell:
	$(COMPOSE) exec dev fish -l
status:
	$(COMPOSE) ps -a
verify:
	$(COMPOSE) exec -T dev dev-health
	$(COMPOSE) exec -T dev python -I /usr/local/bin/github_token.py check
logs:
	$(COMPOSE) logs --tail=100 dev
tunnel-log:
	$(COMPOSE) logs --tail=100 cloudflared
stop restart down:
	$(COMPOSE) $@
