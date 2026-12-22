#!/bin/bash
# Entrypoint of the runner sandbox. Runs as container root, which rootless Podman maps
# to the registration's dedicated unprivileged host user. Applies the egress filter in
# this container's own network namespace, drops every capability, and only then starts
# the official runner. A failed nft rule is fatal: the runner never runs unsandboxed.
#
# A config/remove token arrives on stdin, not in argv or the container environment
# visible to podman inspect. It is exported only into the runner's environment, which
# Runner.Listener removes from its environment block during argument parsing.
set -euo pipefail

mode="${1:-run}"
if [ "$#" -gt 0 ]; then shift; fi

if [ "$mode" = config ] || [ "$mode" = remove ]; then
	IFS= read -r token || true
	if [ -z "${token:-}" ]; then
		echo "actions-runner-entrypoint: no token on stdin" >&2
		exit 2
	fi
	export ACTIONS_RUNNER_INPUT_TOKEN="$token"
	unset token
fi

apply_egress_rules() {
	local nameservers=()
	local ns
	if [ -r /etc/resolv.conf ]; then
		while read -r key val _; do
			[ "$key" = nameserver ] || continue
			[ -n "${val:-}" ] || continue
			case "$val" in
				*:*) ;; # the rootless network is IPv4; IPv6 egress is blocked below
				*) nameservers+=("$val") ;;
			esac
		done < /etc/resolv.conf
	fi

	{
		echo "table inet runner_egress {"
		echo "  chain output {"
		echo "    type filter hook output priority 0; policy accept;"
		echo "    oif lo accept"
		for ns in "${nameservers[@]}"; do
			echo "    ip daddr $ns udp dport 53 accept"
			echo "    ip daddr $ns tcp dport 53 accept"
		done
		echo "    ip daddr { 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 127.0.0.0/8, 169.254.0.0/16, 100.64.0.0/10, 224.0.0.0/4, 0.0.0.0/8 } drop"
		echo "    ip6 daddr { ::1/128, fc00::/7, fe80::/10, ff00::/8 } drop"
		echo "  }"
		echo "  chain input {"
		echo "    type filter hook input priority 0; policy drop;"
		echo "    iif lo accept"
		echo "    ct state established,related accept"
		echo "  }"
		echo "}"
	} | nft -f -
}

if [ "$(id -u)" = 0 ]; then
	apply_egress_rules
	case "$mode" in
		run)
			exec env -u ACTIONS_RUNNER_INPUT_TOKEN capsh --drop=all --caps= --no-new-privs -- \
				-c 'cd /runner && exec ./run.sh' runner
			;;
		config)
			exec capsh --drop=all --caps= --no-new-privs -- \
				-c 'cd /runner && exec ./config.sh --unattended "$@"' runner "$@"
			;;
		remove)
			exec capsh --drop=all --caps= --no-new-privs -- \
				-c 'cd /runner && exec ./config.sh remove --unattended "$@"' runner "$@"
			;;
		*)
			exec capsh --drop=all --caps= --no-new-privs -- "$@"
			;;
	esac
fi
exec "$@"
