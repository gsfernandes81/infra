# infra

Container and system config for `zero`, `one`, `two`, `three`. Config only — no source,
no secrets, no data.

## Run a deployment

Every docker deployment is redeployed after a change by one play, run from the control node. It plans, asks
once per deployment, then does it, runs the deployment's own checks, and says what was recreated (`--check` stops at the plan). A first bring-up with a tunnel is `server-bring-up-deployment.yml -e deployment=<name> -K`; a deployment's README says what is particular to it:

```sh
cd ansible && ansible-playbook playbooks/server-deploy-compose.yml -e deployment=immich -K
cd ansible && ansible-playbook playbooks/server-deploy-compose.yml -e deployment=all -K    # each in turn, `one` first
cd ansible && ansible-playbook playbooks/server-deploy-compose.yml -e deployment=garmin-mcp -e recreate=true -K   # with no change
```

Any deployment starts with stock Compose, on its host, from its directory:

```sh
cd ~/infra/deployments/torrents && sudo docker compose up -d
#   one:  torrents | send2ereader | garmin-mcp | calibre-web
#   zero: immich | syncthing | pearl-wallet
```

The repo's own checks:

```sh
bin/check-sources                   # is the deployed sha still the pinned one?
bin/check-system-drift              # do tracked /etc copies still match live?
bin/install-system-file <name>      # install one of them (dry run without --commit)
bin/check-boot-layout               # can /boot be tampered with without a reboot?
sudo bin/check-mount-guards         # can a failed mount still eat the data? (any host)
```

**`two` is the exception.** Its one deployment, `destiny-director`, is **stopped since
2026-10-25, files kept**. It runs on podman, not docker: its images are `linux/arm/v6` and
its `.env` exists only on that box.

It is deployed with plain `podman-compose`, in an unprivileged deploy account's shell:

```sh
ssh claude@ssh-two.gsrpi.uk
cd ~gavin/infra/deployments/destiny-director   # /srv/infra is dead — see hosts/two/setup/README.md
podman-compose pull
podman-compose up -d postgres
podman-compose up -d --no-deps --force-recreate beacon
podman-compose up -d --no-deps --force-recreate anchor
```

`--no-deps` is required — see [`hosts/two/setup/README.md`](hosts/two/setup/README.md),
which is the whole build of that box.

There used to be a restricted SSH forced command here (`dd-ctl`) and a 1800-line
`root-setup.sh`. Both are gone. `dd-ctl` existed to stop a deploy key escaping into
`gavin`, who is in `wheel`; the account that deploys is now an unprivileged user of its
own, so the boundary is uid separation rather than a script that had to be kept correct.

Nothing on `two` starts at boot, by decision: after a power cut it runs nothing until
someone deploys.

## Layout

```
deployments/<name>/    what a deployment is — compose.yaml, .env (ignored), SOURCE
hosts/<host>/          where it runs — symlinks into deployments/, tracked /etc copies
hosts/two/setup/       how `two` was built — one reviewed root script, not on any PATH
hosts/<host>/leap/     the host's move to Leap: its first-boot script, its Leap /etc copies
leap/                  what every Leap host shares: the first-boot steps and the stick builder
bin/                   the scripts above (_infra.py is their shared header parser)
ansible/               the management plane — playbooks, the fleet-inventory generator
dev/                   every dev container on one, one compose project, behind `ssh dev`
clients/emacs/         the editor for the phone and WSL, set up by ansible's client-home-emacs.yml
sim/microos/           CI simulations of the MicroOS move, run on GitHub's runners, never on a host
sim/cloudflare/        a stand-in for Cloudflare's API, so CI can run the tunnel plays with no account
sim/client/            CI for the client ssh play: the blocks it writes, read with `ssh -G`
docs/                  read these
```

## Fleet

