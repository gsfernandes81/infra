# Fleet operations

Run `ansible-playbook` from `infra/ansible/` on the phone (Termux) or laptop
(WSL). This loads [the configuration](ansible.cfg), [inventory](inventory)
and roles. The development container cannot reach the fleet.

Moving an existing installation? Follow the [migration and recovery runbook](../docs/migration.md)
before the first apply.

**Choosing a target:** Host plays default to their entire target group. Narrow with
Ansible patterns such as `--limit one`, `--limit leap` or `--limit 'fleet:!zero'`. `-e deployment=torrents`
follows the repository's placement for that deployment. Use only the selectors
listed for the play: Ansible accepts extra variables even when a play ignores
them. Check the host names and selected resources in the preview.

Jump to [containers](#start-stop-or-deploy), [host maintenance](#fleet-and-operating-system),
[access and backups](#access-provisioning-and-backup) or [development](#development-and-clients).

## After a reboot

**Zero:** unlock the array, check the mount summary, then start Immich.
The second play requires `/media/immich` and all four existing containers.
It starts Redis, PostgreSQL, machine learning and the server in order, waiting
for health at each step. It doesn't pull images or apply configuration.

On the phone or laptop, in `infra/ansible/`:

```fish
ansible-playbook playbooks/storage/unlock.yml --limit zero -K
ansible-playbook playbooks/containers/start-immich.yml -K
```

| Play | Scope and consent |
| --- | --- |
| [Unlock arrays](playbooks/storage/unlock.yml) | **All fleet hosts** unless limited. `--limit three` selects the backup host. Add `-e 'only=^/media/backup$'` to match just that mount (regular expression). A passphrase authorises unlocking; Enter skips it. Already open volumes can be mounted without a prompt. Check the summary for skipped, failed or unreachable hosts. |
| [Start Immich](playbooks/containers/start-immich.yml) | Fixed to zero. Starts immediately. If a container is missing, investigate why before considering a deploy. |

Add `--check` to either play to read current state without unlocking or
starting. A preview of unlock leaves the array locked, so a subsequent
start preview will still refuse it.

Before unlocking, resolve any [interrupted fstab or crypttab update](#fstab--crypttab).
Even an already open volume can trigger a mount. On three this can start
Docker and overdue backup jobs. During migration follow the
[runbook](../docs/migration.md) before bringing storage online.

## Start, stop or deploy?

| Intent | Play | What a real run does |
| --- | --- | --- |
| Resume existing containers | [Start](playbooks/containers/start.yml) | Starts the selected containers, preserving their IDs. Missing containers need investigation. |
| Pause a deployment for maintenance | [Stop](playbooks/containers/stop.yml) | Stops the selection. Leaves containers and volumes in place. |
| Apply a reviewed Compose edit or image pin, or create missing containers | [Deploy](playbooks/containers/deploy.yml) | Plans Compose `up`. Can pull, build, start, create or recreate containers. A stopped service may start. |
| Reconcile a tunnel and deploy with installed credentials | [Bring up](playbooks/containers/bring-up.yml) | Provisions the tunnel before deploying. DNS and Access changes can persist if deployment fails. |

Use `-e deployment=<name>` for one deployment. Its [placement](host_vars/)
selects the host. For deploy, bring-up and deployment tunnel provisioning,
**omit `--limit`**: discovery runs on localhost and delegates to the owner.
A limit that excludes localhost can skip the whole operation with a successful
exit. An empty recap does not verify anything.

On the phone or laptop, in `infra/ansible/`, choose **one** preview:

```fish
ansible-playbook playbooks/containers/start.yml -e deployment=torrents --check -K
ansible-playbook playbooks/containers/stop.yml -e deployment=torrents -e services=torrent --check -K
ansible-playbook playbooks/containers/deploy.yml -e deployment=immich --check -K
ansible-playbook playbooks/containers/bring-up.yml -e deployment=calibre-web --check -K
```

Read the selection and plan. To proceed, repeat that command without `--check`.
**Apply runs without confirmation**, including in unattended sessions. It plans
again against current state. Review the command, inventory and delegated hosts
before releasing sudo credentials. `-K` and password helpers can authenticate
even for previews; they do not verify the plan.

### Start and stop

- For one deployment, optionally add `-e services=a,b` using Compose service
  names. Check them in the deployment's `compose.yaml`. Start Immich as a unit.
- **Without selectors, start and stop cover all assigned deployments.**
  `--limit one` narrows to one host. With both selectors, the deployment runs
  only if its owner matches the limit. Hosts with no matching deployments skip.
  This can interrupt the dev workspace. Check for active sessions first.
- Both use the installed `/opt/infra/<name>/` files. Start verifies
  required mounts for Immich, Syncthing, Samba and torrents, and skips completed
  one-shots. A failure may leave part of the selection changed; preview again
  to inspect it.

### Compose credentials

[Install one credential](playbooks/containers/credential.yml) without starting
containers. Select the host and Vault file together, for example
`--limit three -e vault_name=deployments/samba/env.vault`. Follow the [Vault preview](../docs/service-vault.md)
before applying. Replacing a differing file requires `-e '{"vault_rotate":true}'`.
The play makes no backup.

### Deploy

Commit, review and push the intended changes to `main` first. To change a
pinned image, update its reference in Git. Deploy doesn't select a newer pin.

1. `--check` stages only selected public inputs in private scratch space. Compose
   reads these against the installed environment and project directory. It cannot
   fully plan past missing images. Scratch files are removed on exit.
2. Check the file list, project, planned actions and outage risk before applying.
   A real run can pull missing images while planning. Use `-e files_only=true`
   for one deployment to install public files without pulling, building or activating. Bind changes
   can affect live processes even without `up`.
3. Apply installs the displayed files and runs the displayed activation, if
   any. A changed Samba or ingress file forces recreation during normal deploy:
   a running bind can retain the old inode. Dev builds during apply, so the
   final image may change more containers than a dry run predicts. Health and
   deployment probes follow `up`. A failure stops subsequent deployments.

**Before changing paths**, check active project labels against the explicit
`name:`, overrides, absolute `/media` paths and mount state, existing named
volumes, stopped services, and any uncommitted repairs. Preserve independent
access, the previous controller and old definitions, and private copies of
credentials and file metadata outside Git. Do not run competing operations.
The play overwrites approved files individually; an interruption can leave
mixed versions. Restore the previous files, modes, ownership and SELinux labels
before explicitly recovering service with the matching controller and project.
Retain data and volumes. After `files_only=true`, a normal deploy can report
no changes even when dev needs rebuilding or Samba or ingress still uses old
file contents. Rotating `tunnel.json` can likewise leave the old file bound.
When ready to activate these changes or recover a partial run, preview and
deploy that single project with `-e recreate=true` (omit `files_only`).
This rebuilds dev on a dev deploy and recreates all containers in the project.
Never start an intentionally stopped workload just to update its definition.
Ionic Traces remains unassigned and excluded. See [credential delivery](../docs/service-vault.md).

**Immich:** unlock and start the existing database first. Before `up`,
the [preparation hook](deploy-hooks/immich/prepare.yml) saves a database dump
outside the array in `/var/backups/immich` and keeps three. An upgrade may
migrate the database. `-e immich_dump=false` bypasses the dump; reserve it
for recovery with a verified backup and matching server version.

**Fleet reconciliation:** `-e deployment=all` processes eligible deployments
on one, three and zero in that order. It skips unchanged projects and can
create missing containers or restart stopped services without pausing between
projects. Use it only when every eligible project should be running. Preview
with `--check` first. A failure stops the run; earlier changes remain in place.
For one deployment only, `-e recreate=true` forces recreation even without
a change. Deploy has no service selector.

## Other playbooks

Use the linked filename after `ansible-playbook`, including `playbooks/`.
Start with `--check` and the selectors shown. Unless a prompt is described,
assume a real run can write immediately. A preview can still require credentials,
read APIs and fail on missing prerequisites. Keep credentials out of extra
variables, logs and shared transcripts.

### Fleet and operating system

| Play | Selection and effects |
| --- | --- |
| [Generate inventory](playbooks/hosts/inventory.yml) | `-K`. Requires `community.general` from [requirements.yml](requirements.yml) on the controller. A full run commits changed reports locally. Add `-e push=true` to push to `origin/main`. `-e commit=false` writes only. A limited or incomplete run can overwrite the local report with a partial one. |
| [Configure an installed host](playbooks/hosts/configure.yml) | Defaults to the full fleet. Requires privilege escalation. Applies controller files, [fstab & crypttab](#fstab--crypttab) on Leap, backup policy, the operator shell, deployment groups, boot policy and permanent firewall settings. Excludes credentials, packages and deployments. Preview with `--check`; add `--diff` selectively. |
| [Reboot](playbooks/hosts/reboot.yml) | **Defaults to the full fleet.** Waits for a changed Linux boot ID and checks the host identity again over SSH. |
| [Shutdown](playbooks/hosts/shutdown.yml) | **Defaults to the full fleet.** Requests immediate shutdown. Verify power state independently. |
| [Set up Leap](playbooks/hosts/setup-leap.yml) | `--limit one -K`. Installed hosts only. Checks committed controller inputs, reconciles packages, locks and pins, and runs configure. **Reboots automatically** when a snapshot requires it. |
| [Activate an exit node](playbooks/hosts/activate-exit-node.yml) | `--limit four -K`. After a [configured boot and owner enrollment](../hosts/four/leap/README.md), validate the firewall and identity, then advertise internet routes. Supports `--check`. |
| [Update Leap](playbooks/hosts/update-leap.yml) | `--limit one -K`. Updates packages and pinned tools and **reboots automatically**. Expect downtime and interrupted sessions. |
| [Prune Docker images](playbooks/containers/prune-images.yml) | `--limit one -K`. Deletes unused images and stale build cache. Leaves containers and volumes. `build_cache_days` defaults to 7; zero prunes all build cache. |

Before maintenance that can affect SSH, tunnels or boot, verify an independent
way in and a recovery procedure. Keep `--limit` off controller-only API operations.

### Power operations

On the phone or laptop, in `infra/ansible/`, use `-K` with `--limit one,two` for
two hosts or omit `--limit` for the entire fleet. Both plays check all selected
hostnames, platforms and Leap storage markers before the first request. `--check` previews the
operation without testing a power transition. **Apply has no confirmation.**
Requests run one host at a time in inventory order and stop on reported
failure. Use separate invocations when you need to verify a host before
proceeding. On Alpine the actions use OpenRC-compatible `reboot` and `poweroff`.

On Leap, an interrupted [fstab or crypttab update](#fstab--crypttab) blocks power
requests, setup and updates. Avoid concurrent maintenance. If the guard stops
a reboot after an update has staged a snapshot, inspect fstab, crypttab
and the pending snapshot before resuming. Keep the recovery marker intact.

Expect interrupted sessions and workloads. Save work, check pending snapshots
and arrange independent console access and a recovery plan first. Three needs
a capable helper on site. Shutdown also needs a way to restore power.
The shutdown action can accept a disconnect during the request; neither
its success nor an unreachable host establishes power-off. On an uncertain
result inspect the console before retrying. After boot verify access, mounts
and expected workloads, including [manual recovery steps](#after-a-reboot).

### Installed host configuration

`configure.yml` uses the current controller files directly, including local edits.
Inventory selects the platform and static wired addresses. Configuration
never starts or restarts services. Sudo policy, group membership and other
files can affect new sessions immediately. Removing an inventory entry leaves
installed files, data and running workloads in place.

`setup-leap.yml` assumes working SSH, sudo, existing identities (including
backup accounts), service credentials and recoverable storage. Confirm
independent access before setup. A required early reboot into a pending or
prerequisite snapshot must complete before configuration. Other missing
packages can go into a final snapshot after configuration. File changes alone
trigger no reboot, restart or firewall reload. Check access, workloads and
storage after any reboot. Use `configure.yml` for ordinary audits.

The play checks firewalld's Python API before writing on hosts with firewall
exceptions. Ordinary policy and network files use `copy`, with a private
`/root/infra-recovery-*` copy before content, owner or mode changes. Keep
recovery copies private: even a wired profile may contain local credentials.
File content diffs are suppressed for this reason.

`guarded_file` handles SSH, sudoers, tunnel configuration, OpenRC scripts
and FAT firmware. It validates access files before replacement and in place,
and verifies recovery without relying on another sudo invocation. FAT uses
mount permissions. On a post-install failure it restores the prior file and
metadata or removes a newly created file. Earlier changes remain in place.
Ordinary `copy` changes and interrupted runs require manual recovery. Verify
affected files and metadata from independent access before resuming.

The [sudo policy validator](module_utils/infra_sudoers.py) checks the active
policy during preview, before and after sudoers replacement, and after rollback.
If `visudo -c` reports only that `/usr/etc/sudoers` should be 0440, Leap can
pass with a single-link root:root 0444 regular file matching the installed
`sudo` RPM's mode, owner, group and SHA-256. An explicit parse must also succeed
with the same included files. Managed drop-ins still require 0440.

### fstab & crypttab

On Leap, the `fstab_crypttab` role edits mount entries in `/etc/fstab` and,
on zero and three, encrypted device mappings in `/etc/crypttab`. It does
not partition or format disks.

Before changing disks, adopt the current reviewed entries on each host. Confirm
independent console access, the selected OS snapshot, no pending update and
the recovery procedure first. Keep a trusted copy of
[infra_fstab_crypttab.py](module_utils/infra_fstab_crypttab.py) with the offline recovery
media. It runs with Python 3.9+ without Ansible or a host checkout.

On the controller in `infra/ansible`, for zero:

```fish
ansible-playbook playbooks/hosts/configure.yml --limit zero --tags fstab_crypttab --check --diff -K
ansible-playbook playbooks/hosts/configure.yml --limit zero --tags fstab_crypttab -K
ansible-playbook playbooks/hosts/configure.yml --limit zero --tags fstab_crypttab --check -K
```

Review the preview before applying. The final check should show no change.
The same role runs during Leap setup. Editing these files triggers no unlock,
mount, initramfs build or reboot.
Setup has its own service and package operations; use the commands above for
fstab and crypttab alone. Keep other editors and maintenance operations out of the window.

Edit `hosts/<host>/leap/fstab.append` as the full set of managed rows. On
zero and three, also edit `system/crypttab` there as a complete file. Preserve
the tracked header (root-owned mode 0644); fstab retains stricter read
permissions where present. Both files use the host's SELinux policy. Keep
`fstab_crypttab_manage_crypttab: true` and remove retired mappings from that file, even
when retiring the last mapping. One leaves crypttab alone. For each encrypted
filesystem, declare its primary mount, source and member names in
`fstab_crypttab_encrypted` in `host_vars`. Order that mount after every member,
including direct mapper sources, using systemd unit escaping
(`disk-a` becomes `disk\x2da`). All mounts of that source need `noauto,nofail`.
Mappings require `noauto`. Automatic UUID entries must resolve on the host.
Removing managed rows changes configuration only; data and mounts remain.

Initial adoption accepts exact unmarked entries and an absent, empty or
identical tracked crypttab. Other image and local fstab lines stay outside
the block, including rows with optional dump or pass fields omitted.
Managed rows require all six fields. Inspect conflicts privately and agree
on the correct inputs before retrying. A digest in the opening marker covers the managed rows and tracked
crypttab; local changes stop the run. Diffs omit unrelated lines. Leave
markers intact. The digest detects accidental edits; it cannot establish
ownership if both markers are removed.

The role locks `/etc` against concurrent storage runs. Before replacing
files it saves both states, including ownership, modes and extended
attributes, in `/root/infra-storage.pending` (0700 directory, 0600 file).
Each replacement is atomic; a crash can leave a mixed pair. Ordinary install
failures attempt verified rollback. A pending directory blocks another run.
Keep all copies private, including completed `infra-storage-installed-*`
and restored `infra-storage-restored-*` directories. Retain until the owner
has verified the host and approved cleanup.

After interruption, stop maintenance. From recovery media, mount the affected
snapshot and its matching `/root` at the correct paths below `/mnt/host`.
Verify those paths and SELinux support before restoring. The inspection
reports which files match the originals or replacements without printing
contents. Restore accepts only those states. If either differs or backup
verification fails, stop and reconcile privately with the owner.

On the rescue machine in the trusted recovery directory containing `infra_fstab_crypttab.py`:

```fish
sudo python3 -I infra_fstab_crypttab.py inspect --root /mnt/host
sudo python3 -I infra_fstab_crypttab.py restore --root /mnt/host
```

For a completed run, add `--backup infra-storage-installed-…` to both
commands using the directory basename reported during apply. This requires
the installed pair to be unchanged. Restoration verifies both originals,
including original absence. Confirm the boot snapshot and storage before
resuming. Reconcile controller inputs before running configuration again.

### Access, provisioning and backup

Inventory selects zero as sender and three as receiver. The [backup role](roles/backup)
owns the restricted public keys, SSH trust, rsync and sudo rules, Snapper settings
and units. Legacy system-file paths link to the same inputs. Verify fingerprints
before changing trust. Private keys stay on their original hosts. Notification
credentials require an explicit operation.

Configuration requires the installed system identities with locked passwords,
their own groups and matching shells and homes. Stop and reconcile any mismatch
against the original numeric IDs and data ownership before retrying. The play
manages root-owned homes and `.ssh` without recursing. It enables zero's hourly
timer for boot. Three's persistent timers depend on the array mount. Configuration
does not unlock the arrays, populate data directories, take snapshots or run a pull.

Cloudflare plays use the controller's private token file. Review
[the account and file settings](group_vars/all.yml) before first use.
An interrupted run can leave real API resources behind. Inspect them and the
local credential files before retrying.

| Play | Selection and effects |
| --- | --- |
| [Create host tunnel](playbooks/cloudflare/host-tunnel.yml) | `--limit <new-host> -K`. Only for a first tunnel. Creation needs boolean `new_tunnel=true`. Retains recovery material privately on the controller and creates DNS. See [capture and recovery](../docs/service-vault.md#host-tunnels-and-backup-notifications). |
| [Install host tunnel credential](playbooks/cloudflare/host-credential.yml) | `--limit <host> -K` with the Vault password file. Validates the tunnel ID and installs the designated host JSON without activation. |
| [Create deployment tunnel](playbooks/cloudflare/deployment-tunnel.yml) | `-e deployment=calibre-web -K`. Reconciles tunnel, DNS and requested Access rules. For a new sidecar see [credential delivery](../docs/service-vault.md). |
| [Create browser login](playbooks/cloudflare/browser-login.yml) | `-e host=three -e subdomain=syncthing-three`. Configures Access and DNS for a hostname on an existing host tunnel. |
| [Create fleet SSH access](playbooks/cloudflare/fleet-ssh-access.yml) | `-e host=one`. Manages Cloudflare Access for that host. `-e remove=true` removes access; review the play first. |
| [OpenCode remote access](playbooks/cloudflare/opencode-access.yml) | Run on the token-owning controller from a review branch. Updates Access, DNS and `dev/cloudflared.yml`. |
| [Create restore key](playbooks/storage/create-restore-key.yml) | `--limit zero -K`. Requires the tailnet. Creates a missing restore key and reports public details for three. |
| [Store backup notification URL](playbooks/storage/store-backup-ntfy-url.yml) | `--limit zero -K` with the Vault password file. Delivers a root-only topic URL. Add `-e '{"ntfy_test":true}'` to post one test after delivery. No current backup-age check consumes it. |

### Development and clients

| Play | Selection and effects |
| --- | --- |
| [Provision dev container](playbooks/dev/provision.yml) | Defaults to `dev`. Configures the edge and host files. Deploy `dev` separately. |
| [Start dev workspace](playbooks/dev/start.yml) | `--limit one -K`. Runs `make up` from `/opt/infra/dev`. For existing containers only, use general start; for reviewed changes, deploy. |
| [Add authorised keys](playbooks/dev/add-authorized-keys.yml) | `-e client_pubkey_file=~/laptop.pub`. Appends a public key to selected dev listeners on one. |
| [Configure client SSH](playbooks/clients/ssh-config.yml) | Run on each client. `--tags ssh` selects configuration, `--tags access` selects tokens. The full play can change local files and Cloudflare. |
| [Set up Emacs](playbooks/clients/emacs.yml) | Run locally on Termux or Arch (`-K` on Arch). Installs packages and configures the client. |
| [Server runners](playbooks/runners/server.yml) | Fixed to one. `-e actions_runner_action=status -K` inspects. Default **install** applies to the allowlist. Requires committed controller runner inputs. |
| [Laptop runners](playbooks/runners/laptop.yml) | Run locally on g14 under WSL. Same selectors and install default. See [runner operations](../docs/github-actions-runners.md) for prerequisites, filters and removal. |

## Assigning a deployment

Each Docker host lists `compose_deployments` in its [host_vars file](host_vars/).
Use literal strings and quote names like `"on"` that YAML readers may interpret
as booleans. Each name must have a `deployments/<name>/compose.yaml` and exactly
one owner. Unassigned directories are inactive. For `deployment=all`, lower
`compose_deploy_order` values run first (default 0); ties use host name, then
deployment name. This order applies only to Compose rollout.

Declare `x-required-mounts` at the top level of each assigned Compose file.
For example, `x-required-mounts: [/media/backup]` requires that filesystem before
start or deploy. Use `[]` when no mounts are needed. Compose ignores this
extension. Ansible reads it from the controller without expanding `.env`.

Changing ownership here does not migrate data, secrets, volumes or containers.
Plan the transfer and shutdown on the old host before starting the new copy.

### Standalone host tools

For a read-only application audit, transfer `bin/check-sources` and the
reviewed `deployments/<name>/SOURCE` files for that host into temporary
storage, keeping the `<name>/SOURCE` layout. Run the script as the checkout
owner with the directory containing those folders and the actual application
source root as its two arguments. Check each source root separately. No
`.env` or remote credentials are needed. Garmin deployment also verifies its
pin directly. Preserve application Git trees and independent dev workspaces.

For hardware reports, stage `bin/hw-inventory` with the corresponding
`hosts/<name>/hw-inventory.toml` if present, preserving relative paths.
Use `--stdout` and review the report privately before updating the controller.
`bin/check-boot-layout` and three's `make-backup` run standalone. The latter
formats a drive; never use it to recover an existing array.

### Rebuilding an existing Leap host

Automated bare-metal recovery is unavailable pending
[issue #87](https://github.com/gsfernandes81/infra/issues/87). Before any
cutover, retain the working controller and its dependencies, existing host
checkouts, recovery media, identity material, service credentials and data
backups, including named volumes such as `garmin-mcp_garmin-tokens`.
Verify independent console access and a tested rescue environment with the
[fstab & crypttab recovery tool](module_utils/infra_fstab_crypttab.py). Do not proceed if
recovery depends on rebuilding installation media from this revision.

## Maintaining the plays

Files beginning with `_` are internal. Public plays select targets and order
operations. [Roles](roles/) share Compose discovery and
lifecycle tasks, runner management and Cloudflare API operations. Their
`meta/argument_specs.yml` files describe the inputs to parameterised entry points.

[Deployment hooks](deploy-hooks/) run once per deployment on the controller
with `dep.host`, `dep.name` and `dep_dir`. Delegate host work explicitly.
`preflight.yml` checks prerequisites before the plan. The Samba storage check also runs before a general start.
`prepare.yml` runs during apply, before `up`. `probe.yml`
checks the running deployment after health checks. Keep hooks specific to the
deployment and avoid logging interpolated Compose configuration.
