# Ansible

## RUN THESE FROM A CONTROL NODE: THE PHONE OR THE LAPTOP

**There is no `ansible` on `zero`, `one` or `two`, and there should not be** — they are the boxes being managed. Every command in this file is typed on a control node: Termux on the phone, or WSL on the laptop. `fish: Unknown command: ansible-playbook` on a Pi means you are on the wrong machine, not that something is missing from it. Ansible has no locking, so a play that changes a box runs from one of the two at a time, never both (`../docs/decisions.md` § *Two control nodes*).

**The `client-` plays are the exception, and only because they target the client.** `client-home-ssh-config.yml` writes `~/.ssh/config` on whatever machine runs it and reaches no host at all. `client-home-claude-remote.yml` likewise installs one binary there, and `client-home-emacs.yml` sets up Emacs there. Each is run wherever that client is: the phone, or WSL on the laptop, where one run of the ssh play also configures Windows. See *The laptop is two clients* below. These plays reach no Pi.

The design and the reasoning are in [`../docs/management-plane.md`](../docs/management-plane.md); this file is how to run it.

```sh
# in Termux or WSL
cd ~/infra/ansible
# transport works
ansible fleet -m ping
# what runs where -> docs/fleet-inventory.md
ansible-playbook playbooks/server-generate-fleet-inventory.yml -K
```

## The playbooks, by what you want to do

Two prefixes. **`client-`** runs on the machine you type on and changes only it. **`server-`** changes a Pi, or the Cloudflare edge in front of one, and runs from the control node. A leading **`_`** is a half that one of these imports — not a thing you run.

