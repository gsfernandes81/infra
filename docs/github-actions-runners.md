# GitHub Actions runners on `one` and `g14`

Two isolated, repository-scoped GitHub Actions runners can be provisioned with
Ansible: one on `one` (ARM64 openSUSE Leap) and one on the owner's WSL2 laptop `g14`
(x86-64 Arch Linux). GitHub handles dispatch, queuing and results; applications own
all triggers, tools, tests and cache policies. This repo owns only the runner host.

`g14` is the laptop's identity, not a new fleet SSH target. The server play is
limited to `one`; the laptop play runs locally in WSL and reaches no Pi. `zero`,
`three`, Termux, the dev container and the existing SSH/network configuration are
untouched. No application repository is edited or deployed by this work.

## The contract

- **One repository-scoped runner per enabled (repository, machine) pair.** Both
  machines can serve the same repository. The owner's untracked allowlist names
  approved private repositories by numeric id and `owner/name`; absent entries are
  never discovered or enrolled. The runner name is stable:
  `compute-<machine>-<repository-id>` (for example `compute-one-123456789`), so the
  same repository on `g14` and `one` has distinct names.
- **Labels.** GitHub adds the default `self-hosted`, `Linux` and architecture labels
  (`ARM64` on `one`, `X64` on `g14`). The runner adds `compute` and its machine label
  (`one` or `g14`).

  Either idle machine:

  ```yaml
  runs-on: [self-hosted, linux, compute]
  ```

  Manual selection through a repository variable `COMPUTE_RUNNER` (set it to `g14`
  or `one`; unset falls back to the shared label):

  ```yaml
  runs-on: [self-hosted, linux, "${{ vars.COMPUTE_RUNNER || 'compute' }}"]
  ```

  Fish-compatible variable commands:

  ```fish
  gh variable set COMPUTE_RUNNER --body g14      # pin new runs to g14
  gh variable set COMPUTE_RUNNER --body one      # pin new runs to one
  gh variable delete COMPUTE_RUNNER              # shared compute label again
  ```

  Labels are cumulative and GitHub has no preference ordering: a pinned job queues
  while its host is unavailable; it does not fall back to the other host. Changing
  the variable affects new runs only. Cancel an old run and dispatch a new one to
  move it; running jobs are not migrated. Workflows that need a particular
  architecture must select it explicitly (`ARM64` / `X64`); `compute` alone does not
  encode architecture.

- **Supported jobs in v1.** Ordinary Linux shell (`bash`) and JavaScript actions in a
  minimal Debian bookworm userspace (`bash`, coreutils, curl, git, jq, tar, gzip,
  xz, unzip, Python 3, CA certificates). No privileged workflows, Docker actions,
  service containers, nested containers, host engine sockets or host networking.
  `one` is ARM64 and `g14` is X64; architecture-specific binaries must be selected by
  the workflow.
- **Cache.** Every job sees `RUNNER_CACHE_DIR=/runner-cache`, backed on the host by a
  persistent, size-bounded ext4 loop image per repository and machine, outside the
  checkout. It survives checkout cleaning, restarts and runner upgrades. Treat its
  contents as untrusted job data: never shared between repositories and never
  executed by provisioning. There is no implicit GitHub cache upload. Inspect it with
  `actions_runner_action=status`; purge it explicitly with
  `actions_runner_action=purge-cache` (stop the runner first).
- **Bounded resources.** All instances on one machine share
  `actions-runners.slice`. `MemoryMax`, `CPUQuota` and `TasksMax` are aggregate
  across every instance and are applied with `systemctl set-property`; the writable
  `/runner` state, work, logs and cache are each separate `nodev,nosuid` loop images
  whose file sizes are the quotas. Each repository gets 4 GiB cache, 4 GiB work,
  64 MiB state and 128 MiB logs per machine. Existing images are never resized
  automatically. To retain smaller images, supply their original sizes on each
  install/update or self-test (`actions_runner_cache_size_mb` and
  `actions_runner_work_size_mb`, in MiB).
