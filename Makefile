# infra, from the repo root.
#
#   make dev / dev-up    build and start the shared workspace on one
#   make dev-status      Compose state
#   make dev-verify      SSH and OpenCode health
#   make dev-shell       a login shell in the workspace
#   make dev-logs / dev-tunnel-log / dev-restart / dev-stop / dev-down
#
# On one, run make directly in /opt/infra/dev from an independent session.
# The targets below are local shortcuts to the installed build and Compose inputs.

# Named rather than pattern-matched, so `make dev-<typo>` is an error here instead of
# a confusing one two directories down. It is also what makes .PHONY work: make does
# not apply implicit rules to a phony target, so a bare `dev-%:` pattern silently
# matches nothing and prints "Nothing to be done".
DEV_TARGETS := up check build restart stop down status verify shell logs tunnel-log

.PHONY: help dev $(addprefix dev-,$(DEV_TARGETS))

help:
	@awk '/^#/ { sub(/^# ?/, ""); print; next } { exit }' $(firstword $(MAKEFILE_LIST))

# `dev` keeps its own name — `make dev-dev` is nobody's idea of a target. It must stay
# phony for a second reason too: there is a directory called dev, and without .PHONY
# make would call the target up to date because the directory exists.
dev:
	@$(MAKE) --no-print-directory -C /opt/infra/dev dev

# A static pattern rule: strip the `dev-` prefix and hand the rest to dev/Makefile,
# which is the only place the docker commands are spelled.
$(addprefix dev-,$(DEV_TARGETS)): dev-%:
	@$(MAKE) --no-print-directory -C /opt/infra/dev $*
