# Fleet operations

Run `ansible-playbook` from `infra/ansible/` on the phone (Termux) or laptop
(WSL). This loads [the configuration](ansible.cfg), [inventory](inventory)
and roles. The development container cannot reach the fleet.

**Choosing a target:** `--limit` narrows a fleet play. `-e target=one`
means one host only on plays that accept `target`. `-e deployment=torrents`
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
ansible-playbook playbooks/server-unlock-arrays.yml --limit zero -K
ansible-playbook playbooks/server-start-immich.yml -K
```

| Play | Scope and consent |
| --- | --- |
| [Unlock arrays](playbooks/server-unlock-arrays.yml) | **All fleet hosts** unless limited. `--limit three` selects the backup host. Add `-e 'only=^/media/backup$'` to match just that mount (regular expression). A passphrase authorises unlocking; Enter skips it. Already open volumes can be mounted without a prompt. Check the summary for skipped, failed or unreachable hosts. |
| [Start Immich](playbooks/server-start-immich.yml) | Fixed to zero. Starts immediately. If a container is missing, investigate why before considering a deploy. |

Add `--check` to either play to read current state without unlocking or
starting. A preview of unlock leaves the array locked, so a subsequent
start preview will still refuse it.

## Start, stop or deploy?

| Intent | Play | What a real run does |
| --- | --- | --- |
| Resume existing containers | [Start](playbooks/server-start-deployments.yml) | Shows the selection and asks once. Preserves container IDs. Missing containers need investigation. |
| Pause a deployment for maintenance | [Stop](playbooks/server-stop-deployments.yml) | Shows what will stop and what stays running. Asks once. Leaves containers and volumes in place. |
| Apply a reviewed Compose edit or image pin, or create missing containers | [Deploy](playbooks/server-deploy-compose.yml) | Plans Compose `up`. Can pull, build, start, create or recreate containers. Asks for each changed deployment. A stopped service may start. |
| Provision a deployment with its own Cloudflare tunnel for the first time | [Bring up](playbooks/server-bring-up-deployment.yml) | Runs tunnel provisioning **before** the deploy prompt. Can change DNS, Access, credentials and host `.env` even if you decline the deploy. |

Use `-e deployment=<name>` for one deployment. Its [placement](host_vars/)
selects the host. **Omit `--limit`**: these plays discover targets on localhost.
A limit that excludes localhost can skip the whole operation with a successful
exit. An empty recap does not verify anything.

On the phone or laptop, in `infra/ansible/`, choose **one** preview:

```fish
ansible-playbook playbooks/server-start-deployments.yml -e deployment=torrents --check -K
ansible-playbook playbooks/server-stop-deployments.yml -e deployment=torrents -e services=torrent --check -K
ansible-playbook playbooks/server-deploy-compose.yml -e deployment=immich --check -K
ansible-playbook playbooks/server-bring-up-deployment.yml -e deployment=calibre-web --check -K
```

Read the selection and plan. To proceed, repeat that command without `--check`.
`-K` asks for the sudo password. It grants privilege for reads as well as
writes; it isn't a confirmation prompt.

### Start and stop

- For one deployment, optionally add `-e services=a,b` using Compose service
  names. Check them in the deployment's `compose.yaml`. Start Immich as a unit.
- **All deployments on one host:** replace `-e deployment=…` with `-e target=one`.
  This can interrupt the dev workspace. Check for active sessions first.
- Neither play syncs Git. Both use the existing host checkout. Start verifies
  required mounts for Immich, Syncthing, Samba and torrents, and skips completed
  one-shots. A failure may leave part of the selection changed; preview again
  to inspect it.
- `-e assume_yes=true` bypasses confirmation. Omit it for interactive use.

### Deploy

Commit, review and push the intended changes to `main` first. To change a
pinned image, update its reference in Git. Deploy doesn't select a newer pin.

1. `--check` verifies the existing checkout at the reviewed commit without
   fetching. If behind, [sync](playbooks/server-sync-checkout.yml) just that
   host and repeat the preview. If dirty or diverged, investigate first.
2. A real run can fast-forward Git, prepare missing prerequisites and pull
   images **before** you answer. Declining leaves those changes in place.
   Missing images can make the preview incomplete.
3. On approval the play runs preparation, Compose `up`, health checks and
   any deployment probe. A failure stops later deployments. It does not
   roll back earlier changes. Inspect the failed step before retrying.

On the phone or laptop, in `infra/ansible/`, if zero is behind:

```fish
ansible-playbook playbooks/server-sync-checkout.yml --limit zero
ansible-playbook playbooks/server-deploy-compose.yml -e deployment=immich --check -K
```

**Immich:** unlock and start the existing database first. After approval,
the [preparation hook](deploy-hooks/immich/prepare.yml) saves a database dump
outside the array in `/var/backups/immich` and keeps three. An upgrade may
migrate the database. `-e immich_dump=false` bypasses the dump; reserve it
for recovery with a verified backup and matching server version.

**Wider scope and overrides:** `-e deployment=all` visits eligible deployments
on one, three and zero in that order, asking separately. For one deployment
only, `-e recreate=true` forces recreation even without a change, and
`-e assume_yes=true` bypasses approval. Deploy has no service selector.

## Other playbooks

Use the linked filename after `ansible-playbook`, including `playbooks/`.
Start with `--check` and the selectors shown. Unless a prompt is described,
assume a real run can write immediately. A preview can still require credentials,
read APIs and fail on missing prerequisites. Keep credentials out of extra
variables, logs and shared transcripts.

### Fleet and operating system

| Play | Selection and effects |
| --- | --- |
| [Sync checkout](playbooks/server-sync-checkout.yml) | `--limit one` or **the whole fleet** if omitted. Fast-forwards clean `main` to the controller's commit. `--check` only verifies. |
| [Generate inventory](playbooks/server-generate-fleet-inventory.yml) | `-K`. Reads the fleet and writes a local report. A full run commits changes and asks before pushing. `-e commit=false` writes only. A limited or incomplete run can overwrite the local report with a partial one. |
| [Install system files](playbooks/server-install-system-files.yml) | `--limit three -K` or **the whole fleet** if unlimited. Narrow with `-e only=cloudflared` (full filename regex). Preview with `--check --diff`. Syncs before file preflight; installs after all selected hosts pass. Leaves restarts to you when run alone. |
| [Set up Leap](playbooks/server-setup-leap.yml) | `-e target=one -K`. Provisioning: packages, checkout, system files and services. May reboot; changes can precede the reboot prompt. Preview assumes an already configured host. |
| [Update Leap](playbooks/server-update-leap.yml) | `-e target=one -K`. Asks before updating packages and pinned tools and rebooting. Expect downtime and interrupted sessions. |
| [Prune Docker images](playbooks/server-prune-images.yml) | `-e target=one -K`. Asks before deleting unused images and stale build cache. Leaves containers and volumes. `build_cache_days` defaults to 7; zero prunes all build cache. |

Before maintenance that can affect SSH, tunnels or boot, verify an independent
way in and a recovery procedure. For plays taking a literal host name, use the
specified selector alone; don't combine it with a host pattern or `--limit`.

### Access, provisioning and backup

Cloudflare plays use the controller's private token file. Review
[the account and file settings](group_vars/all.yml) before first use.
An interrupted run can leave real API resources behind. Inspect them and the
local credential files before retrying.

| Play | Selection and effects |
| --- | --- |
| [Create host tunnel](playbooks/server-create-host-tunnel.yml) | `-e target=<new-host> -K`. Creates tunnel credentials and DNS for a new host. Follow the printed setup steps. |
| [Create deployment tunnel](playbooks/server-create-deployment-tunnel.yml) | `-e deployment=calibre-web -K`. Syncs the checkout, provisions the tunnel, DNS and any requested Access rules, and writes host credentials and `.env`. Does not run Compose. |
| [Create browser login](playbooks/server-create-browser-login.yml) | `-e host=three -e subdomain=syncthing-three`. Configures Access and DNS for a hostname on an existing host tunnel. |
| [Create fleet SSH access](playbooks/server-create-fleet-ssh-access.yml) | `-e host=one`. Manages Cloudflare Access for that host. `-e remove=true` removes access; review the play first. |
| [Create restore key](playbooks/server-create-restore-key.yml) | `-e target=zero -K`. Requires the tailnet. Creates a missing restore key and reports public details for three. |
| [Store backup notification URL](playbooks/server-store-backup-ntfy-url.yml) | `-e target=zero -K`. Prompts privately, writes a root-only URL and optionally posts a test message. No current backup-age check consumes it. |

### Development and clients

| Play | Selection and effects |
| --- | --- |
| [Provision dev container](playbooks/server-create-dev-container.yml) | Defaults to `dev`. Configures the edge and host files. Deploy `dev` separately. |
| [Start dev workspace](playbooks/server-start-dev-containers.yml) | `-K`, defaults to `one`. Runs `make up` from the host checkout. For existing containers only, use general start; for reviewed changes, deploy. |
| [Add authorised keys](playbooks/server-add-authorized-keys.yml) | `-e client_pubkey_file=~/laptop.pub`. Appends a public key to selected dev listeners on one. |
| [Configure client SSH](playbooks/client-home-ssh-config.yml) | Run on each client. `--tags ssh` selects configuration, `--tags access` selects tokens. The full play can change local files and Cloudflare. |
| [Set up Emacs](playbooks/client-home-emacs.yml) | Run locally on Termux or Arch (`-K` on Arch). Installs packages and configures the client. |
| [Server runners](playbooks/server-actions-runners.yml) | Fixed to one. `-e actions_runner_action=status -K` inspects. Default **install** applies to the allowlist. Requires a verified checkout. |
| [Laptop runners](playbooks/client-laptop-actions-runner.yml) | Run locally on g14 under WSL. Same selectors and install default. See [runner operations](../docs/github-actions-runners.md) for prerequisites, filters and removal. |

## Assigning a deployment

Each Docker host has a `compose_deployments` list at the end of its
[host_vars file](host_vars/). Use one plain name per line. The Leap stick builder
reads this block to carry deployment `.env` files from the old system. Keep it
last and use the same format. Each name must have a `deployments/<name>/compose.yaml`
and exactly one owner. Unassigned directories are inactive.

Changing ownership here does not migrate data, secrets, volumes or containers.
Plan the transfer and shutdown on the old host before starting the new copy.

## Maintaining the plays

Files beginning with `_` are internal. Public plays select targets and order
operations. [Roles](roles/) share checkout checks, Compose discovery and
lifecycle tasks, runner management and Cloudflare API operations. Their
`meta/argument_specs.yml` files describe the inputs to parameterised entry points.

[Deployment hooks](deploy-hooks/) run once per deployment on the controller
with `dep.host`, `dep.name` and `dep_dir`. Delegate host work explicitly.
`preflight.yml` runs before the plan and may create missing prerequisites on
real runs only. The Samba storage check also runs before a general start.
`prepare.yml` runs after approval, before `up`. `probe.yml`
checks the running deployment after health checks. Keep hooks specific to the
deployment and avoid logging interpolated Compose configuration.