- **Shared RAM budget.** `install` and `update` set `MemoryMax` to the lower of
  `actions_runner_memory_percent` (50% of Linux `MemTotal`) and
  `actions_runner_memory_per_core_mb` (512 MiB per online core), rounded down
  to whole MiB. Linux threads sharing a core count once. WSL uses the RAM and
  topology visible inside its VM. `actions_runner_memory_max` defaults to `auto`;
  a size such as `1G` can lower the result. Check the calculated and recorded
  limits with `status`. Reapply `update` after changing VM resources; offline
  boot uses the last applied limit.
- **Shared CPU budget.** `actions_runner_cpu_percent` defaults to 50% of all
  online logical CPUs, including SMT threads. systemd counts 100% as one CPU,
  so four CPUs give `CPUQuota=200%` and sixteen give `CPUQuota=800%`. Jobs can
  use any CPU within that time budget. `actions_runner_cpu_quota` defaults to
  `auto`; a fixed value such as `150%` can lower the result. Reapply `update`
  after changing the VM's CPU count. Concurrent jobs share the CPU and RAM
  budgets and 256 tasks across all registrations on that machine.

## Safety: only approved private repositories

Only explicitly approved **private repositories with trusted workflow authors and
trusted job inputs** are enrolled. Visibility is verified through the GitHub API
before every operation; public repositories — including this repository — are
refused. Before enrolment, owner review must cover fork and pull-request policy,
workflow permissions, secrets inherited by jobs and any shift in who can approve
workflows. Labels and PR approval alone are not an isolation boundary: **any workflow
in an enrolled repository can target its runners**. If a repository's visibility or
trust changes, stop its runners first (`actions_runner_action=disable`), then
unregister/remove; do not leave a runner listening on a now-public repository.

Persistent runners and persistent caches carry same-repository compromise risk
across jobs. The cache is intentionally per repository and never shared across
repositories; a job in one enrolled repository cannot reach another repository's
state, cache, credentials or container. The trusted workflow in the same repository
is inside the trust boundary.

## Isolation and the remaining trust boundary

Each registration gets:

- a dedicated unprivileged system user (`ghr<repository-id>`) with its own
  subordinate uid/gid ranges;
- one rootless Podman container with a read-only minimal Debian rootfs, no host
  network namespace (rootless `slirp4netns`/`pasta`), no engine socket, no privileged
  mode, and only the registration's own bounded `/runner` state image, bounded
  work/log images, cache, and read-only release binaries bind-mounted explicitly
  (including the nested `/runner/_work`, `/runner/_diag` and `/runner-cache` mounts);
  the official runner config/credentials live in a separate host management directory
  and are copied into the bounded state image before a launch, not into a
  job-writable parent. The launcher grants NET_ADMIN and SETPCAP only long enough
  for the entrypoint to apply nftables and drop the entire bounding set; the
  entrypoint verifies all five capability sets are empty before any runner mode;
- an nftables filter inside the container's own network namespace: outbound is
  allowed to public GitHub/dependencies, while loopback is the container's own,
  inbound is dropped, and RFC1918/private/link-local/CGNAT/multicast ranges are
  dropped except DNS to the rootless resolver. There is no new inbound listener on
  the host;
- `Protect` equivalents from the container boundary: on WSL `/mnt/c`, Windows drives,
  `/home`, the owner's checkout and fleet state are not mounted; on `one`, `/media`,
  deployment volumes and `/run/docker.sock` are not mounted. Agent forwarding and
  fleet credentials are not passed into the container;
- writable `/runner` state, work, logs and cache in separate bounded ext4 loop images,
  never inside the checkout; the host config/credentials directory is separate from
  the job-writable state mount and is not visible on the host filesystem inside the
  container.

**What workflow code can still access:** its own container filesystem, its own
`/runner` configuration — including that registration's `.runner` and
`.credentials` (the same-repository trust boundary: a malicious trusted workflow can
read or corrupt its own runner credential and cache), its own `/runner-cache`,
`/runner/_work` and `/runner/_diag`, and public outbound network. It cannot see the
host filesystem, the owner's home, Windows drives, engine sockets, another
registration's user/state/cache, or private LAN services; the egress filter relies on
the host kernel and rootless user namespaces, so this is container isolation, not a
defence against a kernel escape or against the trusted repository author. The runner
process is deliberately not run as root on the host; its container root maps to the
dedicated unprivileged host user.

