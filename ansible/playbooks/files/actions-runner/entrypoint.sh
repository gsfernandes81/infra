#!/bin/bash
# Entrypoint of the runner sandbox. Runs as container root, which rootless Podman maps
# to the registration's dedicated unprivileged host user. Applies the egress filter in
# this container's own network namespace, drops every capability (including NET_ADMIN
# and the SETPCAP needed to drop the bounding set), verifies all five capability sets
# are empty, and only then starts the official runner. A failed nft rule or a residual
# capability is fatal: the runner never runs unsandboxed.
#
# A config/remove token arrives on stdin (the launcher passes -i for those modes only),
# not in argv or the container environment visible to podman inspect. It is exported
# only into the runner's environment, which Runner.Listener removes from its
# environment block during argument parsing.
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
	nft list table inet runner_egress >/dev/null
}

drop_and_run() {
	local mode="$1"
	shift
	exec capsh --drop=all --caps= --inh= --noamb --no-new-privs -- -c '
		for c in CapInh CapPrm CapEff CapBnd CapAmb; do
			v=$(awk -v k="$c:" '\''$1 == k { print $2 }'\'' /proc/self/status)
			if [ "$v" != "0000000000000000" ]; then
				echo "actions-runner-entrypoint: capability $c remains ($v)" >&2
				exit 1
			fi
		done
		ctx="$1"; shift
		case "$ctx" in
			run)
				cd /runner && exec ./run.sh
				;;
			config)
				cd /runner && exec ./config.sh --unattended "$@"
				;;
			remove)
				cd /runner && exec ./config.sh remove --unattended "$@"
				;;
			selftest)
				for d in /runner /runner-cache /runner/_work /runner/_diag; do
					test -d "$d" || { echo "selftest: $d is not a directory" >&2; exit 1; }
					f="$d/.sandbox-selftest-$$"
					: > "$f" || { echo "selftest: $d is not writable" >&2; exit 1; }
					rm -f "$f"
				done
				if touch /etc/.sandbox-selftest-$$ 2>/dev/null; then
					rm -f /etc/.sandbox-selftest-$$
					echo "selftest: container rootfs is writable" >&2
					exit 1
				fi
				for p in /mnt/c /home/gavin /run/docker.sock /run/podman/podman.sock; do
					if [ -e "$p" ]; then
						echo "selftest: forbidden path $p is present" >&2
						exit 1
					fi
				done
				echo "runner-sandbox-selftest-ok"
				;;
			*)
				exec "$@"
				;;
		esac
	' runner "$mode" "$@"
}

if [ "$(id -u)" = 0 ]; then
	apply_egress_rules
	drop_and_run "$mode" "$@"
fi
exec "$@"
