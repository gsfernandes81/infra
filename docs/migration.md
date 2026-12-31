# Moving installed hosts to controller delivery

**Hold for independent Stage 4 review and explicit owner approval.** This is
the procedure for a later owner-operated window. No live checks are due now.
Budget downtime for SSH/tunnels, applications, builds, backup and recovery.
Agree a stop time leaving room for restoration. Work **one → two → zero → three → four**,
finishing verification on each before the next. Stop on any error, skipped
target, unexplained drift or missing evidence. Resolve with the owner before
continuing. Run commands individually in private fish sessions; substitute
observed paths and selectors in the examples. Never record terminal sessions,
expanded Compose configuration, raw inspect output or credentials.

For an offline rehearsal, use Linux with fish, Python 3, Ansible Vault, GNU
tar and user xattrs. The [test](../sim/test-migration.py) uses temporary
directories, synthetic inputs and a Docker stub.

In the development container, in `infra/`:

```fish
python3 sim/test-migration.py -v
```

## Freeze and preserve both sides

Before switching **either** controller, privately establish the last working
revision from actual successful operations, local changes and environment on
each. `771a6f2`, a PR head, host HEAD and today's main are insufficient evidence.
If uncertain, stop. Keep the working controller intact and offline-capable,
including its original paths, Python environment, collections, binaries, SSH
configuration, wrappers and private authentication. Preserve an independently
bootable encrypted backup and test it disconnected. Record versions and actual
search paths; requirement ranges alone cannot recreate them.

On each old controller, in the working `infra/ansible/`:

```fish
git rev-parse HEAD
git status --short --ignored
python3 --version
ansible-playbook --version
ansible-galaxy collection list
ssh -V
```

Make a separate recovery checkout on a private Linux filesystem at the verified
full SHA. Retain the old requirements and exact installed packages, including
system packages and offline installers. Reproduce reviewed local fixes privately.
Verify the old inventory and syntax with the preserved environment and an actual
old entry point (adjust the example for that revision). Never run old sync,
verify or deployment plays for recovery: `host_checkout` can fetch main and
reject changed upstream even from an old controller.

On the old controller, in the working `infra/`:

```fish
umask 077
read -P 'Verified previous full SHA: ' previous
mkdir -m 700 ~/infra-recovery
and git clone --no-local --no-checkout . ~/infra-recovery/old
and git -C ~/infra-recovery/old switch --detach $previous
and git -C ~/infra-recovery/old rev-parse HEAD
```

On the recovery controller, in `~/infra-recovery/old/ansible/`:

```fish
ansible-playbook --version
ansible-galaxy collection list
ansible-playbook --syntax-check playbooks/containers/deploy.yml
```

Keep manual `four` SSH aliases (including all local variants) outside every
managed block, before matching defaults. Preserve private copies of the complete
configs and wrappers on Termux, WSL and Windows where used. Compare effective
user, host, port, identity, host-key alias and proxy/jump against the known good
values before and after; include every actual alias in this list. Use `ssh.exe`
for the Windows copy from WSL. Review client and inventory changes separately
before applying them. Leave `origin/four` untouched.

On each controller, in `~/.ssh/`:

```fish
for alias in four four-cf four-ts one two zero three
    ssh -G $alias | grep -E '^(user|hostname|port|identityfile|hostkeyalias|proxycommand|proxyjump) '
end
```

Use separate clean new checkouts and isolated dependencies on laptop and phone.
Check [requirements](../ansible/requirements.yml), actual versions, trusted
callbacks, SSH host keys and private temp directories. After approved integration
verify HEAD equals the agreed main SHA on both, including reviewed ciphertext
before delivery. Freeze changes, jobs, unattended updates, host Git pulls and
other operators. Never reset a host, move its checkout or remove its Git access.

On each new controller, in `infra/ansible/`:

```fish
git status --short --ignored
git fetch origin main
git rev-parse HEAD FETCH_HEAD
ansible-playbook --version
ansible-galaxy collection list
ansible-inventory --graph
ansible-playbook playbooks/hosts/configure.yml --syntax-check
```

## Owner-only credential transition

After policy approval, before cutover, use the [Vault contract and exclusions](service-vault.md)
and [exact manifest](../vault/manifest.json). Provision the same random password
and tested private offline recovery on both controllers. No keys, plaintext,
private comparisons or recovery media to agents, CI or Git. Disable logging,
tracing, editor backups, cloud sync and retained Ansible files. Use encrypted
private storage, directories 0700, recovery files 0600, no symlinks or shared
ACLs. Check space and parents. Work one payload at a time with writers frozen.

Locate the actual environment, including ignored files, from working directory,
ordered config files, `--env-file`, shell overrides and running binds. Find
sidecar JSON via the old credentials bind (`TUNNEL_CREDENTIALS` or dev's
`HUB_SECRETS`), host JSON at `/etc/cloudflared/<host>.json` and zero's optional
`/var/lib/backup-alert/ntfy-url`. Reconcile controller copies, Garmin consent,
installed values and known account/tunnel IDs privately. Stop for ambiguity,
missing originals or conflicting sources. No generation, API writes or rotation.

