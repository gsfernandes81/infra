# Four: Tailscale exit node

This guide assumes an installed host. Keep tested recovery media and private
backups of identities and data; see [Leap recovery](../../../ansible/README.md#rebuilding-an-existing-leap-host).
Four uses the fleet's Leap packages, Docker, Compose, OpenSSH and Cloudflare
tunnel. The `tailscale_exit` role adds a boot guard to the packaged daemon.
`hosts/configure.yml` stages files and permanent firewalld settings without
restarting services. `hosts/activate-exit-node.yml` checks the running node
and sets its route preferences. Enrollment, approval and sharing stay with
the owner.

## Tailnet policy

Merge the entries in [policy.json](tailscale/policy.json) into the existing policy,
preserving the `tag:fleet` definition and other fleet grants. Replace older
grants for four. Check the combined policy for wildcard grants: permissions add
together. Keep **only** `tag:four` on the Pi. `tagOwners` controls assignment.

* Give `tag:four` no grant to initiate connections to `tag:fleet`. Test that
  direction with a policy denial, not peer visibility: replies are allowed.
* Members (including the owner) and `tag:fleet` can reach four on TCP 22.
  OpenSSH still requires a key. Keep Tailscale SSH disabled: omit its `ssh`
  rules and keep `--ssh=false` on four. Cloudflare is independent.
* Run Leap setup and updates from a controller with direct tailnet access,
  a working `four-ts` alias and the pinned `four` host key. The post-boot
  check opens a fresh inbound SSH session instead of pinging zero from four.
* External recipients get internet use via four. Use **Share** with **Allow
  use as an exit node**. Inviting someone as a full member gives them member
  permissions instead. Add a policy test with the recipient's actual login
  denying `tag:four:22` and `tag:fleet:22` before saving. Check the same
  destinations from a member login expecting success.

## Setup and recovery of the packaged daemon

`four` and `four-cf` use the fleet token wrapper through Cloudflare Access.
`four-ts` uses OpenSSH directly over Tailscale. Both routes require the
same pinned host key. Keep the disabled `four-exit.service` and its files
for recovery until the owner approves retirement. Never start it alongside
the packaged daemon.

Plan an outage with the exit-node user. Confirm `ssh four-cf` works
independently, verify the host key, and arrange onsite `kevin` console access
and a known-good snapshot. Preserve the Wi-Fi profile, SSH keys and tunnel
credential privately. Check manual SSH aliases before regenerating client
configuration. Use the Cloudflare path throughout setup. Verify a fresh
`ssh four-ts` login before changing the tunnel or its Access policy.

On the controller, in `infra/ansible/`, preview from a clean reviewed checkout:

```fish
ansible-playbook playbooks/hosts/setup-leap.yml --limit four -K --check
```

If the base image lacks Python, initial raw package discovery can run but
the remaining preview needs the package snapshot first. Review the proposed
packages. Deselect four on clients. Keep the existing device and share.
The packaged daemon uses `/var/lib/tailscale/tailscaled.state`. Record the
device ID and addresses privately. Never log out, print the state, or run
two daemons against it. Before rebuilding a host without a working firewall
guard, withdraw exit routes using the command below and verify that the
saved state has no advertised routes. Setup can reboot before installing
the guard.

Keep a private offline recovery copy of the stopped state outside Git at
mode 0600. Verify the packaged unit uses that same state path before login.

**The apply run reboots four automatically when a snapshot requires it.**
Start only during the agreed outage; there is no confirmation prompt.

On the controller, in `infra/ansible/`:

```fish
ansible-playbook playbooks/hosts/setup-leap.yml --limit four -K
```

If the guard changed and setup ended without rebooting **after**
configuration, schedule a further boot to load the permanent firewall and
service drop-in. Verify the tunnel again. Resolve any unexpected existing
identity before continuing; skip login on an already enrolled node.

On four via Cloudflare, in the home directory, for a fresh enrollment only:

```fish
sudo tailscale up --advertise-tags=tag:four --accept-routes=false --accept-dns=false --ssh=false
```

For a fresh identity complete browser login privately. For an upgrade, verify
the device ID, tag and addresses match the existing node. Investigate any
unexpected login prompt. Record the verified IPv4 in `tailnet_addresses`
for the `four-ts` client alias. Check direct SSH against the existing host key.

On the controller, in `infra/ansible/`:

```fish
ansible-playbook playbooks/hosts/activate-exit-node.yml --limit four -K --check
ansible-playbook playbooks/hosts/activate-exit-node.yml --limit four -K
```

Confirm exit approval and sharing in Machines; restore approval if needed.
Preserve `/var/lib/tailscale`. Keep Tailscale
DNS enabled on clients and **Use with exit node** off on custom nameservers
to use four's uplink resolver by default. Check for browser DNS overrides.

## Verification and recovery

The firewall requires a private IPv4 gateway and link-local IPv6 router on
`wlan0`. Verify both default routes survive forwarding and a router advertisement
renewal. The guard rejects private, on-link and container destinations from
the exit path. It leaves container internet egress to Docker. Inspect any
additional internally routed public prefixes before enabling the exit.

Test from another network, with local LAN access off. Compare public IPv4
and IPv6 egress and DNS with four. Verify that the shared client cannot
establish TCP to four's SSH port, a published container or a known LAN
listener. Confirm member and fleet SSH access to four, denial of new connections
from four to the fleet, and Docker egress.
Repeat after a scheduled reboot; activation in check mode should report no
change. `sim/test-tailscale-exit.sh` exercises isolated kernel packet paths;
`sim/test-host-configuration.py` uses controller and service stubs.

For rollback, deselect the node, revoke sharing and approval, then use
Cloudflare to withdraw the advertisement. Keep the guard and forwarding
settings while Docker uses them. If a boot fails, use the console to select
the previous snapshot; `/var/lib/tailscale` may survive rollback. Confirm
both access paths before restoring approval.

On four via Cloudflare, in the home directory, to withdraw the exit routes:

```fish
sudo tailscale set --advertise-exit-node=false
```
