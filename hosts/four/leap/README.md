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

## Move from temporary to packaged Tailscale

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
The interim daemon and the upstream RPM both use
`/var/lib/tailscale/tailscaled.state`. Record the device ID and addresses
privately. Never log out, print the state, or run two daemons against it.
Withdraw the exit routes before the first package boot: the Ansible firewall
guard loads only after configuration. If these checks fail, stop and inspect
the running service before proceeding.

On four as root via Cloudflare, from any directory, for the interim installation:

```fish
bash -euc '
test -s /var/lib/tailscale/tailscaled.state
if systemctl is-active --quiet tailscaled-interim; then
    /run/tailscale-temp/tailscale --socket=/run/tailscale-temp/tailscaled.sock set --advertise-exit-node=false
    systemctl stop tailscaled-interim
elif systemctl is-active --quiet four-exit; then
    /usr/local/bin/tailscale-interim set --advertise-exit-node=false
    systemctl stop four-exit
else
    echo "No active interim service; verify the local identity and advertisements first." >&2
    exit 1
fi
if test -f /etc/systemd/system/four-exit.service; then
    systemctl disable four-exit.service
fi
if pgrep -x tailscaled >/dev/null; then exit 1; fi
'
```

Keep a private offline recovery copy of the stopped state outside Git at
mode 0600. Verify the packaged unit uses that same state path before login.

**The apply run reboots four automatically when a snapshot requires it.**
Start only during the agreed outage; there is no confirmation prompt.

On the controller, in `infra/ansible/`:

```fish
ansible-playbook playbooks/hosts/setup-leap.yml --limit four -K
```

An automatic reboot clears the temporary
rules and forwarding settings. If setup ends without rebooting **after**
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
After the packaged service passes reboot checks, remove only the disabled
`/etc/systemd/system/four-exit.service`, `/etc/four-exit.nft` and the two
`/usr/local/bin/{tailscale,tailscaled}-interim` executables, then reload
systemd. Preserve `/var/lib/tailscale`. Keep Tailscale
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
