#!/bin/bash
# All interfaces and routes, including the simulated internet, are private to this test.
set -euo pipefail
cd "$(dirname "$0")"
exec unshare -Urn bash -eu -o pipefail <<'TEST'
unshare -n sleep 60 &
peer=$!
trap 'kill "$peer"' EXIT
for i in {1..100}; do
    [[ $(readlink /proc/"$peer"/ns/net) != "$(readlink /proc/self/ns/net)" ]] && break
done
client() { nsenter -t "$peer" -n "$@"; }
ip link add tailscale0 type veth peer name client0 netns "$peer"
ip link add wan type dummy
ip link set wan up
ip link set tailscale0 address 02:00:00:00:00:01 up
client ip link set client0 up
ip addr add 100.64.0.1/24 dev tailscale0
ip addr add fd00::1/64 dev tailscale0 nodad
client ip addr add 100.64.0.2/24 dev client0
client ip addr add fd00::2/64 dev client0 nodad
client ip -6 neigh add fd00::1 lladdr 02:00:00:00:00:01 dev client0
client ip route add default via 100.64.0.1
client ip -6 route add default via fd00::1
ip addr add 192.168.1.2/24 dev wan
ip addr add 2001:db8::2/64 dev wan nodad
ip route add default via 192.168.1.1
ip -6 route add default via fe80::1 dev wan
for pass in 1 2; do
    sed 's/{{ tailscale_exit_interface }}/wan/g' ../ansible/roles/tailscale_exit/templates/exit.nft.j2 | nft -f -
done
sysctl -qw net.ipv4.ip_forward=1 net.ipv6.conf.all.forwarding=1

# Count packets that survive the guard at a later hook priority.
nft 'add table inet probe'
nft 'add chain inet probe before { type filter hook prerouting priority -100; }'
nft 'add rule inet probe before tcp dport { 22, 443 } counter'
for hook in input forward; do
    nft "add chain inet probe $hook { type filter hook $hook priority 0; }"
    nft "add rule inet probe $hook tcp dport { 22, 443 } counter"
done
check() {
    local dest=$1 port=$2 hook=$3 expected=$4
    nft reset rules table inet probe >/dev/null
    client python3 - "$dest" "$port" <<'PY'
import socket, sys
ip, port = sys.argv[1:]
with socket.socket(socket.AF_INET6 if ':' in ip else socket.AF_INET) as s:
    s.setblocking(False)
    s.connect_ex((ip, int(port)))
PY
    nft list chain inet probe before | grep -q 'counter packets 1 ' || {
        echo "probe did not arrive for $dest port $port" >&2
        exit 1
    }
    if ! nft list chain inet probe "$hook" | grep -q "counter packets $expected "; then
        echo "unexpected $hook result for $dest port $port (expected $expected)" >&2
        exit 1
    fi
}
check 100.64.0.1 22 input 1
check 100.64.0.1 443 input 0
check 2001:db8::2 22 input 0
check 1.1.1.1 443 forward 1
check 10.0.0.1 443 forward 0
check 192.168.1.1 443 forward 0
check 2606:4700:4700::1111 443 forward 1
check fd01::1 443 forward 0
check 2001:db8::3 443 forward 0
# A public destination translated to a published container must not pass.
ip link add docker0 type dummy
ip link set docker0 up
ip addr add 172.17.0.1/16 dev docker0
nft 'add chain inet probe translate { type nat hook prerouting priority -90; }'
nft 'add rule inet probe translate iifname tailscale0 ip daddr 8.8.8.8 tcp dport 443 dnat ip to 172.17.0.2'
check 8.8.8.8 443 forward 0
# Reuse the peer as a container on a bridge. It must retain internet egress.
ip link set tailscale0 down
ip link set tailscale0 name veth0
ip link set veth0 up
client ip addr add 172.18.0.2/24 dev client0
ip addr add 172.18.0.1/24 dev veth0
client ip route replace default via 172.18.0.1
check 1.0.0.1 443 forward 1
TEST