If preflight finds no systemd, cgroup v2 delegation/controllers, unprivileged user
namespaces, rootless network helper, loop/mkfs tools or enough storage, or finds the
wrong platform, it refuses before registration. Stop for owner review rather than
weakening isolation on either machine.

## Prerequisites (owner-supplied, before the play)

The plays install the runner release, tracked service files, users, containers and
storage; they intentionally do not install OS packages (especially not on Leap
Immutable). Preflight refuses with the missing tool names if these are absent.

On `one` (ARM64 Leap, over ssh, in a root shell on the box and then reboot):

```fish
ssh -t one
sudo transactional-update pkg install podman slirp4netns shadow-utils e2fsprogs util-linux
sudo systemctl reboot
```

(names are checked with `zypper search`; `slirp4netns` or `pasta` is required for
rootless networking). On `g14` in WSL Arch:

```fish
sudo pacman -S --needed podman slirp4netns shadow util-linux e2fsprogs
```

Verify isolation prerequisites unprivileged (both machines; do not weaken a refusal):

```fish
cat /sys/fs/cgroup/cgroup.controllers            # includes cpu memory pids
cat /proc/sys/kernel/unprivileged_userns_clone   # absent or 1
unshare -Ur true                                 # must succeed
systemctl is-system-running                      # running or degraded, never offline
losetup -f                                       # a free loop device
podman --version                                 # rootless podman present
```

On WSL, systemd must be PID 1 (`/run/systemd/system` exists). Do not assume WSL
stays alive: closing the last WSL session or `wsl --shutdown` stops the service;
the next WSL session starts it only if the supervisor is enabled. `false`/`offline`
from `systemctl is-system-running` on WSL means systemd is not enabled and preflight
refuses.

## Control-node configuration (untracked, outside Git)

One allowlist JSON and one admin token file live on the control node (the phone or
the laptop) in `~/.config/github/`. The token is a fine-grained PAT limited to the
approved private repositories with **Administration: Read and write** (Metadata read
is automatic), or an equivalent narrowly scoped classic token; it is read only from
the file, never from `-e`, argv, logs or a target host. The allowlist names only
repositories the owner approved:

```fish
mkdir -p ~/.config/github; chmod 700 ~/.config/github
umask 077; read -s -P 'Paste fine-grained admin token, then Enter: ' tok; printf '%s\n' $tok > ~/.config/github/actions-runner-admin-token; set -e tok
chmod 600 ~/.config/github/actions-runner-admin-token
```

Create `~/.config/github/actions-runners.json` with your editor (an empty list is a
valid allowlist and enrols nothing):

```json
{"repositories": [
  {"id": 123456789, "full_name": "owner/private-repo-a"},
  {"id": 987654321, "full_name": "owner/private-repo-b"}
]}
```

The play validates schema, uniqueness, GitHub visibility (`private`), exact id match
and absence of unknown/ambiguous remote runner state before any mutation. For any
operation requiring GitHub, it verifies the token and visibility first; token POSTs
for registration/removal happen only when the plan says a runner must be registered
or unregistered, are fetched by `bin/actions-runner-admin` on the control node,
returned as short-lived tokens, and passed to the target on stdin under `no_log` with
diff disabled. They are never argument values, facts caches, Git or persistent
provisioning files. Runner credentials created by the official runner are private to
their registration user (`0600`).

## Operations

Run from `ansible/` on a control node. The server play targets `one` only; the
client play runs locally on `g14`'s WSL. `-K` is needed on the target for root
(user/storage/systemd/containers).

```fish
# server: one
cd ~/infra/ansible; and ansible-playbook playbooks/server-actions-runners.yml --check -K
cd ~/infra/ansible; and ansible-playbook playbooks/server-actions-runners.yml -K
# laptop: g14 (in WSL)
cd ~/infra/ansible; and ansible-playbook playbooks/client-laptop-actions-runner.yml --check -K
cd ~/infra/ansible; and ansible-playbook playbooks/client-laptop-actions-runner.yml -K
```