Example for Samba; use a fresh directory per payload. Trust the SSH account
and private home before staging. Verify a regular single-link source, no
untrusted path components, no session recording. For root-only sources use
this same restricted copy procedure. Never pipe secret bytes through a PTY.

On three, in the actual legacy Samba project directory as the SSH user:

```fish
umask 077
set stage (mktemp -d ~/capture.XXXXXXXX)
and sudo install -m 600 -o (id -u) -g (id -g) .env $stage/original
and sudo cmp -s .env $stage/original
and echo $stage
```

On the owner laptop, in a clean private credential review checkout `infra/`:

```fish
umask 077
set private (mktemp -d ~/.config/infra/capture.XXXXXXXX)
and read -P 'Absolute remote staging directory: ' stage
and scp three:$stage/original $private/original
and chmod 600 $private/original
and cp $private/original $private/input
```

Keep `original` untouched. Privately review `input` with a secure editor.
Use complete native payloads; remove obsolete tunnel path assignments only
from the new environment. Check simple unique assignments, absolute data
paths, dev profile and [input constraints](../ansible/playbooks/files/compose-inputs.py).
Keep identities, private signing keys, runtime state and operator credentials
out. Stop for owner classification of embedded or unused keys. Never include
secrets in a build context. Use a clean default Vault configuration without
Vault IDs. For existing envelopes skip encryption and compare only.

On the owner laptop, in the credential review checkout `infra/`:

```fish
set pass ~/.config/infra/vault-password
set out vault/deployments/samba/env.vault
mkdir -p (dirname $out)
and test ! -e $out
and test ! -L $out
and ansible-vault encrypt --vault-password-file $pass --output $out $private/input
```

On the owner laptop, in the credential review checkout `infra/`:

```fish
test -s $private/input
and ansible-vault decrypt --vault-password-file $pass --output $private/check $out
and cmp -s $private/input $private/check
and echo matched
```

Require a fresh check path each time. Resolve mismatches with the owner; never
overwrite competing ciphertext. Verify the envelope header and decrypt on both
controllers using trusted private transfer and comparison before authorising
delivery. Stage only the exact encrypted path for separate owner review.

On the owner laptop, in the credential review checkout `infra/`:

```fish
git add -- $out
and git diff --cached --name-only
and bin/check-secrets
```

Reconcile both clean controllers after review. Recheck sources against originals
before cutover, remove temporary transfer copies after verification and inspect
temp areas. Keep protected originals for rollback. Keyless checks cannot
establish authenticity or equivalence.

## Repeat for each host

Confirm an independent working console, privileged login that survives broken
sudo/SSH, trusted rescue media and an agreed recovery procedure **before any
access-sensitive work**. Test local consoles on one, two and zero. For remote
three require a capable on-site helper, tested console, recovery media, power
control and independent communication throughout; defer without them. Keep
an existing session and privileged console open. Recovery must work without
new installation media, network, Git or a functioning tunnel.

### Baseline and stop conditions

No unlock, mount, Docker query (socket activation) or job restart yet.
Before touching zero, include three's receiver in the backup pause below;
arrange its helper and console first. If three cannot participate, defer
the coupled work. Keep the application cutovers sequential.

Choose a single literal target each time. Verify fingerprints independently,
fresh logins and sudo; repeat after configuration, activation and recovery.

On the new controller, in `infra/ansible/`:

```fish
set h one
ssh -S none -t $h 'hostname -s; sudo -v'
set alternate "$h-ts"
if test $h = two
    set alternate two-local
end
ssh -S none -t $alternate 'hostname -s; sudo -v'
ansible-playbook playbooks/hosts/configure.yml --limit $h --check -K
```

On the target, in the existing host infrastructure checkout if present:

```fish
pwd -P
git rev-parse HEAD
git status --short --ignored
git diff --name-status
git diff --cached --name-status
```

Preserve that exact tree, symlink targets, untracked repairs, ignored inputs
and external files at their original paths. Check actual application trees
separately. Record OS, init, Python, SSH and service versions, account IDs,
shells, groups, policy, runtime and boot states and current mounts privately.
Treat changed accounts, firewall rules or unit enablement/masks as a stop for
a separately agreed reversible plan; this procedure assumes those already
match. Check [role destinations](../ansible/roles/) even when preview is quiet.

On each target, in `/`, as root at the retained console:

```fish
hostname -s
cat /etc/os-release
python3 --version
sshd -t
if test -d /run/systemd/system
    /usr/local/bin/cloudflared --version
else
    /usr/bin/cloudflared --version
end
df -h
```

On two only, in `/`, as root:

```fish
rc-status -a
rc-update show
sh -n /etc/init.d/cloudflared
```

For each Leap host, bring the reviewed [sudo policy validator](../ansible/module_utils/infra_sudoers.py)
on trusted recovery media. Verify its SHA-256 against the approved controller
copy before running it as root. Substitute its actual absolute path below.

On one, zero and three individually, in `/`, as root:

```fish
python3 -I /mnt/recovery/infra_sudoers.py
systemctl show transactional-update.timer -p LoadState -p ActiveState -p SubState -p Result
systemctl --failed
systemctl list-timers --all
systemctl list-unit-files --state=enabled,masked
snapper list
btrfs subvolume get-default /
for path in / /etc /root /usr/local /opt /boot/efi
    findmnt -T $path -o TARGET,SOURCE,FSTYPE,FSROOT
end
findmnt -o TARGET,SOURCE,FSTYPE
lsblk -f
test ! -e /root/infra-storage.pending; and test ! -L /root/infra-storage.pending
getenforce
```

Require `Full sudo policy validated` on the **actual Leap host**. The validator
runs `visudo -c` and handles only the [verified Leap vendor mode](../ansible/README.md#installed-host-configuration).
Stop on failure; never change vendor permissions to pass this check.
Require the update timer
masked and inactive with successful result, expected timers healthy and no
unexplained failed units. Repeat after apply and recovery. Never apply
disposable guest fixture fixes. Resolve pending transactions, snapshot/default
root differences or storage markers before proceeding. Verify which `/etc`
will boot; `/opt`, `/usr/local`, `/root`, FAT and data may be independent.
Protect the current bootable snapshot against cleanup. Snapshots can retain
secrets and cannot restore all these paths together.

### Pause backup before any unlock

**Zero and three only, once as a pair.** Skip to the container baseline on
one and the host checklist on two. When moving from zero to three, verify
the existing holds and original record; never recapture stopped state as
the baseline. Include this pause in the agreed outage and recovery plan.

Before even an early baseline unlock, check **both** endpoints above.
Refuse unlock or mount during a pending transaction, including a dangling
`/root/infra-storage.pending` link, unreadable state or an uncertain snapshot.
Use offline recovery below. Repeat the marker check immediately before every
unlock and thaw; keep competing operations excluded. Treat this as an
operator gate even when using `storage/unlock.yml`.

Review installed definitions and effective dependencies against the
[sender](../ansible/roles/backup/files/sender/) and
[receiver](../ansible/roles/backup/files/receiver/). Record boot ID, mount,
Docker/socket, timers, workers, masks (including runtime), enabled state,
drop-ins and next triggers privately. No outstanding manager reload, failed
units, conflicting drop-ins, queued starts or unexplained dependencies.
Leave pre-existing masks and disabled policy intact; stop for owner review
on masked or missing participants. Never unmask or enable to get a passing
check. Hold other schedulers and manual writers by agreement.

On three first, then zero, in `/`, as root in separate retained fish sessions:

```fish
set boot (cat /proc/sys/kernel/random/boot_id)
switch (hostname -s)
    case three
        set timers backup-pull.timer backup-scrub.timer
        set workers backup-pull.service backup-snapshot.service backup-scrub.service
        set array /media/backup
    case zero
        set timers snapper-immich.timer
        set workers snapper-immich.service
        set array /media/immich
end
systemctl show $timers $workers docker.service docker.socket (systemd-escape -p --suffix=mount $array) -p Id -p LoadState -p ActiveState -p SubState -p UnitFileState -p FragmentPath -p DropInPaths -p NeedDaemonReload -p Wants -p PartOf -p NextElapseUSecRealtime
systemctl list-jobs
```

Three's `media-backup.mount` **wants** Docker and both timers; `PartOf`
propagates stops. Both timers can catch up on start. Stopping them alone
doesn't survive mount activation. A runtime mask can lose to a unit in
`/etc/systemd/system`. Instead temporarily condition each timer on the
absence of its own drop-in. When three is locked also fence inactive
Docker before mounting. Require Docker and its socket idle then; exclude
socket users. Zero's timer is boot-enabled, hourly and nonpersistent;
its service checks the mount. Verify zero's Docker store independently.

Use only trusted real directories under `/run/systemd/system`, no symlinks
or previous fence files at any precedence. Record the lists `resume` and
`held` independently before installing anything. Require `resume` to match
the recorded active timers exactly. Stop on any failed step, retaining the
partial list and existing holds for recovery.

On three first, then zero, in `/`, as root:

```fish
set -g resume
set held $timers
if test (hostname -s) = three; and not mountpoint -q /media/backup
    set -a held docker.service
end
function record_jobs
    for unit in $held $workers
        test (systemctl show -p LoadState --value $unit) = loaded; or return 1
    end
    for unit in $timers
        switch (systemctl show -p ActiveState --value $unit)
            case active
                set -ga resume $unit
            case inactive
            case '*'
                return 1
        end
    end
    echo held $held resume $resume
end
record_jobs
```

Stop the timers, let in-flight work finish including the pull's `OnSuccess`
snapshot, and check the queue again. Require each worker inactive, successful
and no running scrub or partial pull. Never kill a pull or interrupt cleanup.

On three first, then zero, in `/`, as root:

```fish
systemctl stop $timers
and systemctl show $timers $workers -p Id -p ActiveState -p SubState -p Result
and systemctl list-jobs
```

On each endpoint, in `/`, as root after draining:

```fish
function hold_jobs
    for unit in $held
        test (systemctl show -p LoadState --value $unit) = loaded; or return 1
        test (systemctl show -p ActiveState --value $unit) = inactive; or return 1
        set file /run/systemd/system/$unit.d/99-infra-migration.conf
        mkdir -p (dirname $file); or return 1
        printf '[Unit]\nConditionPathExists=!%s\n' $file >? $file; or return 1
    end
    systemctl daemon-reload; or return 1
    systemctl show $held -p Id -p DropInPaths -p Conditions -p ActiveState
end
hold_jobs
```

Require each effective negated condition, exact path and inactive state.
Recheck after every reload and mount. Do not proceed on any discrepancy.
These holds vanish at reboot; prohibit reboot and remount, and re-establish
the baseline after any interruption. Keep the timers held through **both**
cutovers. Expected inactive held units are exceptions to repeat health checks.

For an agreed early unlock only, verify the actual device IDs, installed
tables and generated units first. Require no active or restarting containers
or other writers using the affected paths, including zero's dependent mounts;
defer if uncertain. Select just the intended array (substitute
`zero` and `^/media/immich$` together for zero). Check both members on zero
and its dependent Syncthing mount. A skipped volume fails this gate.

On the new controller, in `infra/ansible/`, for the selected array:

```fish
ansible-playbook playbooks/storage/unlock.yml --limit three -e 'only=^/media/backup$' --check -K
```

On the selected endpoint, in `/`, as root immediately before unlock:

```fish
test ! -e /root/infra-storage.pending; and test ! -L /root/infra-storage.pending; and echo clear
```

On the new controller, in `infra/ansible/`, only after confirming `clear` and the holds:

```fish
ansible-playbook playbooks/storage/unlock.yml --limit three -e 'only=^/media/backup$' -K
```

Check mount identity, subvolumes, owners and labels before releasing any
writers. If Docker was inactive, **defer** Docker inspection and migration.
Do not start it to obtain a baseline: restart policies can start containers.
On cancellation return a temporarily opened array to its recorded state under the holds
using the agreed lock procedure after confirming no users or jobs. Release
holds without starting inactive units as below. Arrange a separate approved
operational baseline before rescheduling. Never silently adopt mount-triggered
activity as the previous running set.

### Container baseline

Only query an already running Docker daemon with confirmed storage.
Require Compose ≥5.5.0, matching root/operator plugin and correct daemon.

On the current Leap host, in `/`, as root:

```fish
docker version
docker compose version
docker ps -a --no-trunc --format '{{.ID}} {{.Names}} {{.Status}}'
docker volume ls
```

On the current Leap host, in `/`, as root:

```fish
for id in (docker ps -aq --no-trunc)
    docker inspect -f '{{.Name}} {{.Image}} {{.Config.Image}} {{.Config.User}} {{.HostConfig.RestartPolicy.Name}} {{.State.Status}} {{.State.ExitCode}} {{if .State.Health}}{{.State.Health.Status}}{{end}} {{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}} {{index .Config.Labels "com.docker.compose.project.working_dir"}} {{index .Config.Labels "com.docker.compose.project.config_files"}} {{range .Mounts}}{{.Type}}:{{.Name}}:{{.Source}}:{{.Destination}}:{{.RW}} {{end}}' $id
end
```

Match every container to its intended project, services, profiles, networks,
ordered overrides, actual image IDs, volumes and resolved bind paths. Record
stopped, completed and deliberately missing services. Verify mount sources,
UUIDs and subvolumes with `findmnt -T` on **each** required path. Reject
fallback directories. Compare owner/group, ACL, mode and SELinux context.
For each mutable tag preserve the running image by ID under a unique local
recovery tag before pulls/builds; ensure immutable references still resolve
offline. Preserve Docker storage, plugin, external build sources and verified
offline image backups. No pruning. Refuse version/schema changes without
separate tested data recovery and owner approval.

On the current Leap host, in `/`, as root, for a mutable image example:

```fish
set image (docker inspect -f '{{.Image}}' dev)
and docker image tag $image infra-recovery/dev:before
and docker image inspect -f '{{.Id}}' infra-recovery/dev:before
```

### Host-specific checklist

| Order | Checks before and after; process projects individually |
| --- | --- |
| one | Static wired profile, `devstack` 1001, Docker mount dependencies, fstab only. `calibre-web` library/config on `/media/calibre`, `dev` real directory behind symlink, `garmin-mcp`, `send2ereader`, `torrents` VPN and Syncthing storage. Preserve all sidecar credentials, dev sessions/workspace volumes, `or3-dev_or3-ssh-host`, external key paths readable by 1001, profile and `.dockerignore` allowlist. Check clean Garmin source including ignored files, `SOURCE` pin, absolute `SRC_ROOT`, URL and `garmin-mcp_garmin-tokens`. Verify books, tunnel readiness, workspace access, token continuity, VPN routing and sync. Leave Ionic Traces excluded. |
| two | Alpine/OpenRC only: SSH drop-in, cloudflared config, init script and existing host tunnel credential. Verify service status, boot runlevels and fresh access. Skip Leap, storage, backup and container steps. |
| zero | Static network, permanent Syncthing firewall policy, sender identity, restricted backup key and hourly snapshot timer. Verify both encrypted members of `/media/immich`, separate upload and PostgreSQL paths, `immich` override including server-cache volume, model cache, existing healthy database and tested matching dump. Preserve an independent copy before the hook rotates dumps. Check all four services and sample media reads; verify `syncthing` on `/media/syncthing`. |
| three | Reconfirm helper. DHCP, fan, mounted FAT firmware, receiver accounts, fingerprints, restricted restore access, absent `/rsyncd-munged`, permanent firewall and mount-gated Docker/pull/scrub. Verify encrypted `/media/backup`, `samba` share and relocated `smb.conf`, `syncthing-three` identity and data. Check authenticated share reads and sync. Verify backup both directions below. |
| four | Follow the [exit-node handoff](../hosts/four/leap/README.md) in a separate window. Keep zero and three's backup timers running. Preserve Wi-Fi, OpenSSH, the tunnel credential and the stopped Tailscale identity. Verify both routes before changing either. No Compose deployments. |

### Preserve and prove recovery

Quiesce writers and scheduled jobs by agreement; record how to resume only
previously active jobs. Require verified recoverable data backups (including
databases, media, volumes, identity and token state) at a consistent point.
Keep writes fenced through acceptance where rollback could lose them.
Archive configuration separately. Use GNU tar with ACL, xattr and SELinux
support on Linux, including on Alpine via trusted rescue tools if needed.
Use a fresh root-only encrypted recovery directory outside sources, with free
space and a verified independent copy. Test extraction privately before writes.

Build `paths` from **existing** reviewed destinations relative to `/`, one
argument per path. The example starts with common files. Add applicable
[access](../ansible/roles/host_access/vars/main.yml),
[Leap](../ansible/roles/leap_system/vars/main.yml) and
[backup](../ansible/roles/backup/vars/main.yml) files, backup home and `.ssh`
directory metadata, restricted keys, sudoers, NetworkManager profile, MOTD,
unit links, host and deployment credentials, old project inputs and existing
`opt/infra` inputs. Include actual files behind links separately. No recursion.
Record **absent** destinations separately for reversal. Handle FAT separately
with a byte copy and `cmp -s` on the verified mount (permissions come from
mount options). Keep fstab, crypttab and their transaction backups separate.
Check trusted parents, single-link regular files or known links and no races.

On the target, in `/`, as root:

```fish
umask 077
set safe (mktemp -d /root/migration.XXXXXXXX)
and echo $safe
set paths etc/ssh/sshd_config.d/10-infra.conf etc/cloudflared/config.yml
set -a paths etc/cloudflared/(hostname -s).json
```

Example extensions for two and one respectively; include only confirmed
existing paths. Preserve the completed list and absolute recovery directory
privately for use after session loss.

On two, in `/`, as root:

```fish
set -a paths etc/init.d/cloudflared
```

On one, in `/`, as root:

```fish
set -a paths etc/sudoers.d/50-gavin etc/NetworkManager/system-connections/wired.nmconnection
set -a paths etc/rebootmgr/rebootmgr.conf etc/transactional-update.conf etc/zypp/repos.d/tailscale-stable.repo
set -a paths etc/systemd/zram-generator.conf etc/systemd/system/cloudflared.service
set -a paths etc/systemd/system/docker.service.d/infra-mounts.conf etc/motd.d/50-infra-updates
```

After completing the list, inspect numeric IDs, modes, ACLs, xattrs and labels
privately. Keep this evidence alongside the archive. The compare step checks
ordinary metadata and content; separately compare ACLs, xattrs and labels.

On the target, in `/`, as root:

```fish
set archive $safe/before.tar
set attrs --numeric-owner --acls --xattrs '--xattrs-include=*' --selinux
test -d "$safe"
and test ! -e $archive
and tar $attrs --no-recursion -cf $archive -- $paths
and chmod 600 $archive
and tar $attrs -df $archive
and sha256sum $archive >$safe/before.sha256
```

On the target, in `/`, as root:

```fish
stat -c '%n %u:%g %a' -- $paths >$safe/stat
and getfacl -p -- $paths >$safe/acl
and getfattr -h -d -m - -- $paths >$safe/xattr
```

If tools or filesystem features differ, require an equivalent tested backup
and comparison on rescue media before proceeding. Protect the checksum
independently. Preserve readable copies of this procedure and the reviewed
[fstab & crypttab recovery tool](../ansible/module_utils/infra_fstab_crypttab.py) there.

### Cutover

Reconfirm the baseline, backups, independent access, agreed downtime and
clean matching controller immediately before the first write. This is the
handoff: stop using legacy automation. From the **first apply** assume partial
changes on failure. Leap only: review exact unmarked fstab adoption, preserved
local lines and complete crypttab on zero/three (one leaves it alone). Check
mappers, escaped dependencies, UUIDs, `noauto` and `nofail` against actual
storage. Stop on conflicts or unexpected additions/removals. Review each
preview before running the next command. Review the fstab & crypttab diff privately
against the native host files; compare unrelated live rows locally because
the diff omits them. Retain the reported backup basename.

On the new controller, in `infra/ansible/`, for the selected Leap host:

```fish
ansible-playbook playbooks/hosts/configure.yml --limit $h --tags fstab_crypttab --check --diff -K
ansible-playbook playbooks/hosts/configure.yml --limit $h --tags fstab_crypttab -K
ansible-playbook playbooks/hosts/configure.yml --limit $h --tags fstab_crypttab --check -K
```

Require a clean second check. No setup, package updates, power operations,
automatic unlock or firewall reload. Check the full configuration again.
Host policy tasks can suppress content diffs even with `--diff`. Before
applying, privately compare each changed destination with the reviewed
source or rendered candidate (including host-specific wired settings).
Use the protected capture procedure above and `cmp -s` on private copies;
inspect discrepancies in a secure local editor, including untracked fixes,
and compare owner, mode, ACLs and labels separately. Stop if any candidate
or difference cannot be accounted for. Never publish these comparisons.

On the new controller, in `infra/ansible/`, for the selected host:

```fish
ansible-playbook playbooks/hosts/configure.yml --limit $h --check -K
ansible-playbook playbooks/hosts/configure.yml --limit $h -K
ansible-playbook playbooks/hosts/configure.yml --limit $h --check -K
```

Repeat baseline checks now. Require fresh SSH and sudo, validated files,
correct labels and no further changes. Files can affect access immediately.
Keep service activation separate: document any pending runtime differences.
Only with agreement, reload reviewed units and restart affected previously
active services one at a time from the console, retesting after each.
Do not restart Docker or cycle networking as part of this procedure.

Use [explicit Vault delivery](service-vault.md#explicit-delivery-contract)
for each applicable payload. Preview existing host JSON and zero's URL if
configured; expect equality. Stop on any content or metadata mismatch. No
rotation during migration. Install missing project credentials before file
planning (neither Syncthing project needs an environment). Repeat the preview
after each apply; require unchanged. Example for one:

On the new controller, in `infra/ansible/`:

```fish
set d calibre-web
set pass ~/.config/infra/vault-password
set item deployments/$d/env.vault
ansible-playbook playbooks/containers/credential.yml --limit $h -K --vault-password-file $pass -e vault_name=$item --check
ansible-playbook playbooks/containers/credential.yml --limit $h -K --vault-password-file $pass -e vault_name=$item
```

Repeat with `set item deployments/$d/tunnel.json.vault` for applicable
connectors. Check root-owned protected parents, public files root:root 0644,
`.env`, host JSON and URL root:root 0600, sidecar JSON 65532:65532 0600
(dev 1001:1001). Check `stat` and `ls -lZ` before and after activation;
confirm actual container access, shared `z` binds and no SELinux denials.
Do not globally relabel or disable enforcement.

Select **one** project by name and verify inventory placement. Deployment
discovery requires localhost; omit `--limit`. Confirm the recap names the
intended host/project. First deliver files alone; changes to binds can still
be visible immediately. Review each preview and the exact command before
running without `--check`. There is no further confirmation. Recheck files.

On the new controller, in `infra/ansible/`:

```fish
ansible-playbook playbooks/containers/deploy.yml -e deployment=$d -e files_only=true --check -K
ansible-playbook playbooks/containers/deploy.yml -e deployment=$d -e files_only=true -K
ansible-playbook playbooks/containers/deploy.yml -e deployment=$d -e files_only=true --check -K
```

For intentionally stopped or mixed projects stop at files only. Keep old
paths for existing containers; mark activation outstanding. Starting those
containers will reuse old binds. Agree a separate transition before any
start. For fully active projects explicitly recreate to switch paths even
if Compose reports no action. Review builds, pulls, health probes and one-shots.
Keep Immich's dump enabled. Stop on unexpected plans. Never use `all` or
`bring-up` during migration.

On the new controller, in `infra/ansible/`, only for an approved active project:

```fish
ansible-playbook playbooks/containers/deploy.yml -e deployment=$d -e recreate=true --check -K
ansible-playbook playbooks/containers/deploy.yml -e deployment=$d -e recreate=true -K
ansible-playbook playbooks/containers/deploy.yml -e deployment=$d --check -K
```

Repeat targeted Docker inspection. Require expected new IDs, working directories
and config files under `/opt/infra/<name>`, unchanged persistent identities,
healthy services, successful fresh one-shots, no new projects, correct stopped
set and host-specific checks above. Recheck storage, timers and both access
routes. Resolve unexpected plans before moving on.

## On interruption or failure

1. Halt rollout, retain independent access and evidence, fence writes and stop
   only affected writers by confirmed ID. Check for in-flight tasks, mixed
   files or containers and pending storage. Do not retry blindly. Keep verified
   hosts in place unless a shared dependency needs coordinated recovery.
   Retain the timer holds. If already released, repeat the pause and drain
   before restoration, preserving the original resume list. Never reload
   against a mixed storage pair. After offline recovery treat lost runtime
   holds as unsafe and inspect actual job activity before proceeding.
2. Restore affected files first. For a pending or completed fstab or crypttab update,
   use [offline inspect then restore](../ansible/README.md#fstab--crypttab)
   against the correct snapshot and matching `/root`, including the saved
   `--backup` for a completed pair. Never clear a marker manually. Restore FAT
   bytes on the verified partition. Restore other files below from the trusted
   archive on the original filesystems, with concurrent edits excluded. Verify
   every member, parents and checksum against the independent copy first.
   If unrelated files changed, stop and agree a narrower recovery. Restore
   user-writable paths only offline with trusted parents and writers excluded.

On the target's retained root console, in `/`, with the original `safe`, `paths`, `archive` and `attrs`:

```fish
sha256sum -c $safe/before.sha256
and tar $attrs --same-permissions -xf $archive
and tar $attrs -df $archive
```

On the target's retained root console, in `/`:

```fish
stat -c '%n %u:%g %a' -- $paths >$safe/stat.after
and getfacl -p -- $paths >$safe/acl.after
and getfattr -h -d -m - -- $paths >$safe/xattr.after
and cmp -s $safe/stat $safe/stat.after
and cmp -s $safe/acl $safe/acl.after
and cmp -s $safe/xattr $safe/xattr.after
and echo verified
```

3. Reconcile any mismatch before service recovery. Check original SELinux
   labels against policy and intentional Docker labels. Reverse only proven
   additions: after confirming no remaining consumers, quarantine new files
   privately with metadata, remove only empty new directories. Never delete
   application trees, volumes or data. Verify syntax, full sudo, mounts,
   accounts, timers and fresh access. Explicitly reload changed unit definitions
   if activated and recover previously active services one at a time. OS
   rollback is secondary, by owner agreement with a verified boot snapshot,
   console and a plan for all independent paths.
4. If original containers remain intact, resume only those previously running
   by ID after checking mounts. If replaced, verify old absolute working
   directory, environment, ordered files, profiles, project label, versions,
   data compatibility and image IDs **before** recreating. Restore displaced
   mutable tags from saved IDs (e.g. `docker image tag infra-recovery/dev:before infra-opencode`
   after checking other consumers). Require every old image reference to
   resolve to the recorded ID. If data migrated, stop for owner-directed
   application restore from the consistent matching backup; reverting images
   alone risks corruption and restoring data can discard newer writes.

Example for a previously active Samba project. Set `old` to its verified
original absolute directory, never a relocated copy. Use the old host CLI
and daemon, clean environment and exact original inputs. For Immich add
`-f compose.override.yaml` after the base file; include original profiles
and env-file options where used. Review the exact service list first.

On three, in the original Samba project directory, as root:

```fish
read -P 'Recorded absolute project directory: ' old
set project samba
set files -f compose.yaml
set services samba
test (pwd -P) = "$old"
and docker compose --project-directory $old -p $project $files config --quiet >/dev/null 2>&1
and echo validated
```

On three, in the original Samba project directory, as root:

```fish
test (pwd -P) = "$old"
and docker compose --project-directory $old -p $project $files up -d --no-build --pull never --force-recreate --no-deps $services >/dev/null 2>&1
and echo recreated
```

For multiple services recover in dependency order, checking health after
each; for Immich use Redis, database, machine learning, server. Respect
one-shot prerequisites. Never use `down -v`, start stopped peers, rebuild
from a newer tree or allow implicit pulls. If recreation cannot safely
reconcile a partial rename, stop for owner review. Repeat baseline and
application checks against **old** paths, labels, images, volumes, states and
credentials. Verify both controller access routes. Resume only by agreement.
Use the same release checks below against restored files and identities.

## Release the pause inside the maintenance window

On success or rollback, restore only recorded active jobs. For one and two
resume agreed local writers after verification and skip the backup commands.
For zero and three keep the pause until both are safe. Before releasing
backup, require both endpoints coherent, no pending transaction, correct
mounted sources, IDs, subvolumes, snapshot trees, free space and labels,
verified account IDs, locked identities, forced commands, sudo policy,
SSH fingerprints and restricted paths. Verify no partial pull, unexpected
cleanup, changed mounts or queued work. Confirm each effective unit matches
the reviewed or restored version. Resume other quiesced writers individually
by recorded state after checking their data and access; verify service health.
Account for any writes since cutover before considering rollback.

Compare `boot`, `held` and `resume` to the independent record. Do not
recompute `resume` from stopped timers. On a partial hold or release, inspect
every unit; reconcile only proven migration files and outstanding starts
individually. Never remove another drop-in. If prerequisites fail, leave
holds in place, report the backup gap and arrange supervised recovery before
leaving the window. For a cancelled early inspection with an originally
locked, inactive receiver, verify it is locked again and `resume` empty;
release its holds without starting anything.

On zero then three, in `/`, as root with the original session variables:

```fish
function release_jobs
    test (cat /proc/sys/kernel/random/boot_id) = "$boot"; or return 1
    test ! -e /root/infra-storage.pending; and test ! -L /root/infra-storage.pending; or return 1
    if test (count $resume) -gt 0
        mountpoint -q $array; or return 1
    end
    for unit in $held
        test (systemctl show -p LoadState --value $unit) = loaded; or return 1
        set file /run/systemd/system/$unit.d/99-infra-migration.conf
        test -f $file; and test ! -L $file; or return 1
        printf '[Unit]\nConditionPathExists=!%s\n' $file | cmp -s - $file; or return 1
        test (systemctl show -p ActiveState --value $unit) = inactive; or return 1
    end
    for unit in $held
        rm -- /run/systemd/system/$unit.d/99-infra-migration.conf; or return 1
    end
    systemctl daemon-reload; or return 1
    systemctl show $held -p Id -p DropInPaths -p LoadState -p ActiveState -p UnitFileState
end
release_jobs
```

Verify original masks, boot policy, inactive state and absence of the
temporary conditions. No `enable`, `unmask` or direct service starts.
Review missed triggers **before** restarting each timer. Three's persistent
pull can immediately rewrite `current/` with `--delete` and trigger snapshot
cleanup; the persistent monthly scrub can also catch up (up to six hours
random delay). Require capacity, monitoring and approval for catch-up first.
Leave originally inactive timers alone, including after a temporary unlock.

On zero then three, in `/`, as root, once for each recorded active timer:

```fish
read -P 'Previously active timer: ' unit
contains -- "$unit" $resume
and contains -- "$unit" $timers
and test ! -e /root/infra-storage.pending
and test ! -L /root/infra-storage.pending
and mountpoint -q $array
and systemctl start $unit
and systemctl is-active $unit
and systemctl show $unit -p SubState -p Result -p NextElapseUSecRealtime -p LastTriggerUSec
```

Check the running set, next triggers, failed units and any catch-up workers
after each start. On failure stop progression, drain work and re-fence before
any rollback. Close the short outage after access, workloads and schedules
are restored and monitoring is assigned. Record scheduled acceptance pending.

## Backup acceptance and retention

**Follow-up outside the outage:** zero snapshots hourly without catch-up.
Three pulls daily at 01:00 UTC plus up to ten minutes random delay
(`Persistent=true`); check the actual next trigger. Observe the next
scheduled cycle with both arrays mounted, allowing for transfer and snapshot
time. A catch-up alone does not prove the next scheduled cycle. If an
endpoint was intentionally inactive, defer acceptance until its separately
approved return to service. Keep recovery material throughout.

After both endpoints migrate, verify restricted keys, fingerprints and mount
conditions. Check zero's hourly timer and a fresh finished snapshot. Verify
three's pull and scrub timers wait on the mounted array. Observe a successful
scheduled pull of that snapshot and subsequent receiver snapshot (a no-op,
partial pull or skipped condition does not count). Check `last-pulled` and
the matching receiver description. No manual pull against unverified data:
the job uses `--delete` and snapshot cleanup.

On zero, in `/`, as root:

```fish
systemctl show snapper-immich.timer snapper-immich.service -p ActiveState -p Result -p LastTriggerUSec
snapper --no-dbus -c immich list
```

On three, in `/`, as root:

```fish
systemctl show backup-pull.timer backup-scrub.timer backup-pull.service backup-snapshot.service -p ActiveState -p Result -p LastTriggerUSec
mountpoint -q /media/backup
and cat /media/backup/immich/last-pulled
and snapper --no-dbus -c received-immich list
```

Test a harmless known regular file from that receiver snapshot into fresh
private scratch on zero. Confirm three's tailnet address and preverified
root known-hosts alias first. Use a simple relative path without traversal
or wildcards. Compare content and numeric metadata against the corresponding
sender snapshot, never restoring over live data.

On zero, in `/`, as root:

```fish
umask 077
set scratch (mktemp -d /root/restore.XXXXXXXX)
read -P 'Sender snapshot number: ' sender
read -P 'Receiver snapshot number: ' receiver
read -P 'Reviewed relative sample path: ' sample
set original /media/immich/.snapshots/$sender/snapshot/$sample
mountpoint -q /media/immich
and test -d "$scratch"
and rsync -aHAX --numeric-ids -e 'ssh -i /root/.ssh/restore -o IdentitiesOnly=yes -o BatchMode=yes -o HostKeyAlias=three -o StrictHostKeyChecking=yes' restore@100.101.45.78::immich/current/.snapshots/$receiver/snapshot/$sample $scratch/sample
and cmp -s $original $scratch/sample
and stat -c '%u:%g %a' $original $scratch/sample
```

Keep private dated evidence per host: approved revisions and dependencies,
backup verification, console readiness, observed differences and decisions,
changed resources and actions, fstab & crypttab update outcome, activation or
deferrals, fresh access, workloads, backup/restore result and recovery status.
Share only sanitised outcomes. Retain old controllers, host trees, recovery
images, offline tools and protected backups until all installations converge,
deferred bindings are retired, independent recovery and healthy backup cycles
are demonstrated and the owner-agreed healthy interval elapses. Require owner
review for cleanup and separate approval for any data deletion. No automatic
expiry. Return for independent review after rollout.
