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

* Four can initiate any connection to `tag:fleet`, including direct access to
  services behind Cloudflare Access. The usual Leap peer check targets zero.
* Direct members and `tag:fleet` can reach four on TCP 22. OpenSSH still
  requires a key. The existing SSH client aliases use Cloudflare independently.
* External recipients get internet use via four. Use **Share** with **Allow
  use as an exit node**. Inviting someone as a full member gives them member
  permissions instead. Add a policy test with the recipient's actual login
  denying `tag:four:22` and `tag:fleet:22` before saving. Check the same
  destinations from a member login expecting success.

## Move from temporary to packaged Tailscale

After the controller migration, plan an outage. Confirm `ssh four-cf` works
independently, verify the host key, and arrange onsite `kevin` console access
and a known-good snapshot. Preserve the Wi-Fi profile, SSH keys and tunnel
credential privately. Check manual SSH aliases before regenerating client
configuration. Use the Cloudflare path throughout setup.

On the controller, in `infra/ansible/`, preview from a clean reviewed checkout:

```fish
ansible-playbook playbooks/hosts/setup-leap.yml --limit four -K --check
```

If the base image lacks Python, initial raw package discovery can run but
the remaining preview needs the package snapshot first. Review the proposed
packages. Deselect four on clients, withdraw exit approval and revoke the old
share. The temporary daemon uses `--state=mem:`; stopping it loses its identity.
Never copy that state or run both daemons together.

On four via Cloudflare, in the home directory, only for the temporary installation:

```fish
sudo systemctl stop tailscaled-temp.service
```

On the controller, in `infra/ansible/`:

```fish
ansible-playbook playbooks/hosts/setup-leap.yml --limit four -K
```

Confirm package reboots during the outage. A reboot clears the temporary
rules and forwarding settings. If setup ends without rebooting **after**
configuration, schedule a further boot to load the permanent firewall and
service drop-in. Verify the tunnel again. Resolve any unexpected existing
identity before continuing; skip login on an already enrolled node.

On four via Cloudflare, in the home directory, for a fresh enrollment only:

```fish
sudo tailscale up --advertise-tags=tag:four --accept-routes=false --accept-dns=false --ssh=false
```

Complete browser login privately. Confirm the new device and tag, retire the
old ephemeral record, and record the new verified IPv4 in `tailnet_addresses`
for the `four-ts` client alias. Check direct SSH against the existing host key.

On the controller, in `infra/ansible/`:

```fish
ansible-playbook playbooks/hosts/activate-exit-node.yml --limit four -K --check
ansible-playbook playbooks/hosts/activate-exit-node.yml --limit four -K
```

Approve only the exit routes in Machines and reissue the share. Keep Tailscale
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
listener. Confirm member SSH, four-to-zero connectivity and Docker egress.
Repeat after a scheduled reboot; activation in check mode should report no
change. `sim/test-tailscale-exit.sh` exercises isolated kernel packet paths;
`sim/test-host-configuration.py` uses controller and service stubs.

For rollback, deselect the node, revoke sharing and approval, then use
Cloudflare to withdraw the advertisement. Keep the guard and forwarding
settings while Docker uses them. If a boot fails, use the console to select
the previous snapshot; `/var/lib/tailscale` may survive rollback. Confirm
both access paths before restoring approval. No snapshot restores an
ephemeral identity.

On four via Cloudflare, in the home directory, to withdraw the exit routes:

```fish
sudo tailscale set --advertise-exit-node=false
```