`--check` runs preflight, reads GitHub state (read-only GETs), runs the local plan and
prints what it would do; it makes no registrations, requests no short-lived token,
writes no state/support files and changes nothing. On the server play the host
checkout is checked read-only on every run and never pulled, including under
`--check`. If `one` is behind, use the [checkout sync play](../ansible/README.md#deploy)
with `--limit one` on the controller. Investigate local edits or divergence first.
Every action uses `-e actions_runner_action=<name>`:

| Action | What it does |
|---|---|
| `self-test` | owner-run before registration: install the verified official release if cold, prepare the users, bounded images and base image for the allowlisted repo(s), mount all backing images, record the instance as unregistered/disabled so the normal `remove`/`purge-cache` lifecycle can clean it up, and run the sandbox entrypoint's `selftest` mode with no token: checks all four mounts are writable inside the sandbox, rootfs is read-only, forbidden host paths are absent and all capabilities are gone. Refuses before any writes while the runner service or a target instance is active. The same no-token self-test runs automatically before every registration in install/update. |
| `install` (default) | preflight; verify release checksum; extract release once; install tracked service files and slice limits; create users, loop images and container base image; reconcile each allowlisted repo (run sandbox self-test, register missing, repair stale/partial local state, refuse remote-only ambiguity); enable and start the supervisor and instances. Plans free-space allocation for only the missing images/release/base images across all targets (not one blanket preflight check), so low space blocks new allocation while `status`/`stop`/`remove`/`purge-cache` remain usable. Persist only confirmed progress: a failed second registration or update is not recorded, and the next run reconciles from the first confirmed step without replacing it. Never replaces a live runner blindly. |
| `update` | update existing instances to the pinned release/base image, restarting only idle instances and confirming each unit becomes active before recording it; refuses while busy; a failed update leaves that instance's version unrecorded so the next run finishes it; no new registration unless repairing stale local state; unchanged run does nothing. |
| `status` | read-only summary: platform, service enabled/active, slice limits, runner versions, local registration, remote online/offline/busy/labels, backing mounts and cache quota, support file drift. |
| `enable` / `start` | enable at boot and/or start now; `start` does not change boot enablement. |
| `disable` / `stop` | graceful: refuse if any runner is busy. When the supervisor is active, `systemctl stop infra-actions-runners.service` owns stopping its child units (its `ExecStop` already stops them and unmounts; collected/absent transient units are verified inactive/absent and not stopped twice); if the supervisor is inactive, the play stops stray child units itself. Refuses teardown before unmounting on any failed or unknown stop state; `disable` also disables boot start. |
| `unregister` | with service stopped: obtain one short-lived removal token per registered repo, remove the remote runner, delete local `.runner`/`.credentials`, keep work/log/cache and service files. |
| `remove` | with service stopped and already unregistered: delete instance directories, loop images and users; remove support files when no instances remain; keep caches until explicit purge. |
| `purge-cache` | stop the runner first; unmount and delete the cache image/mountpoint for all (or `-e actions_runner_repo_id=<id>`) and clear its state record. |

`-e actions_runner_repo_id=<id>` narrows status/unregister/remove/purge-cache and can
restrict an install/update to one desired repo. Filtering never widens what can run:
a filtered install/update still reconciles every other local instance against the
complete allowlist (marking excluded stopped entries disabled, or refusing a running
excluded one) while leaving other approved non-target instances untouched (they keep
their enabled/registered flags and active state). If the supervisor is currently
stopped and starting it would also launch an approved, stopped non-target instance, a
filtered install/update refuses before any mutation with guidance to start the whole
service explicitly first (`action=start` or `enable`) or run the unfiltered operation;
start/enable/supervisor rules above still apply. Extra variables
override limits/sizes/version for that run, e.g.
`-e actions_runner_action=status`, `-e actions_runner_memory_percent=40 -e actions_runner_cpu_percent=50`.

### Allowlist boundary: control-node reconciliation vs offline boot

The allowlist is authoritative when a play runs on the control node. `install`/`update`
reconciles enabled local instances against it and writes excluded instances disabled
(stopping them only when they are already stopped/configured for busy verification;
a running excluded instance must be stopped/disabled while still configured first).
`start`/`enable` re-check the current allowlist and each repository's remote
registration before starting anything, and refuse if an enabled local instance is no
longer approved. **Offline boot (`infra-actions-runners.service` → `system-start`)
does not contact GitHub or read the allowlist**: it starts only local state marked
`enabled` and `registered`. That is why reconciliation must run on the control node
before a reboot or shutdown changes what may run; editing the allowlist alone does
not alter local state until the next `install`/`stop`/`disable` run.

### Update policy

The runner's own auto-update is disabled (`--disableupdate`) and the release is
pinned in `ansible/group_vars/all.yml` by version and per-architecture SHA-256. Every
install/update verifies the official tarball before extraction; a mismatch stops
before touching support files, users or registrations. Moving the pin is a reviewed
commit (version and both hashes), then `actions_runner_action=update` on each machine.
Mandatory or security updates are handled the same way, reviewed and applied
promptly; GitHub may require a minimum runner version and the runner's log will show
that refusal if the pin lags — bump the pin and update. Base image/tool changes
rebuild the sandbox image from the pinned `debian:bookworm-slim@sha256:…` digest.
Updates refuse a busy runner; defer and retry rather than interrupting a job. Plan
downloads for later shipboard work: runner releases, action downloads/dependencies,
base image pulls on rebuild — no local mirror exists.

### Recovery: stale state, lost host, interrupted provisioning

- **Unchanged rerun** is idempotent: no token POST, no registration write, no
  rebuild/restart.
- **Stale local** (valid local config, remote absent) or **partial local** (some
  config files, no complete registration, remote absent) is repaired by install with
  a fresh short-lived registration token: the instance is stopped if active, known
  config files cleaned, then re-registered; caches/work are kept.
- **Remote runner exists with no complete local registration** is refused with an
  explicit message — never replace a live runner blindly. If a host was lost, remove
  the stale runner in that repository's **Settings → Actions → Runners** page (it
  matches `compute-<machine>-<id>`), then rerun on the host.
