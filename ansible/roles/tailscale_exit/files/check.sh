#!/bin/sh
# Probe the packaged daemon without printing its preferences or any peer data.
set -eu
test ! -e /run/tailscale-temp/tailscaled.sock
systemctl is-active --quiet tailscaled
tailscale status --json | jq -e --arg tag "$1" '
    .BackendState == "Running" and .Self.Online == true and
    .Self.Tags == [$tag] and (.TailscaleIPs | length) > 0
' >/dev/null
test "$(firewall-cmd --get-zone-of-interface="$2")" = public
test "$(firewall-cmd --get-zone-of-interface=tailscale0)" = public
firewall-cmd --zone=public --query-forward >/dev/null
test "$(cat /proc/sys/net/ipv4/ip_forward)" = 1
test "$(cat /proc/sys/net/ipv6/conf/all/forwarding)" = 1
# Reject stale or emptied chains even when the reviewed files exist on disk.
nft -j list table inet infra_exit | jq -e --arg uplink "$2" '
    [.nftables[].chain? | select(.) | .hook] as $hooks |
    [.nftables[].rule? | select(.)] as $rules |
    ($hooks | sort) == ["forward", "input"] and
    ([$rules[] | select(.chain == "input")][-1].expr[-1] | has("drop")) and
    ([$rules[] | select(.chain == "forward")][-1].expr[-1] | has("drop")) and
    any($rules[] | .expr[]; .match.left.meta.key == "oifname" and .match.right == $uplink)
' >/dev/null
tailscale debug prefs | jq -er '
    if (.AdvertiseRoutes // [] | sort) == ["0.0.0.0/0", "::/0"] and
       .RunSSH == false and .CorpDNS == false and .RouteAll == false
    then "configured"
    elif ((.AdvertiseRoutes // []) - ["0.0.0.0/0", "::/0"] | length) == 0
    then "pending"
    else error("unexpected subnet routes; reconcile before advertising")
    end
'
