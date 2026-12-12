# The management plane

> The phase table below is the record of what is done and what is next; the open items under it are everything filed without a phase. **Done work is struck through**: a struck row says when, and where its record now lives. Settled reasoning is in [`decisions.md`](decisions.md). The text before the 2026-11-20 tidy is at commit `970cbd2`.

## Phases

Done phases keep their labels and are ordered by date. Future phases are numbered in the order they run.

| # | Phase | Touches | Waits on | State |
|---|---|---|---|---|
| ~~0~~ | ~~Control node on Termux, inventory, `ansible fleet -m ping`~~ | | | done 2026-08-21 → [`ansible/README.md`](../ansible/README.md) |
| ~~1~~ | ~~Read-only fleet inventory, `server-generate-fleet-inventory.yml`~~ | | | done 2026-08-21 → [`fleet-inventory.md`](fleet-inventory.md) |
| ~~1b~~ | ~~Fleet packages standardised, `server-install-packages.yml`~~ | | | done 2026-08-21; the play deleted 2026-12-04 for `leap/packages` → `decisions.md` § *Packages are Leap's only* |
| ~~2~~ | ~~README and `recovery.md` cite the generated inventory~~ | | | done 2026-08-21 → [`history/2026-08-phase-1-2-plan.md`](history/2026-08-phase-1-2-plan.md) |
| ~~2b~~ | ~~`infra-dev` and the Cloudflare edge in front of it~~ | | | done 2026-08-22 → [`dev/README.md`](../dev/README.md) |
| ~~2f~~ | ~~`cloudflared`'s init script logs somewhere~~ | | | done 2026-08-23 → the headers of `hosts/*/system/cloudflared` |
| ~~2c~~ | ~~`one`'s array: both "broken services" were the SP900, pulled~~ | | | done 2026-08-24 → AGENTS.md § *Mount guards*; `decisions.md` § *From the management plane* (`ionic-traces` stays down) |
| ~~2h~~ | ~~`cloudflared` autoupdate staggered: `one` 6 h, `two` 72 h, `zero` 240 h~~ | | | done 2026-08-24 → `hosts/*/system/cloudflared`; `decisions.md` § *One cloudflared build on all three* |
| ~~2d~~ | ~~One base image for the dev containers~~ | | | done 2026-08-29 → [`dev/README.md`](../dev/README.md) § *Four copies of this* |
| ~~2e~~ | ~~The fleet's own tunnel tokens rotated~~ | | | done 2026-08-29 → `decisions.md`; [`recovery.md`](recovery.md) |
| ~~2g~~ | ~~Every tunnel locally managed, its ingress in git~~ | | | done 2026-08-29, dashboard sweep 2026-10-25 → `decisions.md`; [`cloudflare.md`](cloudflare.md) § *Safe to delete* |
| ~~2i~~ | ~~The `ssh-zero-dev-*` rules and `anchor-two` retired~~ | | | done 2026-10-25 → `decisions.md` |
| ~~3~~ | ~~`send2ereader` adopted with its own connector; `bin/compose` deleted~~ | | | done 2026-10-25 → `decisions.md` § *Sidecar, not baked-in*; [its README](../deployments/send2ereader/README.md) |
| ~~6~~ | ~~`destiny-director` off `two`~~ | | | dropped 2026-10-25 → [infra#11](https://github.com/gsfernandes81/infra/issues/11) |
| ~~8~~ | ~~`two` as the scheduled read-only control node~~ | | | dropped 2026-10-25 → `decisions.md` (no control node inside the fleet) |
| ~~5~~ | ~~Dev hub: one compose file, the hub, its sidecar tunnel~~ | | | done 2026-10-27 → `decisions.md` § *Dev containers: one compose file*; what is left is under *Open items: dev* |
| ~~9~~ | ~~The November visit: `one` and `three` on Leap, `zero`'s encrypted disk swap, the daily pull~~ | | | done 2026-11-20 → [`plans/visit-runbook.md`](../plans/visit-runbook.md) § *What the visit did*; the remainder is phase 11 |
| ~~10~~ | ~~The dev hub moves from `zero` to `one`~~ | | | done 2026-11-24 → `decisions.md` § *The dev hub runs on `one`* |
| 11 | **The backup proven.** Slice 4: the whole tree compared through the restore module, Immich's database started from `three`'s copy, `syncthing-three`'s login, a lock and an unlock. Then `zero`'s old `media-immich-data` and `media-immich-db` deleted (measured first), PR #22's change list (in [`plans/three-backup-pull.md`](../plans/three-backup-pull.md)) merged or closed, and a watch on `TIMELINE_LIMIT_HOURLY`: hourly snapshots are kept 24 hours, so a pull from Singapore longer than that meets snapper's cleanup; raise it to 48 if one does | `three`, `zero` | nothing; runs over the tailnet | Open: [`plans/visit-runbook.md`](../plans/visit-runbook.md) § *Slice 4* |
| 12 | **`zero` to Leap 16.1 Immutable**, its own design. Before it: the first boots' lessons ([`leap/README.md`](../leap/README.md) § *What the November visit's first boots taught*), the first-boot script made safe to re-run, `leap/README.md` and `firstboot.sh` no longer overstating the rollback (writes to `/home`, `/usr/local`, `/root` and `/var` survive a failed run), bcache and the LUKS member assembling on Leap, `RequiresMountsFor=` guards for Immich, subvolume ids recorded, the recreate puzzle answered (open items), and maybe Combustion's config on a partition of the card itself. Slice 4 runs again after **Finding, 2026-12-12 (owner's decision of 2026-12-09, `decisions.md` § *SELinux labels live on the files, not in fstab*):** zero's `hosts/zero/leap/fstab.append` still carries `context=` on all four lines, and zero's data has never been labelled (Alpine has no SELinux), so dropping `context=` means a first full labelling of every file before any container starts: containers stopped, mount without `context=`, `semanage fcontext` rules for `/media/immich` and `/media/syncthing` (the `.snapshots` rule is generic), `restorecon -RF`, `restorecon -RnvF` printing nothing, then start. Count the files first and time a small subtree; the downtime is that pass. The owner chose on 2026-12-12: `zero` keeps `context=` for the move and drops it after, so the relabel is its own step on a running Leap `zero` (`decisions.md`, same section); the count and the timing of a small subtree come first. Snapshots taken before it stay unlabelled, so a restore from one needs `restorecon`. Not to relabel: `/var/lib/docker` (container-selinux's own rules and Docker's per-container labels; unverified, test it) and the `/mnt` top-level line (leaving fstab, `infra-mnt-fstab-mounts-to-clear`). Open: whether the rsync daemon behind the backup pull runs confined (`rsync_t`) and can read `container_file_t` once `context=` is gone; the simulation's zero setup is where to prove it. | `zero` | nothing since Leap's Pi 4 proof (`decisions.md`); ordered after 10, and no longer after 11 (the owner, 2026-12-10) | Open: the owner is at the box on the day (2026-11-20). Design approved 2026-11-24 ([`plans/zero-leap.md`](../plans/zero-leap.md)); the repo work is built on the branch `zero-leap` meanwhile. The redesign of how every Leap Pi is set up was approved 2026-11-25 and is built on `zero-leap`, green in the simulation: openSUSE's stock image, a Combustion config that needs no network, one play with the package list (the routine is in [`leap/README.md`](../leap/README.md)). Left for the owner: the setup play on `three`, in `--check` and then for real; `one` has had it (2026-12-10, **(d)**). Done: `zero`'s store subvolume (`var-lib-docker-leap`, id 257, 2026-12-10) and the bench boot (2026-12-12, **(i)**). Left: the day's card flashed and read back on `two`, then the day. Findings, none started: ~~**(a) SELinux labels on staged secrets.**~~ closed 2026-12-10: no compose file declares `secrets:`, every bind of a staged secret carries `z`, which has Docker relabel it, and `one` has run its dev stack that way on Leap since 2026-11-20. ~~**(b) `/mnt` has no `context=` on `one`.**~~ moot under `decisions.md` § *SELinux labels live on the files, not in fstab*: `one`'s `context=` lines go, rather than `/mnt` gaining one. ~~**(c) `zero`'s snapshots run `snapper --no-dbus`**~~ decided 2026-11-30 by the owner, for now, and revisited with the podman move (phase 17; `decisions.md` § *The pull, as built*). **(d) Unverified on a real Leap Pi:** the reach-in through `nc`, the reconnect at the static address and a new Pi's two reboots. The `/etc/zypp/locks` format the plays read was confirmed on `one` on 2026-12-10, where the setup play then ran for real: one reboot, the packages in the booted snapshot, the tunnel and the tailnet proved. ~~**(e) The dev stack's secrets rule covers only what a `.env` names.**~~ closed 2026-12-10: every dev mount takes its path from a `.env` variable, so a directory no `.env` names is mounted by nothing and its group does not matter. **(f) pearl-wallet's `,z` bind suffixes change its compose config hash,** so the next deploy on Alpine `zero` recreates its container; harmless, since Docker ignores `:z` without SELinux. The move waits until the owner is back from Singapore (owner, 2026-11-21). **(g) `zero`'s array mount still carries `context=`, on purpose.** `hosts/zero/leap/fstab.append` labels the array by mount option because `zero`'s way back is its Alpine card, which must find the array with no SELinux label on any file (`sim/microos/host/checks-zero.sh` checks it). `decisions.md` § *SELinux labels live on the files, not in fstab* (2026-12-09) wants labels on the files instead. The owner's choice: `zero` keeps `context=` as a recorded exception until the Alpine card is retired, or is relabelled (a `semanage fcontext` rule and one `restorecon -R`) once it is. ~~**(h) Installing the tracked files would put `three`'s UK profile back.**~~ closed 2026-12-10: the profile and `three`'s static address are gone (`decisions.md` § *`three`'s only tracked wired profile is DHCP*). **(i) The bench boot passed, 2026-12-12** (`plans/zero-leap.md` § *The bench boot*, what it showed): Build 3.49 boots on `zero`'s Pi 5, RP1 Ethernet works in the booted system, the one-card route ran, and the array's modules exist. **Unverified on Leap:** the fan (`cooling_fan` was still deferred at 12.5 s, waiting for RP1's PWM; debugfs not mounted to read the list), and USB and the array, which no bench step touched. **Findings, none started:** `leap/make-stick`'s check of the card's partition count prints sfdisk's count when the kernel's is what failed (`2 partitions, not the image's two`), after a flash the kernel had not re-read; `leap/README.md` § *One card* does not say that Alpine's `two` needs `apk add sfdisk blkid` first; a card reader that shows a 128 GB card as 23 GB makes a 23 GB root, so the day's card is laid out the same unless written through a full-size reader; the bench check block's `modinfo` and `journalctl` need `sudo` and `lsusb` is not on the image (the plan's text is corrected); `two` holds a stale Build 3.16 beside 3.49. **(j) The WD Elements dropped off USB on 2026-12-12, and `bcache0` stayed dead until a reboot.** The owner jostled its cable while plugging in the wide card reader. The disk came back under a new name (`sdc` to `sdd`), bcache stayed bound to the old one (`disable I/O request due to backing device offline`), and every write to `bcache0` failed for about 24 minutes. btrfs carried on with `data-4` and counted 3120 write, 109 read, 59 flush and 11 corruption errors on devid 3. A reboot registered the disk again. The scrub after it (started 19:24, 22 minutes on devid 3) found 17 csum errors on devid 3, corrected all 17, and found none on `data-4`. A dropped bcache backing disk does not recover in place, so nothing on `zero` is plugged in or out while the array is mounted (`plans/zero-leap.md` § *Traps already known*). Open: the counters are not reset yet, and whether the Elements' cable needs securing before the day. **(k) `check-system-drift` on Alpine `zero`, 2026-12-12, run as `gavin`:** `cloudflared-config.yml` differs from the live file in comments only, the tracked wording being the later; `sudoers-backup` reads as missing because `gavin` cannot read `/etc/sudoers.d`, and reads `ok` when the check runs with `sudo` (confirmed the same day), so on `zero` it runs with `sudo`; the tool reporting a directory it cannot read as a missing file is the `[ -d ]` trap in `AGENTS.md` again, not started; `backup-age-check` and `devpool` read as not installed, as their rows say. Everything else read `ok`. |
| 13 | **Rootless podman on `one`**: declared memory limits proven to bind, the dev build key under podman, the dev containers' autostart, the `containers.podman` collection. Was 7 | `one` | 10 settled | Open. Notes below |
| 14 | **Fleet monitoring: a dead man's switch**, designed first. Covers `three`'s daily pull (its alert was deferred here), garmin-mcp's login lapsing, host uptime, "`zero` rebooted while you were away", and with uptime known, the gated `server-update-cloudflared.yml` becomes usable. Candidates: a prebuilt mesh (the owner's direction), the Worker with cron and email (proposed 2026-10-25: `gsrpi.uk` already has Email Routing, and a Worker's `send_email` binding reaches the owner's verified inbox; garmin-mcp's probe runs on `one` inside its own compose project, over the compose network, and posts to the Worker behind a service token; the signal must be a real Garmin call, `tools/call get_full_name`, or a scheduled restart plus `/readyz`), `two`'s lifeboat job ([`roadmap.md`](roadmap.md) §5) | fleet | nothing | Open |
| 15 | **Secrets: deferred, no mechanism chosen.** Ansible Vault, SOPS with age and the rest are all open. Nothing the fleet holds is lost for want of a store: the only secrets that cannot be regenerated are the two LUKS passphrases, both in Proton Pass. What a store would buy is a move that is the same for every stack. Was 4 | fleet | nothing | Deferred 2026-11-25: `decisions.md` § *Secrets wait, with no mechanism chosen* |
| 16 | **`zero`'s encryption protection on**: prove the passphrase on keyslot 1, take `data-4` out of `hosts/zero/system/dmcrypt`, `luksKillSlot <device> 0`; from then on every boot leaves the array closed until the owner opens it over ssh. Any older header backup destroyed and a new one taken | `zero` | phase 12's proof that Immich recovers by itself once a late array mounts (`plans/zero-leap.md` § *A late or missing array*), and 14, so a reboot while away is noticed | Open: `decisions.md` § *`zero`'s encrypted member*; [`roadmap.md`](roadmap.md) §4 |
| 17 | **Podman on `zero`**, once `one` has answered the two questions in *Notes for the phases ahead*. Then revisit `zero`'s snapper over D-Bus with SELinux (`decisions.md` § *The pull, as built*) | `zero` | 12, 13, 14 | Open |

### Open items, no phase

- **A flaky check in `three`'s simulation** (2026-12-10, once): the upload through the restore key failed with rsync exit 1 and no output, so `sim/microos/host/three.sh` could not read "read only" in it. Nothing was accepted, and the same commit passed in its other run. If it recurs, the check needs to say what the connection did.
One line each; each says where its detail is. Struck when closed, deleted at the next tidy.

**`zero`**
- A btrfs scrub of the array ran by hand on 2026-12-12 and was clean (both devices, no errors; every error counter 0). Nothing schedules one: [#25](https://github.com/gsfernandes81/infra/issues/25); `zero` gets `three`'s kind of timer when it moves to Leap, and that closes the issue.
- When the WD Elements (devid 3) is replaced: a new bcache backing device, LUKS2 with Adiantum as `data-luks-3`, a second `dmcrypt` entry, `btrfs replace start -r 3`; then `sda1`, the cache, still holds plaintext from before, so it is detached, `blkdiscard`ed and made again. Waits on its errors, or the array passing about 60 %.
- `hardware.md` regenerated with `bin/hw-inventory` (last 2026-08-21, before the disk swap).
- Subvolume ids recorded by `hw-inventory`, since Leap mounts data by `subvolid=` (before phase 12).
- `cloudflared` still updates itself on Alpine (`zero` 240 h, `two` 72 h), against *Updates are by hand*; each host's init script carries `--no-autoupdate` instead, by the two-phase procedure. `zero`'s ends at phase 12; `two`'s remains.
- Docker's `max-concurrent-downloads`, left at its default when Docker moved off the SD card: a new tracked `hosts/zero/system/daemon.json`, which dockerd reloads on SIGHUP without touching a container.

**Tools and plays**
- The repo's callback prints only a looped debug's label, so `server-install-system-files.yml --check` shows file names, not the diffs or the refusal reasons (`ansible/callback_plugins/infra.py`, `v2_runner_item_on_ok`).
- `server-deploy-compose.yml -e deployment=all` planned to recreate `zero`'s `immich` and `syncthing` though neither had changed (2026-11-18, declined); first look: a `docker compose config` diff against the running containers. Before phase 12.
- `_cf-tunnel.yml`'s reads fail censored on a 403: the zone read still has no `failed_when`.
- `install-system-file` keeps its backups under `$HOME` (`BACKUP_ROOT = Path.home()`), so under sudo they land in `/root/.infra-backups`, unswept. The fix, the owner's call: always `/root/.infra-backups/<host>/<stamp>/`, made with `sudo install -d -m 700` (an unprivileged `mkdir` cannot), the README's restore steps repointed there; first sweep `~gavin/.infra-backups` on every host, so no older backup is forgotten.
- An adversarial review of `argon-fan` (the first-boot script's half is phase 12).

**Leap hosts**
- `three` refused a new ssh for a few seconds while Docker first started at the unlock, twice in simulation (a firewalld reload as Docker registers its zone, likely); a watch.
- `one` keeps the failed first runs' snapshots (#6, perhaps #2 to #4) and a dirty FAT boot partition from pulled power, to clean up.
- firewalld's `public` zone on `one` allows `cockpit`, and `tailscale0` is in no zone: does Cockpit listen, and should the zone drop it?
- ~~`PermitOpen` in every `sshd-infra.conf` names `three` at `192.168.86.103`; `three` is now in Singapore on DHCP, so that mesh route no longer exists. Keep, or drop on the next edit?~~ dropped 2026-11-30: `192.168.86.103` removed from every PermitOpen line (installed on each host next).
- 182 SATA link downshifts on `one`'s MX500 (2026-11-02, the SSD at 98 % life), likeliest from August's bridge stalls behind the SP900; the SSD and its Sabrent stay on `one`, so a count that keeps rising there points at that enclosure. `three` has no Sabrent — its drives hang off the Argon EON's own Daughter board (SATA), so a rising count on *its* drives points at that board. A watch on both. On 2026-12-10 `one`'s count was still 182 (5 UDMA CRC errors, 98 % life), and the same day its Sabrent did not come up after a reboot ([`recovery.md`](recovery.md) § *Why a missing disk does not stop boot*).

**Dev containers** (after phase 10 unless said)
- No file transfer through the hub: scp and sftp go as a stream, `ssh dev ssh <c> 'cat f' > f`.
- The fleet-access plumbing in the base (`dev/ssh_config`, `entrypoint.sh`, `status.sh`, login's step 2) serves a control node the owner declined, and could go.
- Each workspace moves from `/workspace` to `~`, the child repos first (dd's and ds's Dockerfiles `COPY` into `/workspace` and `child-init.sh` installs from it), then the entrypoint's clone and env links, `in-workspace`, trust seeding, `config.fish`, `ANSIBLE_CONFIG`, the claude-sessions agent's workspace and `DEV_ENV_FILES`, with `CLAUDE_CODE_PROJECT_DIR_NAME` set to the old project key, `-workspace`, so memories and transcripts are not orphaned.
- `entrypoint.sh` warns "no id_* keys" for containers meant to have none.
- `login.sh`'s `git ls-remote` check passes without a token; the honest check is `gh api installation/repositories`, as invective's login does.
- The owner's OAuth login in each container's `gh` volume: done in `infra`, the others still to check.
- The deploy probe hook does not read `make verify` (its `pi`, `pi-ext`, `pi-tui` and claude-sessions version lines).
- `dev-smoke` runs Compose v2.38, not the fleet's v5.6.1.
- Each base bump rebuilds all nine images; needs a design decision first.
- A container cannot report which base tag it runs: an `/etc/dev-base-version` next time the base is touched.
- [`plans/dev-pool.md`](../plans/dev-pool.md) step 1 is written for `zero`'s OpenRC, and the hub moved to `one` with no pool: re-scope it as a systemd slice on `one`, or delete it (the owner's call; phase 13's design, since podman on `one` is where a slice would bind). Either way `hosts/zero/system/devpool`, written and never installed, goes with its row and section in `hosts/zero/system/README.md`, and the references in `dev/README.md`, `dev/.env.example`, `dev/compose.yaml`, `dev/status.sh` and `dev-smoke.yml` are repointed at whatever replaces it.

**Cloudflare**
- The `Restricted` and `or3-dev` Access applications, carried from the visit's handoff unexamined.

**Docs**
- ~~README's Fleet table has no row for `three`.~~ added 2026-11-30.
- `hardware.md` for `one` (Alpine-era, under `hosts/one/system/`) and `three` (missing) is generated by `bin/hw-inventory` on each box, never hand-written; `zero`'s is stale after the disk swap (its row above).
- `host-setup.md`'s `zram-init` claim is out of date.
- The status board (below) was last updated 2026-10-25, at `a4364f6`, and uses the labels from before the 2026-11-20 renumbering: rebuild it from the table.

**Housekeeping**
- Renovate: no PR since 2026-10-25; check it still runs: [#26](https://github.com/gsfernandes81/infra/issues/26).
- Delete the branches `send-receive`, `three-array-play`, `ci-speed` and `plan-three-send-receive`, and the eleven session worktrees under `.claude/worktrees/` (nine on branches merged into `main`; `send-receive` and `three-array-play` are not merged, so read them first). Remove each by path; prune only entries under `/workspace` that are gone (AGENTS.md § *Git & workflow*).
- `one`'s dead containerd store: moot now the Alpine card is retired; confirm, then strike.

### Old labels

Labels in commit messages and in `decisions.md` before 2026-11-20 are unchanged, except:

| Old | Now |
|---|---|
| 4 (Vault) | 15 |
| 7 (rootless podman on `one`) | 13 |
| 9's remainder | 11 |

## The status board

<https://claude.ai/code/artifact/0133f388-9fd7-4392-8d2c-0e1b18610784>

The phase table rendered for reading on a phone. **The table is the record and the board is the view**: if they disagree, the board drifted. Update it in place, by passing that URL to the Artifact tool as `url`; publishing without it creates a second board.

## Why Ansible, in brief

There was no single record of what runs where, so every fact about a host's workloads was kept by hand in three to five places and had drifted. Ansible gives placement by playbook, read from the target over ssh, with no control plane, no fleet-wide trust domain and no scheduler that would have to be told never to schedule. Why not Nomad, how secrets are kept, and why there is no identity provider: `decisions.md` § *From the management plane*.

## What is not changing

- **No key on `zero` authorising it to reach `one` or `two`** ([`decisions.md`](decisions.md)).
- **`check-system-drift` and `hw-inventory` still refuse to operate on a host you are not standing on.** Ansible reads the target over ssh, so it is a different mechanism, not an exception to that rule.
- ~~Claude dev containers stay in their own app repos.~~ Every dev container is now in one `dev/compose.yaml` here (`decisions.md` § *Dev containers: one compose file*).
- **`gavin` is not in the `docker` group, and nothing privileged runs from an agent session.** Playbooks are run by a person, from the phone or the laptop, in their own terminal.

### A control node inside the fleet: no

The owner's call, 2026-10-25: `infra` stays a development container with no route to the fleet. The argument, and what would change it, is in `decisions.md` § *From the management plane*. The control nodes are the phone and the laptop (`decisions.md` § *Two control nodes*).

## Placement

| Workload | Host | Mobile? | Pinned by |
|---|---|---|---|
| Immich (+ db, ml, redis) | `zero` | no | the bcache-fronted btrfs array |
| Syncthing | `zero`, and `torrents`' own on `one` | no | the data it syncs |
| `syncthing-three` | `three` | no | the backup array it shares |
| torrents (gluetun + qBittorrent) | `one` | no | `/dev/net/tun`, a shared network namespace |
| send2ereader, calibre-web, garmin-mcp | `one` | yes | habit |
| pearl-wallet | `zero` | yes | habit |
| destiny-director (stopped) | `two` | yes | armv6 images today ([infra#11](https://github.com/gsfernandes81/infra/issues/11)) |
| ionic-traces (stopped) | none | yes | `decisions.md` § *From the management plane* |
| The dev hub and every dev container | `one` (`zero`'s stopped copy goes in phase 10) | yes | habit |

What actually runs where is [`fleet-inventory.md`](fleet-inventory.md), which wins over this table when they disagree.

## Notes for the phases ahead

### What rootless podman costs on OpenRC

| | `docker` group removed | memory limits |
|---|---|---|
| docker, today | no | yes |
| rootless podman on OpenRC | **yes** | **no** |
| rootful podman on OpenRC | no | yes |
| rootless podman on systemd (Leap) | **yes** | **yes** |

On OpenRC you pick one; on systemd you get both, because systemd delegates the cgroups. Rootless with the `cgroupfs` manager is not a supported path for resource limits, upstream says ([podman#8330](https://github.com/containers/podman/issues/8330), [discussion #19158](https://github.com/containers/podman/discussions/19158)). Since `one` and `three` moved to Leap, the OpenRC rows matter only for `two`. Autostart is a small script running `podman start --all` as the user on OpenRC, and a user service on systemd.

### The limit that would go quiet

A compose file's `deploy.resources.limits.memory` is enforced by Docker, and would be silently ignored by rootless podman without delegation: still in the file, still read as protection, enforcing nothing. Any host that converts proves its declared limits bind, or deletes them.

### `oom_score_adj` is a mitigation, not a replacement

It decides who dies once the box is already out of memory; a memory cap makes a runaway fail inside its own cgroup first. `two` uses it for the job it is good at, pinning `cloudflared` to −1000 to keep the way in alive. Moving the dev containers off the box serving Immich (phase 10) removes the constraint without any cgroup configuration.

### What `one` must answer before `zero` is considered

Two questions, answered on the disposable box before phase 17:

- **Can an existing Postgres data directory be adopted, or does it need a dump and restore?** That is the difference between a migration and a maintenance window on `zero`.
- **Does `--userns=keep-id` map correctly onto the `/media` bind mounts, or does ownership on disk have to change?** A change of ownership is a change to the data itself.

A throwaway Immich on `one` answers both and risks nothing.