- **Partial local + remote exists** (interrupted registration with ambiguous remote
  state) is refused; inspect/remove the remote runner in GitHub settings, or clean
  local state explicitly after stopping the service.
- **Interrupted provisioning** never registers twice: rerun install; it resumes from
  the recorded state and refuses ambiguity. A failed token POST or API refusal leaves
  local state untouched and prints GitHub's reason without secrets.
- **Lost host** needs no local files: disable/remove in GitHub settings; when a new
  host is provisioned install will refuse until the old remote name is gone, which is
  intentional.

## Acceptance: what the stub simulation proves, and what needs the owner

`sim/actions-runners/run-sim.sh` (CI: `.github/workflows/actions-runners-sim.yml`)
runs the real plays with fake commands, a mock GitHub API and tiny fake tarballs on
both architectures and two example private repositories. It proves the task/flow,
check-mode and refusal logic, token handling/no_log (`-vv` transcript searched),
labels/unique identities, stale/partial handling, busy refusal, update/checksum
failure, stop/start/enable/disable, unregister/remove/purge separation and that
synthetic secret markers never appear in logs or command lines.

**It is a stub, not proof of the live host.** These remain owner-run host checks:

- [ ] Prerequisites and preflight on real `one` and `g14` (`--check` first); confirm
      `podman`, `slirp4netns`, systemd, cgroup v2 controllers and unprivileged userns
      probes pass unprivileged; confirm the official pinned release checksums match
      the real download; a wrong pin fails before any write.
- [ ] Before first registration, run `-e actions_runner_action=self-test` on the cold
      host (no preinstalled release; no real token; no GitHub registration/token POST)
      and verify it installs the verified release, prints/reports success from the
      sandbox, and can be cleaned up with `remove` then `purge-cache`; check
      `state.img`, `work.img`, `logs.img` and cache image sizes and `status` shows all
      four mounts per instance.
