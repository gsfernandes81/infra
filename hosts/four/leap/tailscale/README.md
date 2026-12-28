# four as an exit node

This directory is staged for review after migration. Neither Combustion nor
the Leap role installs it. Keep the Cloudflare SSH alias and existing key-only
OpenSSH login. Tailscale SSH stays off. The owner restriction applies to the
tailnet path; it does not change who can use the Cloudflare tunnel.

## Before enrollment

* Wait for the migration and check the resulting package and firewall setup.
  Require a fresh, logged-out Tailscale installation from the fleet's signed
  repository, kernel networking, nftables, no pending snapshot, and an onsite
  `kevin` console operator. Record the current snapshot and forwarding values.
  Keep a second verified Cloudflare session open.
* Use only on a dedicated host. The guard drops **all other forwarding**,
  including Docker bridge traffic. Stop if other services need routing, if
  another firewall flushes the ruleset, or if the upstream routes additional
  public prefixes internally. Check for a private IPv4 gateway and, where
  available, a link-local IPv6 gateway. Verify that NetworkManager preserves
  IPv6 router advertisements with forwarding enabled. If the uplink relies on
  kernel RA handling it needs `accept_ra=2` on that interface first.
* In the Tailscale policy editor, preserve a private copy of the existing
  policy and merge the entries in [policy.json](policy.json) into the
  corresponding sections. Reserve `tag:four` for this Pi alone. Grants and
  ACLs add together: narrow any overlapping allow-all rules, including rules
  granting access **from** the tag, while preserving intended fleet access.
  Review exit-node auto-approvers and keep approval manual for this tag.
  Validate the combined policy before saving. Use actual owner and ordinary
  member logins as test sources: only the owner should reach `tag:four:22`
  over TCP; neither should reach `tag:four:443`. Check existing fleet tests.
  The [via grant](https://tailscale.com/docs/reference/syntax/grants)
  gives direct members internet access through four without granting host access.

## Owner rollout after review

On four, in the reviewed checkout's `hosts/four/leap/tailscale` directory:

```fish
hostname
sudo snapper list
sudo tailscale status
ip route
ip -6 route
sysctl net.ipv4.ip_forward net.ipv6.conf.all.forwarding
sudo nft -c -f four.nft
systemctl cat tailscaled
```

Stop on unexpected state, existing destination files, or missing executables
at the paths in `exit.conf`. A logged-out daemon is expected. The drop-in
loads the guard before enabling forwarding at each daemon start. Tailscale
manages masquerading. Do not flush the ruleset while forwarding is on.

On four, in the same `hosts/four/leap/tailscale` directory:

```fish
sudo install -m 0644 four.nft /etc/four.nft
and sudo install -D -m 0644 exit.conf /etc/systemd/system/tailscaled.service.d/exit.conf
and sudo systemctl daemon-reload
and sudo systemctl enable tailscaled
and sudo systemctl restart tailscaled
and sudo nft list table inet four_exit
and sudo tailscale up --advertise-tags=tag:four --advertise-exit-node --accept-dns=false --accept-routes=false --ssh=false
```

Complete browser enrollment privately as owner. Confirm the tag and only the
two default routes (`0.0.0.0/0`, `::/0`) advertised. Check Cloudflare again.
Approve the exit node in Machines, then select it on a member device with
local LAN access off. Verify DNS and public egress against four's uplink for
each available address family. Check that the member cannot establish TCP
to port 22 on four or reach a known listening LAN endpoint via four. Check
the route to that endpoint first to exclude a client-local route.

On an owner device, from any directory, replacing the example IP with four's
Tailscale IPv4 address and verifying the existing host key:

```fish
ssh -o HostKeyAlias=four gavin@100.64.0.1
```

Repeat after a scheduled reboot. For rollback, deselect four on clients,
withdraw exit approval, then disable and stop `tailscaled` over Cloudflare or
at the console. Restore the recorded forwarding values **before** removing
the `inet four_exit` table, drop-in and `/etc/four.nft`. Reload systemd,
remove the device and revert only these policy changes. If boot fails, use
the previous known-good snapshot at the console. `/var/lib/tailscale` can
survive rollback; check device revocation separately.

## Local test

On a Linux development machine with unprivileged user/network namespaces,
recent nftables, iproute2 and Python, in `hosts/four/leap/tailscale`:

```fish
bash test.sh
```

The test loads the rules twice and checks synthetic TCP packets before and
after filtering. It does not exercise the live policy, NAT or Leap boot.