| Host | Hardware | Runs | In repo |
|---|---|---|---|
| `one` | Pi 4, 8 GB | torrents, send2ereader (own tunnel and sidecar, cut over 2026-10-25, owner-reported; its README); calibre-web **started 2026-10-25, owner-reported** (own tunnel, sidecar; its README is the setup); garmin-mcp **deployed 2026-10-24** (Garmin Connect MCP for claude.ai: its read tools plus five workout and activity-notes writes; own tunnel, sidecar, deployed by Ansible — its README); ionic-traces **stopped by decision**, and since 2026-10-25 no longer placed under `hosts/one/` — its exited containers and data remain on `one`, its files in `deployments/` | yes, Leap |
| `zero` | Pi 5 | Immich (+ db, ml, redis), Syncthing — **all critical, remote**; pearl-wallet **deployed 2026-10-30, owner-reported** (Pearl's Oyster wallet alone, on the light client, for pool payouts; created by hand, then deployed by Ansible — its README) | yes |
| `three` | Pi 4, 1 GB, Argon EON — off-site, Singapore | the backup: pulls Immich from `zero`'s snapshots over Tailscale as an unprivileged user and snapshots its copy, on an array **LUKS-encrypted and unlocked by hand** each boot; `syncthing-three` for devices in Asia; `samba`, **a trial** SMB share for a Mac on its LAN (its README) | yes, Leap |
| `two` | Pi 1 B+, armv6, ~475 MB | destiny-director (**test** bot + its Postgres) **stopped 2026-10-25, files kept** ([#11](https://github.com/gsfernandes81/infra/issues/11)); lifeboat duties **planned, not built** | stays on Alpine |

`one` and `three` run **openSUSE Leap 16.1 Immutable** (the November 2026 visit); `zero`'s move is phase 12, and `two` stays on Alpine — see [roadmap](docs/roadmap.md).

`two`'s lifeboat jobs — serial console, power-cycle, dead-man's switch, boot-integrity
monitoring — are the [roadmap's §5](docs/roadmap.md#5-two--keep-it-as-the-lifeboat) and
**none of them exist yet**. What actually runs there today is `cloudflared`, `crond`,
`sshd`, and now this deployment. It is also the only host on **rootless podman**; docker
and containerd are removed from it. See [decisions.md](docs/decisions.md).

### Public hostnames

Zero's tunnel serves **four** — `ssh-zero`, `syncthing`, `syncthing-server`, `immich` —
and only one of them was recorded anywhere in this repo before 2026-08-23. It served
eight then; the `ssh-zero-dev-*` rules went with 2i and `torrents.gsrpi.uk` was dropped
at 2g's review step, having never routed anything. Since 2g finished on 2026-08-29 the authoritative record for every
host is `hosts/<host>/system/cloudflared-config.yml` — all four tunnels are
locally-managed, so that tracked file **is** the routing rather than a snapshot of
Cloudflare's. [cloudflare.md](docs/cloudflare.md) keeps per-host hostname tables for
reading at a glance; regenerate either on the host with
`curl -s 127.0.0.1:20241/config`.

Worth knowing without opening either: `ssh-zero.gsrpi.uk` reaches zero's sshd, which is
why restarting that tunnel from a session that arrived through it would strand you. And
zero's ingress **used to carry** a rule for `torrents.gsrpi.uk` that had never served
anything — that hostname's CNAME points at **one**'s tunnel, and always has. 2g's review
step caught it before the cutover; carrying it across would have moved one's torrent UI
onto zero.

### Ports

**These are what the compose files ask for. What is actually listening is
[fleet-inventory.md](docs/fleet-inventory.md), generated from the boxes.** Where the two
disagree, the inventory is right and something is down — that is the whole reason it
exists, and the first run of it found exactly that on `one`.

| Host | |
|---|---|
| `one` | **8080** qBittorrent (via gluetun) · ~~**7777** ionic-traces~~ — **stopped**, see [`decisions.md`](docs/decisions.md) § *From the management plane* · **8384/22000** syncthing · *the dev containers publish nothing — `ssh dev`, or `make shell` on one* · *send2ereader, calibre-web and garmin-mcp publish nothing — each is reached only through its own tunnel's sidecar* |
| `zero` | **2283** Immich · **8384/22000** syncthing · *pearl-wallet publishes nothing; its RPC is on the container's own loopback* |
| `three` | **none published** — `syncthing-three` on host networking (its GUI bound to loopback); **445** `samba`, on host networking, bound to the LAN interfaces and loopback only; the backup pull is a tailnet/ssh + snapper service, not a port. See `deployments/syncthing-three/compose.yaml` and `deployments/samba/smb.conf` |
| `two` | **none published** — the bot's web UI (8080) and break-glass sshd (2222) exist inside the container and are deliberately not mapped. See the commented `ports:` block in `deployments/destiny-director/compose.yaml` |

The Syncthings and `torrent` are on **host or shared networking**, so `docker ps` shows
them publishing nothing. They are still reachable; the inventory's Published column says
which case each is, and its Listening section is the answer that covers all of them.

### Dev containers on `one`

One Compose project, [`dev/compose.yaml`](dev/compose.yaml), live on `one` since
2026-11-20 (on `zero` from 2026-10-27 until then): a hub that `ssh dev` lands on — a menu of every container's sessions — and one container per repo,
**each named for its repo**: `infra` (this one), `or3`, `destiny-director` (+ `dd-postgres`),
`dossier`, `invective`, `nibbles`, `ionic-traces`, `claude-sessions`. Nothing publishes a port; the hub's
tunnel is the way in, and `or3-dev.gsrpi.uk` reaches `or3`'s own sshd for the phone's vessel
tunnel. Each is `restart: no` and holds live sessions; lifecycle is `dev/Makefile`.
[`dev/README.md`](dev/README.md) is the whole of it.

**`infra` is the exception to "dev containers stay in their own repo", and it is not
one.** That rule says a dev container belongs to the repo it develops; this one develops
*this* repo, so `dev/` is exactly where it belongs. The other repos' containers are built
from each repo's own `Dockerfile.dev`; only their service blocks live here.

It also carries `ansible-core` and the collections — but **it is not a control node, by
decision**: no fleet key, no `ssh_config.fleet`, so it has no route to `zero`, `one` or
`two` and cannot run a playbook against any of them. The owner decided on 2026-10-25 that
it stays that way: [`docs/management-plane.md`](docs/management-plane.md) §
*A control node inside the fleet* has the case that was made for it and why it was declined.

A stopped container is the normal resting state, not a fault: nothing starts one but a
person. Their named volumes survive regardless, and those volumes are the thing that
matters — `or3-dev_or3-claude` is 22 MB of login and session history (the volumes keep the
containers' pre-rename names), and a container that moves hosts without its volume arrives
logged out and empty. The inventory lists every volume on both hosts for that reason.

## Secrets

None are in git. `.gitignore` covers `.env`, `*.key`, `qBittorrent.conf`, `*.sql`.

| Secret | Lives in |
|---|---|
| ProtonVPN creds, WireGuard key (unused) | `deployments/torrents/.env` |
| Discord token, MySQL root password | `deployments/ionic-traces/.env` |
| Immich Postgres password | `deployments/immich/.env` |
| qBittorrent `Password_PBKDF2` | `/media/torrents-config/` — data volume, never here |
| Cloudflare tunnel credentials file | `/etc/cloudflared/<host>.json` — 0600 root, all four hosts. ~~`/etc/init.d/cloudflared`, plaintext and world-readable~~: no host has passed `--token` since 2026-08-29, and the disclosed values were voided by deleting their tunnels |
| Discord tokens, Bungie + Sheets keys | the `destiny-director` dev container's env volume on `one` (`dd-env`, at `/home/dev/.env.d/.env`) — app repo, not here |
| **Test** Discord tokens, Postgres password, Bungie keys | `deployments/destiny-director/.env` on `two` |
| `two` deploy key (private half) | wherever you deploy from. It reaches an unprivileged account with a normal shell, so it does **not** belong in the Claude Code cloud environment block, whose values are not masked. Public half in `~claude/.ssh/authorized_keys` on `two`. See [`hosts/two/system/README.md`](hosts/two/system/README.md) |

## Docs

| | |
|---|---|
| [recovery.md](docs/recovery.md) | It broke, or it rebooted. Start here. |
| [fleet-inventory.md](docs/fleet-inventory.md) | What is *actually* running, read off the boxes. Generated — never hand-edited. |
| [management-plane.md](docs/management-plane.md) | How the fleet is managed, and why it is Ansible. |
| [ssh-clients.md](docs/ssh-clients.md) | Reaching the fleet and the dev containers from a laptop or a phone. The generated `~/.ssh/config` blocks point here. |
| [host-setup.md](docs/host-setup.md) | Building one of these boxes from bare Alpine. |
| [port-forwarding.md](docs/port-forwarding.md) | The fragile bit. Read before touching the torrents deployment. |
| [roadmap.md](docs/roadmap.md) | What's next, and the traps waiting in it. |
| [decisions.md](docs/decisions.md) | Why it looks like this. Don't relitigate. |
| [plans/](plans/) | Deferred plans, one per topic. Deleted once executed. |
| `docs/handoff/` | Session handoff notes, `YYYY-MM-DD-<topic>.md`. Deleted once their open items close — **the directory is empty today**, which is the intended resting state, and reappears when a note is written. |
| [dev/README.md](dev/README.md) | The dev containers and their hub — working on this repo, and the others, without paying for it. |
| [ansible/README.md](ansible/README.md) | Running the management plane. |

## Three rules

- **No `..` in a compose file.** Each deployment is reachable via `deployments/` *and*
  `hosts/one/`; a path climbing out resolves differently. Absolute paths outside a
  deployment dir.
- **Every compose file declares `name:`.** Without it Compose invents one from the
  directory — that's what made `torrents` and `ionic-traces` collide as `ionic`.
- **`SRC_ROOT` goes in `.env`, never `$HOME`.** `HOME` is unset or root's under
  cron/init, so `$HOME/src` works by hand and breaks when automated.