| I want to… | Run | Needs |
|---|---|---|
| set up this phone or laptop: every ssh alias, every service token (the fleet's `fleet-<client>` too, never expiring), Windows too from WSL, and on the phone `ssh g14`, the tunnel to the laptop's llama-server | `client-home-ssh-config.yml` | the [API token](#the-cloudflare-api-token) on this machine; it mints the service tokens itself |
| put the remote view on this phone or laptop (`claude-remote dev`), or move it to the hub's new claude-sessions after a pin bump | `client-home-claude-remote.yml` | the `dev` block from the play above; reaches github.com only |
| set up Emacs on this phone or WSL: packages, Emacs Solo at the pinned commit in `~/.emacs.d` with [`clients/emacs`](../clients/emacs/README.md)'s layer linked in, its packages, `emacs` as emacsclient in fish, and on Termux the `emacsd` service; removes the retired Neovim play's `~/.config/nvim` link | `client-home-emacs.yml` · `-K` on Arch when a package is missing · `--check` lists what it would install | Termux or Arch; reaches GitHub and the package archives |
| rotate one dev container's service token on this client, or add it once its tunnel exists | `client-home-ssh-config.yml -e container=or3-dev -e replace_token=true` | the same |
| let a new phone or laptop into the dev containers | `server-add-authorized-keys.yml -e client_pubkey_file=~/laptop.pub` | a route to `one` |
| gate one Pi's ssh hostname behind Access, admitting each client's fleet token, proved from here and undone if the proof fails. **One host per run, `one` first, `zero` last** | `server-create-fleet-ssh-access.yml -e host=one` · `-e remove=true` to undo · no `-K` | the API token, and this client set up by the play above |
| create the dev project's tunnel, DNS, Access and host side (the hub, `ssh dev`), or put or3-dev's hostname on that tunnel | `server-create-dev-container.yml` · `-e container=or3-dev -e via_hub=true` | the [API token](#the-cloudflare-api-token) |
| bring the dev containers up, or change them: build, plan, y/N, compare ids, probe | `server-deploy-compose.yml -e deployment=dev -K` | sudo |
| start the dev containers when they are down: `make up` in `dev/` on one, as root, its output printed, with `dev/Makefile`'s own guards and no plan or question; the play form of `ssh -t one 'cd ~/infra/dev && make up'`. `up` only. Refuses a host with no `dev/Makefile` | `server-start-dev-containers.yml -K` · `-e target=<host>` for another · `--check` runs nothing | sudo |
| see what runs where, read-only, into `docs/fleet-inventory.md` — a full run that changed it commits it and asks before pushing | `server-generate-fleet-inventory.yml -K` · `-e push=true` / `push=false` / `commit=false` | sudo, and this checkout exactly at `origin/main` |
| install the tracked `/etc` files, without restarting anything: each host's list comes from `bin/install-system-file --list` on it, so a host whose `hosts/<host>/leap/MOVED` exists gets its `leap/system/` copies | `server-install-system-files.yml -K` · `-l <host>` · `-e only=<file>`, a pattern matched against the whole name, so one file: `-l two -e only=sshd-infra.conf`, `-l three -e only=cloudflared-config.yml` | sudo |
| put an Alpine Pi on the tailnet, or move it to the Tailscale pin in `group_vars/fleet.yml`: Tailscale's static build checked by SHA-256 (the replaced binaries kept as `.previous`), the tracked `tailscaled` service through `bin/install-system-file`, the default runlevel, a start (a restart only when the binary moved or the running daemon is not the pin, never over the tailnet), and the join as `tag:fleet` with `--accept-dns=false` if the box is not on it; then checks the box is on the tailnet, `tailscale status` lists it and `/etc/resolv.conf` is unchanged. Asks for an auth key without echoing it (Enter alone when already joined), which reaches the box only as the root-only `/run/infra-tailscale-key` for the length of `tailscale up`, swept at the start of every run in case a killed run left it. Refuses a host that is not Alpine and one with Alpine's own `tailscale`. Tested in CI against an Alpine container (`sim/alpine/`) | `server-install-tailscale.yml -e target=zero -K` · `--check` reads and reports | sudo, and for a join an auth key from the admin console: `tag:fleet`, not reusable, short expiry |
| make zero's restore key, `/root/.ssh/restore`, only if absent, and print the public key, `tailscale ip -4` and zero's ssh host key, with fingerprints, for three's restore line and pinned host key. Refuses a host off the tailnet or one three does not pull | `server-create-restore-key.yml -e target=zero -K` | sudo; the box on the tailnet |
| store the ntfy URL zero's backup alert posted to (the alert is not used since the pull, 2026-11-19, and waits on a fleet-wide dead man's switch), root 0600, asked for without echoing it, and send one test message if you answer y, printing only its HTTP status | `server-store-backup-ntfy-url.yml -e target=zero -K` · `--check` writes and sends nothing | sudo, the topic's URL |
| create a tunnel for an Alpine Pi (nothing serves through it yet); phase 2g's, so it refuses a host with a `hosts/<host>/leap/MOVED`, as the next two do | `server-create-tunnel.yml -e target=<host> -K` | sudo, the API token |
| create a NEW host's first tunnel, credentials and `ssh-<host>` CNAME (`three`); tested in CI against a stand-in API (`sim/cloudflare/`) | `server-create-host-tunnel.yml -e target=<host> -K` | sudo, the API token |
| put a browser hostname in a host's tracked ingress (`syncthing-three`) behind an Access login, then give it its CNAME to the host's tunnel, in that order so it is never open; refuses a name that is not an http rule there and a `tunnel:` that `ssh-<host>`'s record does not use, proves the redirect to the login from here, and deletes the record if the name answers from behind Access. Tested in CI against a stand-in API (`sim/cloudflare/`) | `server-create-browser-login.yml -e host=three -e subdomain=syncthing-three` · `--check` writes nothing · no `-K` | the API token, and `~/.config/cloudflare/access-emails` |
| give a compose deployment its own tunnel, for a `cloudflared` sidecar — plus an Access login if its `edge.yml` asks | `server-create-deployment-tunnel.yml -e deployment=calibre-web -K` · **never `-l`**: the host comes from the deployment's symlink · pulls the host's checkout to your commit itself | sudo, the API token, and `~/.config/cloudflare/access-emails` for a login |
| redeploy a docker deployment whose compose files or pinned images changed — pulls the host's checkout to the reviewed commit, prints Compose's dry-run plan, asks once per deployment, runs `up` (an image the host lacks is pulled before the plan, since Compose cannot plan past it), compares container ids and waits for health (a one-shot another service `depends_on` completing, as dev's `policy` was until 2026-11-06, is up once it has exited 0, and its re-run on every `up` is not asked about); `deployment=all` goes through every one in turn, `one` and `three` before `zero`, stopping at the first failure. Runs a deployment's own checks from `ansible/deploy-hooks/<name>/`, if it has any (`immich`'s database dump before `up`, `garmin-mcp`'s pause at its Garmin login). `-e recreate=true` puts one deployment through it with nothing changed. Refuses `ionic-traces` (stopped), `two`, and a host whose Compose is older than 5.5.0 (decisions.md says why) | `server-deploy-compose.yml -e deployment=immich -K` · **never `-l`** · `--check` stops at the plan | sudo |
| first bring-up of a deployment with its own tunnel — the tunnel play, then the redeploy play above | `server-bring-up-deployment.yml -e deployment=calibre-web -K` · **never `-l`**, one deployment only | sudo, the API token |
| stop every deployment on a host, one deployment, or some of its services, and start them again — `compose stop`/`start`, never `up`: prints what would stop and what stays running, asks once, then proves each container reached its state **with the same id** (a start also waits for health). Refuses to start a deployment with no containers; that is a redeploy, above. A one-shot is left exited on a start | `server-stop-deployments.yml -e target=one -K` · `-e deployment=torrents` · `-e services=torrent` with a deployment · `-e start=true` to start · **never `-l`** · `--check` stops at the print | sudo |
| remove a host's unused docker images and stale build cache: keeps every image a container uses (stopped ones too), every image a tracked compose file names, and the repositories in `prune_keep_images`; prints the plan with sizes, asks once, removes by name **without `-f`**. Never volumes or containers | `server-prune-images.yml -e target=zero -K` · `--check` for the plan · `-e build_cache_days=0` for all build cache (default keeps the last 7 days) · **never `-l`** | sudo |
| move an Alpine Pi onto a new tunnel — **a deliberate outage** | `server-cutover-tunnel.yml -e target=<host> -K` | sudo, the API token |
| delete an Alpine Pi's old tunnel — **irreversible** | `server-delete-tunnel.yml -e target=<host> -K` | sudo, the API token |
| retire the dev containers' old tunnels (infra-dev, dd-dev, ds-dev whole; or3-dev's tunnel only) — **irreversible**, a plan and y/N first | `server-retire-dev-tunnels.yml` · `--check` stops at the plan | the API token |
| unlock and mount every encrypted volume a host keeps behind a typed passphrase, found on the host itself: crypttab's `noauto` lines with no key file, grouped by the fstab mount ordered after each (`x-systemd.after=systemd-cryptsetup@<name>.service`), so a btrfs RAID is one mount (`three`'s array and `zero`'s): reads each, asks once per locked mount without echoing, naming the mount, the host and its volumes, and **Enter alone leaves that mount locked**; every volume of a mount is opened, then the mount. The passphrase reaches the box on stdin only, where `systemd-cryptsetup@<name>.service` takes it as from the manual unlock, so the README's lock command works after. A wrong passphrase is reported and the play goes on; it ends with one line per host and mount: already open, unlocked and mounted, left locked with no passphrase given, failed and why, nothing to unlock, or unreachable. A missing or wrong sudo password stops a host at its sudo check, before any prompt for it. Run it from a terminal: without one every prompt reads as empty. systemd only so far; tested in CI against a Leap VM, as `three` and as `zero` (`sim/microos/`) | `server-unlock-arrays.yml -K` · `-l <host>` · `-e only=<mount>`, a pattern searched in each mount · `--check` reads and asks nothing | sudo, and each passphrase |
| start Immich's four containers on `zero` after an unlock, in order, each waited for until healthy: `docker start` only, refused while `/media/immich` is not mounted. **Temporary**: deleted with the Podman move, when Quadlets carry the dependencies | `server-start-immich.yml -K` · `--check` reads and starts nothing | sudo |
| set up a Leap Pi after Combustion's offline first boot, or put back what drifted on one: the one package list, `leap/packages`, in one snapshot with Tailscale's repository, the locks and the `/media` mountpoints, built after everything else so that one reboot brings in both, or first, with a reboot of its own, where a package the play uses is missing or a snapshot already waits; a report of packages on no list, never a removal; the `leap/pins` binaries; the checkout; the host's groups and users; the `.env` files and secrets Combustion staged in `/root/carry`, the dev stack's at group 1001; the tracked `/etc` files through `server-install-system-files.yml`; `fstab.append`, the units, firewalld, snapper and the motd; a restart of each running service whose file changed, by `leap_restart_on_change`, never `sshd`, `NetworkManager`, `cloudflared`, `tailscaled` or `docker`; a reboot only if one of those, the profile, crypttab, fstab or a waiting snapshot needs it, asking first; then the ways in the host has, failing on a file `install-system-file` refused. A fresh Pi reboots twice, and is reached over the LAN through another box | `server-setup-leap.yml -e target=<host> -K` · a fresh Pi: `-e ansible_host=<its DHCP address> -e '{"ansible_ssh_common_args": "-o ProxyCommand=\"ssh one nc %h %p\" -o HostKeyAlias=<host>"}'` (`ssh two` for `one`; not `-J`, which `PermitOpen` refuses for a DHCP address, and JSON because `-e key=value` splits at spaces) · `--check` on a host already set up · `-e confirm=yes` answers both questions | sudo; refuses a host outside the `leap` group, one without `hosts/<host>/leap/MOVED`, and one that is not Leap |
| update a Leap host: `transactional-update`, then any package in `leap/packages` it lacks, into the same snapshot, the `cloudflared` and Compose pins from `leap/pins` (keeping the previous), the update recipes for logins, a reboot, then done only once the tunnel serves and the tailnet reaches `tailnet_peer` (`zero`, or `three` from `zero`); asks before the reboot, reports what a lock held back and the Compose openSUSE offers | `server-update-leap.yml -e target=<host> -K` · `--check` reads and changes nothing | sudo; refuses a host that is not Leap |
| update cloudflared on a Pi, deliberately | `server-update-cloudflared.yml -e target=<host> -e version=… -e sha256=… -K` | sudo; refuses while that host autoupdates, which today is all of them |

**Three ways a play picks its host, each on purpose.** A play that changes one host at a time (the tunnel plays, the cloudflared and Leap updates, the Leap setup, and the three setup plays) is aimed with `-e target=<host>`; its `hosts:` is that variable, so leaving it out falls back to `one` (or refuses, for the updates and the setup plays) and can never widen to the whole fleet. A fleet-wide play (system files, the inventory, the unlock) runs on `fleet` and is narrowed with `-l <host>`. A deployment play (`server-create-deployment-tunnel.yml` and the two `server-deploy-` plays) reads its host from the `hosts/<host>/<name>` symlink and takes no `-l` at all, because `-l` would skip the play that finds the host. `server-stop-deployments.yml` is both: `-e target=<host>` for every deployment there, or `-e deployment=<name>` with the host from its symlink, never `-l`.

`--check --diff` first is the habit; it is what caught the `docs` metapackage before it landed on a 1 GB Pi. **The tunnel plays are the exception** — `server-create-tunnel.yml` cannot be rehearsed that way at all, because the API create is skipped in check mode and everything after it dies on undefined; `server-create-dev-container.yml --check` and `server-create-deployment-tunnel.yml --check` do every read for real and skip every write, which proves the token and shows what exists. The deployment tunnel play's `--check` still wants `-K`: the read that decides whether its tunnel already exists is of a file only root can open.

**Only `server-generate-fleet-inventory.yml` is read-only** on the hosts. On the control node it writes the report and commits it. Every other `server-` play changes something: packages, **boot-path `/etc` files**, the cloudflared and Tailscale binaries, the tailnet, zero's backup key and alert URL, tunnels and DNS, which volumes are unlocked, the dev containers, `authorized_keys` on `one`, Access in front of the fleet's ssh hostnames. **The two `server-deploy-` plays are the ones that start a deployment**, Phase 3's "Ansible drives deployments": `garmin-mcp` first, then `send2ereader`. `server-stop-deployments.yml` stops and starts what those plays made, and never creates or recreates a container. `server-create-dev-container.yml` prints a secret that cannot be fetched again. `client-home-ssh-config.yml` writes ssh config and a 0600 service token on the client.

The halves, for reading rather than running:

| | |
|---|---|
| `_client-fleet-ssh.yml` | the fleet's aliases in this client's `~/.ssh/config`, Windows included: `<host>` and `<host>-cf` by the tunnel, `<host>-ts` by the tailnet address in `group_vars/all.yml` |
| `_client-dev-ssh.yml` | one dev container's service token and `~/.ssh/config` block, imported once per door (`dev`, `or3-dev`) |
| `_client-retired-dev-ssh.yml` | the other direction: removes the blocks and token files of `infra-dev`, `dd-dev` and `ds-dev`, whose own doors the cutover retired. Whole runs only |
| `_dev-container-tunnel.yml` | the **edge** side — tunnel, DNS, Access application and policy |
| `_cf-tunnel.yml` | tasks, shared by the two plays that give something its own tunnel: zone and account, the tunnel with its dead-tunnel assert, the CNAME. **No Access** — each caller adds its own or none |
| `_cf-access-app.yml` | tasks: one Access application and its one policy, each read, compared on the fields the file sets and written only when one differs; the application read back after a write, the policies on every run — imported once per application by `server-create-deployment-tunnel.yml` and once by `server-create-browser-login.yml` |
| `_dev-host.yml` | the **host** side of the dev project on one — the hub's and infra-dev's secrets dirs, the hub's authorized_keys, `dev/.env`'s lines |
| `_assert-inventory.yml` | imported above every play that targets `control` or `fleet`, so a run with no inventory fails instead of exiting 0 |
| `files/compose-oneshots.py` | run on the host by the deploy and stop/start plays: prints the container name of every one-shot in a deployment, a service another `depends_on` with `condition: service_completed_successfully` (dev's `policy` was one until 2026-11-06); reads `docker compose config` and prints names only |
| `_cf-api-token.yml` | tasks, imported by every play that talks to Cloudflare: reads the API token file, refuses it on the command line, prints the minting steps when it is missing, verifies it |

**`server-create-dev-container.yml` runs the edge half, then the host half, in one go.** Until 2026-10-04 they were three separately-run plays (the client half is still separate, because it runs on each client), defended on the grounds that each needed a different credential. Neither server half needs sudo, so the only credential the combined play asks for is the API token — from a file now, see below — and the owner wanted one command. It takes two names only, since 2026-10-27: `dev`, the hub, which has the one tunnel and the host half, and `or3-dev` with `via_hub=true`, whose hostname the hub's tunnel serves for the phone's vessel link. Every other dev container is reached through the hub and needs nothing here.

**`client-home-ssh-config.yml` is also the registry** of the two doors a client holds — `dev`, the hub, and `or3-dev` — and of the aliases retired at the cutover, whose blocks a whole run removes. Run it from `main` only after the cutover: before it, those old doors are still the way in. No ports: since 2026-10-04 nothing is published on the host, and break-glass is `ssh -t one 'cd ~/infra/dev && make shell'`.

### One command, for whichever client you are on

**The reasoning behind every alias it writes is [`../docs/ssh-clients.md`](../docs/ssh-clients.md)**, not this file and not the generated blocks. Those blocks keep only what you need with a wedged connection in front of you; the background is in the doc. This section is how to run it.

```sh
cd ~/infra/ansible
ansible-playbook playbooks/client-home-ssh-config.yml --check --diff   # see it first
ansible-playbook playbooks/client-home-ssh-config.yml
```

That is the fleet block, plus a block for every dev container, plus — from WSL — the Windows side of the same laptop. **Nothing is typed.** For every container whose service token this client does not hold, the play mints one — this client's own, named `<alias>-<client>` — over the Cloudflare API, adds it to the container's Access policy and writes it to `~/.config/<alias>/token`. The only thing it needs for that is the [API token](#the-cloudflare-api-token) at `~/.config/cloudflare/api-token` on this machine; if that is missing it prints how to mint one and stops.

**When a container's tunnel does not exist yet** it has no Access application, so its token is skipped with a message and the run carries on; its ssh block is written anyway, and `ssh <alias>` says the token is missing rather than failing obscurely. The ssh blocks and the tokens are separate halves, tagged `ssh` and `access`:

```sh
ansible-playbook playbooks/client-home-ssh-config.yml --tags ssh      # every block; needs no API token
ansible-playbook playbooks/client-home-ssh-config.yml --tags access   # tokens only
```

`-e client=<name>` sets the name this machine's tokens carry; the default is `phone` on Termux and `uname -n` elsewhere. It matters only at minting.

### A new client needs two halves, and only one of them is `client-home-ssh-config.yml`

The ssh block and the service token are things a client *holds*. The key that admits it is a fact about the **door** — the hub's and or3-dev's authorized_keys — and lives on `one`:

```sh
ansible-playbook playbooks/server-add-authorized-keys.yml \
  -e client_pubkey_file=~/laptop.pub
```

A relative path is anchored to the directory you run from, not to `playbooks/` — which is what a bare `lookup('file', …)` would have done, and would have looked for a key in `ansible/playbooks/` that was sitting in `ansible/`. The file is read on the **control node**, never on `zero`.

`Permission denied (publickey)` with a key visible in `ssh -v` means the client half is right and this half has not been run. It appends — the phone's key is untouched — and it refuses a secrets directory that is not there rather than creating one nothing mounts.

**Do not pass the key as `-e client_pubkey=ssh-ed25519 AAAA... you@host`.** Ansible's `k=v` extra-var form splits on whitespace, so that arrives as the single word `ssh-ed25519` — a truncation that still looks like a key. Use the file form above, or JSON: `-e '{"client_pubkey": "ssh-ed25519 AAAA... you@host"}'`.

One container at a time is `-e container=`, which is the rotation path:

```sh
ansible-playbook playbooks/client-home-ssh-config.yml -e container=or3-dev -e replace_token=true
```

`container`, not `alias`: each import inside the play pins its own `alias`, and an `-e alias=` would outrank all four and configure one container four times. The hostname is not passed. A dev container's is `<alias>.<dns_zone>`, and `dns_zone` is in `group_vars/all.yml` so that this play and `server-create-dev-container.yml` cannot disagree about it. Pass `-e hostname=` only for a container that does not follow the standard.

### The laptop is two clients, and one run in WSL configures both

Both halves of `client-home-ssh-config.yml` write `~/.ssh/config` on the machine they run on. On the laptop that is not one machine: Windows' `ssh.exe` and WSL's `ssh` read two different configs, from two different homes, and neither can use the other's.

Windows cannot be an Ansible target without sshd on it. It does not need to be — from WSL, `C:\Users\gavin` is a directory at `/mnt/c/Users/gavin`, so **one run in WSL provisions both sides**:

```sh
# in WSL, in this directory
ansible-playbook playbooks/client-home-ssh-config.yml      # everything, both sides
```

| | WSL writes, for itself | WSL writes, for Windows |
|---|---|---|
| the fleet half | `~/.ssh/config` | `C:\Users\gavin\.ssh\config` |
| the dev half, per container | `~/.ssh/config`, `~/.config/<alias>/token` (0600) | `…\.ssh\config`, `…\.config\<alias>\token`, `…\.ssh\cf-access-<alias>.cmd` |

Three things that are not obvious and have each cost a run:

- **WSL needs its own Linux `cloudflared`.** The laptop's is `cloudflared.exe`, which `command -v cloudflared` will not find and which the POSIX `ProxyCommand` — running under WSL's `/bin/sh` — could not exec anyway. The Windows half uses the Windows binary and is checked separately.
- **Windows has no `sh`**, so its `ProxyCommand` is `cf-access-<alias>.cmd`, generated from `templates/cf-access.cmd.j2`. It does what the `sh -c` does — load the token from a file, exec cloudflared — without the secret ever reaching a command line.
- **Ansible cannot set a mode on `/mnt/c`.** The Windows token is protected by the NTFS ACL `C:\Users\gavin` hands down; the play prints that ACL when it writes the file and deliberately does not assert on it. See `../docs/decisions.md`.

From Termux `/mnt/c` does not exist, the Windows half is skipped, and the block and the wrapper are rendered to `~/ssh-dev-block-windows-<alias>.txt` for reference. **The laptop's token cannot be made from there**: it is minted per client, so run the play in WSL, which writes both of the laptop's sides.

### Run them from this directory, or they do nothing at all

`ansible.cfg` is read from the **cwd** and is the only thing pointing at `./inventory`. Run a play from anywhere else and `hosts: control` matches nothing, so Ansible prints `skipping: no hosts matched`, an empty recap, and **exits 0** — which on a phone screen with `display_ok_hosts = False` looks a great deal like a clean run with nothing to do.

No task inside the play can catch that, because the play is skipped whole. So the client plays import `playbooks/_assert-inventory.yml` above their own play; it matches `localhost` (which Ansible provides even with no inventory) and fails, loudly, naming the working directory as the usual cause.

**None of them starts anything; the deploy play does.** Since 2026-10-27 the dev project is a deployment of `server-deploy-compose.yml` (`deployments/dev` links to `dev/`), so it is brought up and changed the way every deployment is: a preflight that runs `dev/Makefile`'s own guards (the uid guard among them — the play does not copy it, it calls it) and builds every image, then a dry-run plan, a `[y/N]`, `up`, a container-id comparison and a probe. `make up` on one stays as the unguarded break glass, and `server-start-dev-containers.yml` runs it from here:

```sh
ansible-playbook playbooks/server-start-dev-containers.yml -K   # make up on one, as root
ssh -t one 'cd ~/infra/dev && make up'       # or restart, status, verify, logs
```

**The host half of `server-create-dev-container.yml` replaced `dev/seed-secrets.sh`, which is deleted.** Three of that script's five steps were fleet access, which went with the control-node question being deferred; what was left did not justify a bespoke script. That is the third time this repo has traded hand-rolled shell for stock tooling — after `bin/compose` and after a `cf-provision.sh` that lasted twenty minutes.

## The Cloudflare API token

One token per machine that runs playbooks — the phone, WSL, any client — at `~/.config/cloudflare/api-token`, mode 600. Every play that talks to Cloudflare reads it from there: the four `server-` tunnel plays, and `client-home-ssh-config.yml`, which uses it to mint this client's Access service tokens. If the file is missing the play prints the steps below (they live once, in `group_vars/all.yml`) and stops; nothing is ever prompted for, because a prompt is a paste. It is never accepted on the command line (`-e cf_api_token=` is refused), never in this repo gitignored or not (the repo is cloned into `infra-dev`, whose point is having no route out), and never in `$INFRA_SECRETS` (mounted into the container).

**One per machine, not one copied around.** Any token with the six permissions below works, so mint a separate one on each machine, named for it: a lost laptop is then one API token and one set of service tokens to delete, and the phone notices nothing.

**It must be a USER token, from My Profile — not an "Account API Token" from Manage Account.** Every play that reads it proves it first with `GET /user/tokens/verify`, and an account-owned token fails that call outright even when its permissions are right.

### Minting it

In the Cloudflare dashboard, logged in as the account's owner:

1. Click the **profile icon** (top right) → **My Profile** → **API Tokens** in the left menu → **Create Token**.
2. Scroll past the templates to **Custom token** → **Get started**.
3. **Token name**: `infra-ansible-<machine>` (anything; this is how you recognise it later).
4. **Permissions** — one row each, using **Add more** for the extra rows. Each row is three dropdowns, left to right:

   | Scope | Permission group | Level |
   |---|---|---|
   | Account | Cloudflare Tunnel | Edit |
   | Account | Access: Apps and Policies | Edit |
   | Account | Access: Service Tokens | Edit |
   | Zone | Zone | Read |
   | Zone | DNS | Edit |
   | Zone | Transform Rules | Edit |

5. **Account Resources**: Include → **Specific account** → your account.
6. **Zone Resources**: Include → **Specific zone** → `gsrpi.uk`.
7. Leave **Client IP Address Filtering** empty — the phone's address changes. Leave **TTL** unset, or set a long one and expect to re-mint when it lapses.
8. **Continue to summary**, check the six rows read back as above, **Create Token**.
9. **Copy the token now.** Cloudflare shows it once; after this page it cannot be fetched again, only rolled.

Then on the control node, in fish, without the token touching history or a process list:

```fish
mkdir -p ~/.config/cloudflare; chmod 700 ~/.config/cloudflare
umask 077; read -s -P 'Paste the token, then Enter: ' tok; printf '%s\n' $tok > ~/.config/cloudflare/api-token; set -e tok
chmod 600 ~/.config/cloudflare/api-token
```

`read -s` reads without echo and without writing history; `printf` is a fish builtin, so the value never appears in a process list. Then prove it, with a run that only reads:

```sh
cd ~/infra/ansible
ansible-playbook playbooks/server-create-dev-container.yml --check
```

It verifies the token first and names the cause if it fails: *not accepted at all* means the paste is truncated, the token is expired or not yet active, or it is an account token rather than a user one; *cannot read zone gsrpi.uk* means a permission row is missing.

### What the names mean, and why the dashboard and the API disagree

The dashboard's third dropdown says **Edit**; the API, and the per-endpoint "accepted permissions" in Cloudflare's API reference, call the same permission **Write** (`Cloudflare Tunnel Write`, `DNS Write`, `Access: Service Tokens Write`). They are one thing. Checked 2026-10-04 against three sources: the *Create API token* guide (the dashboard path and the three dropdowns), the *API token permissions* reference (the group names, with their Account/Zone scope), and the API reference pages for every endpoint the plays call (`cfd_tunnel`, `teamnet/routes`, `access/service_tokens`, `access/apps` and their `policies`, `zones`, `dns_records`). The union of what those pages list is the first five rows above, and nothing else: the plays never list accounts (the id comes from the zone, or from a tunnel credentials file already on the box), and `/user/tokens/verify` needs no permission. **The sixth, Transform Rules, arrived 2026-10-24** with `server-create-deployment-tunnel.yml`: a deployment whose `edge.yml` names `request_headers` gets one rule in the zone's `http_request_late_transform` phase (`rulesets`; Cloudflare's *Request Header Transform Rules* guide lists Transform Rules : Edit). A token minted before then lacks it — **edit the existing token and add the row**; the play stops with exactly that instruction on a 403.

Which play uses which, so a 403 can be read: `server-create-fleet-ssh-access.yml` needs Zone Read, Access: Apps and Policies and Access: Service Tokens (it only reads the tokens); `client-home-ssh-config.yml` needs Zone Read and both Access rows (it mints service tokens and edits policies); `server-create-dev-container.yml` needs Cloudflare Tunnel, Zone Read, DNS and Access: Apps and Policies, and so does `server-create-deployment-tunnel.yml` (the Access row only for a deployment with a login, plus Transform Rules for one with `request_headers`); `server-create-browser-login.yml` needs Cloudflare Tunnel (it reads the tunnel), Zone Read, DNS and Access: Apps and Policies; `server-create-tunnel.yml` needs Cloudflare Tunnel alone; `server-cutover-tunnel.yml` and `server-delete-tunnel.yml` need Cloudflare Tunnel, Zone Read and DNS. One token carrying all six is the point.

### The Access service tokens are minted, not pasted

Each client mints its own, per container, named `<alias>-<client>`, when `client-home-ssh-config.yml` runs there, and adds it to the container's `non_identity` policy without disturbing the tokens already in it. Nothing is shown. To revoke one client: Zero Trust → Access → Service credentials → Service Tokens → delete `<alias>-<client>` (remove it from the application's policy first if Cloudflare refuses). The shared `<alias>` tokens of the old design stay valid until removed the same way; do that once every client has re-run the play.

### Rotating or revoking it

**My Profile → API Tokens → the token's `⋯` menu → Roll** gives a new secret under the same permissions; **Delete** kills it. Either way nothing already built stops working — tunnels, DNS records, Access applications and service tokens do not authenticate with this token — so the only follow-up is overwriting the file with the new value, by the same three lines as above. A token that was ever on screen in a shared place is one to roll, not to keep.

## Layout

| | |
|---|---|
| `ansible.cfg` | read from the **cwd**, so run from this directory |
| `inventory` | deliberately thin — `~/.ssh/config` owns the transport |
| `group_vars/all.yml` | the fleet inventory's path, `dns_zone` and each box's tailnet address; applies to `localhost` too |
| `group_vars/fleet.yml` | the container CLI, a pointer to `leap/packages`, and the Tailscale pin for Alpine hosts |
| `group_vars/leap.yml` | every Leap Pi's package locks, the units every Leap Pi enables, masks and keeps in rescue mode, and what a change to each tracked file restarts or leaves to the reboot; the packages are `leap/packages` |
| `host_vars/` | four files: what `one`, `three` and `zero` add to a Leap Pi's setup, `zero`'s tailnet peer, and `localhost.yml`'s Termux fixes — see below |
| `playbooks/` | the ones above; `_assert-inventory.yml` is imported, never run |
| `playbooks/client-home-ssh-config.yml` | the dev-container registry lives in its header |
| `templates/` | the report, the two ssh blocks, and the Windows ProxyCommand wrapper |

## `-K`, and why it is not a wart

`gavin` is not in the `docker` group ([`../docs/decisions.md`](../docs/decisions.md): it is root-equivalent) and NOPASSWD sudo is in [`../docs/roadmap.md`](../docs/roadmap.md)'s *Not doing*. So reading the Docker socket costs one sudo password per run. That is the right price for a human-run inventory.

**It is also why nothing schedules this playbook.** A scheduled read-only run from `two` (once Phase 8, dropped 2026-10-25) would need passwordless sudo on `zero` and `one`, which this repo refuses. The likely answer is the shape `bin/hw-inventory` already uses — each host writes its own report locally, and Ansible fetches it unprivileged — but that is not built, and pretending otherwise now would only find it later.

## ansible-core, plus three named collections

This fleet installs **`ansible-core`**, not the `ansible` metapackage — the metapackage bundles about a hundred collections for AWS, Azure and VMware in order to talk to three Raspberry Pis. The collections it actually needs are named in [`requirements.yml`](requirements.yml) and installed deliberately:

```sh
ansible-galaxy collection install -r requirements.yml
```

**Check `ansible.builtin` first, then add a collection on purpose.** Two runs were lost to reaching for things that were not there:

- `stdout_callback = yaml` lives in `community.general`, and core's `result_format = yaml` does the same job — so that one was a core setting all along.
- `ansible.builtin.apk` **does not exist and never did**; apk has always been `community.general.apk`. The Alpine package play, since deleted, failed at its first task.

**The cost argument that shaped this was wrong, and correcting it changed a decision.** The apk task was first rewritten by hand rather than adding a collection, on the belief that collections were expensive over the phone's metered radio. Measured from Galaxy's API on 2026-08-21: `ansible.posix` 0.16 MiB, `community.general` 2.70 MiB, `community.docker` 0.57 MiB. The ~50 MiB figure was the metapackage, not any one collection. The hand-rolled version was then also inconsistent with dropping `bin/compose` for being repo-specific knowledge, so it went.

`containers.podman` is 7.93 MiB and is **deferred** until phase 13 (rootless podman on `one`) needs it — see `requirements.yml`. Adding a collection is still a decision with a number attached, and the number belongs in `docs/data-ledger.md` in the or3 repo; it is just a smaller number than this file used to claim.

## Where "prefer the standard tool" loses — the inventory's `docker inspect`

`playbooks/server-generate-fleet-inventory.yml` reads containers with a hand-rolled `docker inspect --format`, not `community.docker.docker_container_info`, and that is deliberate rather than left over. It is the first case where the rule recorded in `docs/management-plane.md` does not win, so the reason is here rather than assumed.

**Checked 2026-08-21, after two wrong guesses.** `docker_container_info` talks to the Docker API through the Python Docker SDK on the *target*. The SDK is absent on `zero` and `one`; Alpine does package it, as **`py3-docker-py`** (an earlier probe of mine looked for `py3-docker`, found nothing, and nearly concluded it was unavailable). So adopting it is possible — it costs `py3-docker-py` plus `py3-requests`, `py3-urllib3`, `py3-websocket-client` and `py3-packaging` on two hosts.

Two things make the hand-roll the better answer here anyway:

- **The narrow format string is a safety property, not a style.** `docs/fleet-inventory.md` is committed to git. The format string extracts eight named fields, so `Config.Env` — which holds a live Discord token and a MySQL root password on the bot containers — is never in the data at all. `docker_container_info` returns the entire inspect dict, Env included, and one careless `to_nice_json` in the template would put those in git history. The module makes a leak possible that the current shape makes impossible. **Naming a seventh field is not the same act as widening**, and the one that was added — `.HostConfig.NetworkMode` — is what stopped the report being wrong: without it a host-networked or namespace-sharing container has no port mappings, so both Syncthings and `torrent` rendered a bare `—` under Published, which reads as "publishes nothing" and is false for all three. The bar is that a field is named, chosen, and known not to carry a secret; it is not that the list never grows. The eighth, `.Id`, is gathered and never rendered — it exists only so the template can turn NetworkMode's `container:<hex>` back into a name, because an id changes on every recreate and this file is committed.
- **The cost lands on the critical box.** Five Python packages on `zero` to replace four lines of shell that work is not what "more to type" meant.

`community.docker` still earns its place: **`docker_compose_v2` needs no SDK** — it invokes the Compose CLI plugin directly, requiring only Docker CLI with compose ≥ 2.18.0 — which is what made retiring `bin/compose` at Phase 3 cheap. Worth knowing that it parses CLI output rather than using an API, and upstream says a new Compose plugin release can break it; that is a reason to keep `recovery.md`'s bring-back commands as plain `docker compose`, which this repo was going to do anyway.

## The two things in here that are easy to break

**The `{% raw %}` guard in `server-generate-fleet-inventory.yml`.** Docker's `--format` is Go template syntax and uses the same `{{ }}` delimiters as Jinja. Without the guard, Ansible tries to resolve `.Name` as an Ansible variable and the task dies before Docker ever sees the string.

**`UNREADABLE` is not `None`.** A failed read and an empty result look identical, and collapsing them is the wrong-reason pass this repo keeps designing against. The template distinguishes them deliberately; every task carries `failed_when: false` so one unreachable host does not abort the run, which means the *report* is the only thing that can tell you a read failed. Do not simplify those branches away.

`check_mode: false` on the command tasks is the same idea from the other side: under `--check`, `command` and `shell` are skipped by default, so a `--check` run would gather nothing and print a clean report. A read is safe in check mode by definition.

## What is in `host_vars/`, and what is deliberately not

It holds four files. `localhost.yml` carries the two Ansible defaults that are wrong on Termux (`~` is not `$HOME` there, and there is no `/usr/bin/python3`). `one.yml`, `three.yml` and `zero.yml` carry what `server-setup-leap.yml` sets up there and on no other Leap Pi: `one`'s and `zero`'s static addresses, `one`'s `devstack` group, `three`'s and `zero`'s backup users, their units and their Syncthing ports in firewalld. `zero.yml` also names `three` as the tailnet peer the update play pings, since every other host pings `zero`. The encrypted volumes `server-unlock-arrays.yml` unlocks are not listed here: the play finds them in each host's crypttab and fstab. The package list is one list, `leap/packages`.

**The reason it was described as empty is still true and is the useful part:** per-host values are for when one deployment needs different ones on different hosts, and **no deployment in this repo runs on two hosts.** Syncthing looks like it does and does not: `zero`'s syncs the general share, `one`'s distributes completed torrents from inside the torrents deployment. Two jobs, two definitions.

Packages are not here: every Leap host carries `leap/packages`, and `two`, which stays Alpine and must never get docker back, is built by `hosts/two/setup/README.md`. Unexplained divergence between the hosts is the bug.

## Not audited

`two` is in `[fleet]` but not `[containerized]`: its one deployment is leaving, its podman is rootless under a different account, and reaching that account is work that buys nothing for a box that is about to run no containers. It still reports OS facts.