- [ ] Install on `one` then `g14` for the approved private repository fixtures;
      `status` shows two registrations with distinct names/labels and expected
      online state; rerun is a no-op; `git status` contains no private ids/tokens.
- [ ] Copy `docs/examples/actions-runner-smoke.yml` into an approved private
      fixture's `.github/workflows/`; dispatch it. Verify the `pinned` job's two
      clean checkouts run on the same host and the cache marker survives; set/delete
      `COMPUTE_RUNNER` and confirm new runs select the right host; stop one host's
      service and confirm shared-label jobs route to the idle host while a pinned
      job queues (cancel/redispatch to move).
- [ ] Host isolation with disposable fixtures: from a job, `curl` to a private LAN
      address/localhost host service fails, public GitHub succeeds; `/home/gavin`,
      `/mnt/c` (WSL), `/media`, `/run/docker.sock` and another registration's cache
      are absent; `ss -ltn` on the host shows no new inbound listener.
- [ ] Aggregate limits under concurrent jobs from two repos on one machine:
      `systemctl show actions-runners.slice -p MemoryMax,CPUQuota,TasksMax` and
      `cat /sys/fs/cgroup/actions-runners.slice/memory.max` match configured values;
      `systemd-cgtop`/descendants show the cap; work/log/cache `df -h` match sizes.
- [ ] Cache retention across clean checkouts, restart and update; status inspection;
      `purge-cache` removes the image and record; reinstall recreates it empty.
- [ ] Lifecycle/Reboot/WSL: reboot `one`, service returns and runners online
      (per-user runtime dirs recreated); `wsl --shutdown` from Windows, reopen WSL,
      service state is as expected (`systemctl --user` not assumed; system service
      disabled/enabled as set); `disable`/`stop` refuse while busy; a failed stop
      refuses teardown and leaves mounts; `start`/`enable` restore; `unregister`
      refuses while running; `remove` refuses until unregistered; `purge-cache`
      refuses until stopped.
- [ ] Recovery: kill a registration between token and completion, rerun install;
      delete a remote runner and rerun (stale local repair); delete local config and
      confirm remote-only refusal; verify no secret in `journalctl -u infra-actions-runners`
      or play output.

### Rollback and uninstall (fish)

On each machine's play, in this order; stopping, unregistering, deleting data and
purging cache are separate:

```fish
cd ~/infra/ansible; and ansible-playbook playbooks/server-actions-runners.yml -e actions_runner_action=disable -K
cd ~/infra/ansible; and ansible-playbook playbooks/server-actions-runners.yml -e actions_runner_action=unregister -K
cd ~/infra/ansible; and ansible-playbook playbooks/server-actions-runners.yml -e actions_runner_action=remove -K
cd ~/infra/ansible; and ansible-playbook playbooks/server-actions-runners.yml -e actions_runner_action=purge-cache -K
```

Use `client-laptop-actions-runner.yml` for `g14` instead of the server play (run that
in WSL). Then remove the control-node allowlist entries and, if no runners remain,
delete `~/.config/github/actions-runners.json` and
`~/.config/github/actions-runner-admin-token` with `rm`; revoke the fine-grained
token in GitHub if it is no longer needed. To roll back a bad update, revert the pin
in a reviewed commit and run `update` (previous release is re-downloaded and
verified); a failed checksum or refused update leaves the previous version and state
in place. `remove` deletes instance data/services and `purge-cache` deletes cache
images, but they intentionally retain `/var/lib/infra-actions-runners/downloads/`
(verified release tarballs), `/var/lib/infra-actions-runners/install/` (extracted
releases) and `/var/lib/infra-actions-runners/state.json` so later installs/updates
can reuse them and retain the recorded state. If retiring the host entirely, the
owner removes that root by hand after confirming no registrations or caches remain
(`sudo rm -rf /var/lib/infra-actions-runners`), then removes host packages; nothing
deletes those retained paths automatically.
