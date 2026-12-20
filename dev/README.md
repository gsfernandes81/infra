# Shared OpenCode workspace on `one`

**Pending owner cutover.** The last recorded installation is the Claude Sessions hub.
These instructions describe its replacement. One image runs as `dev` (1001:1001).
A GitHub App sidecar refreshes credentials. Cloudflare is optional. No host ports,
fleet keys, container engine or Docker socket. The Docker CLI is for `compose config`.

## Working in a repo

```fish
ssh dev
cd /workspace/infra
opencode
```

For the local TUI, from the infra checkout on WSL with OpenSSH and OpenCode v2:

```fish
dev/opencode-remote /workspace/infra
```

The helper opens `ssh -N -L 127.0.0.1:14096:127.0.0.1:4096 dev`, obtains the
generated service password over that connection, starts `opencode --server
http://127.0.0.1:14096` and closes its own tunnel on exit. The directory is on
`one`. Both clients use the same service and sessions. For another v2 client,
hold the forward open and use that URL with the service's authentication.
Do not expose the listener on the LAN or put credentials in a URL.

The default is DeepSeek V4 Pro 0813 via OpenRouter. Leave `--auto` off
to keep shell approval prompts. The image supplies `opencode.json`; the `dev-config`,
`dev-share` and `dev-state` volumes retain user settings, logins and sessions.

## First login

Inside `ssh dev`:

```fish
gh api installation/repositories --jq '.repositories[].full_name'
dev-setup
opencode auth login
```

Select OpenRouter. `dev-setup` clones missing repositories and syncs each Python
project into its own `.venv` from `uv.lock`. Run it again after lockfile or image
changes. It never updates an existing branch. A fresh `nibbles` clone gets its
recommended pre-push tests. The phone updates its editable checkout with
`git pull`. Subsequent setup runs leave hook settings alone. Run Ansible checks from `infra/ansible`
so they pick up the current checkout. Run Python tests with the project's
locked pytest, e.g. `uv run pytest`. Keep live bot runs and database-backed
integration tests out of this workspace. There is no local database.

| `/workspace/` checkout | What the image or setup provides |
|---|---|
| `infra` | Ansible and collections, Compose, shell and editor tools |
| `or3` | just, pytest, Playwright and Chromium, `.env`, vessel SSH |
| `destiny-director` | `.env`, database clients, jemalloc |
| `dossier` | driver group, extras, LLVM, clang, Rust and musl targets |
| `nibbles` | lint and mutants groups, `.githooks`, sibling `bewitch` and `zwana-quota` checkouts |
| `ionic-traces` | Python 3.12 alongside the image's 3.13 |
| `claude-sessions` | Rust, rustfmt, clippy, rust-analyzer and cargo-mutants for source work only |

Keep `destiny-director_dd-railway` unmounted for rollback. The old dev
Postgres data is disposable.

**One trust boundary.** Any process as `dev` can read both project environments,
the vessel identity, OpenCode login and a GitHub token writable across all
[nine repos](repos). Git and `gh` read each renewal automatically. Avoid
personal GitHub logins. The App key, or3 deploy key and tunnel credential stay
out of the workspace. `invective` and old Claude/Pi state are left on disk,
unmounted. There is no menu, offloader, agent relay or automatic session resume.

The phone still uses `or3-dev-sh` for its `-R 2236:10.1.0.236:22` tunnel.
That listener accepts no sessions. With the forward up, `ssh or3ecr` from
`dev` checks the key against `or3/dev/known_hosts.extra`.

## Cutover and rollback

Use a separate `ssh one` terminal. Keep the old commit, images, `.env`, keys
and volumes until both SSH routes and a real OpenCode session have passed.
Never use `down -v`, prune volumes or run the two layouts together.

Before cutover, check the existing GitHub App installation includes every
repo in `dev/repos`. Grant Contents, Pull requests and Issues **write**;
Actions, Checks and Commit statuses **read**. The workspace token excludes
Workflows and Administration. Enable branch protection on `destiny-director`
before granting access. Keep independent clones on Termux and Windows current.

1. Before changing the host checkout, finish active sessions, check each repo
   for unpushed work and linked worktrees, and back up the non-disposable volumes and
   any work outside them. Absolute worktree paths under the old `/workspace`
   will need repair after moving. Record `git rev-parse HEAD` and `sudo docker
   compose ps -a` in `~/infra/dev`. Confirm the old compose project is `dev`.
2. After review and merge, from `~/infra/dev` on `one`, use the **old** compose
   file to run `sudo docker compose down` without volume removal. Pull the
   reviewed commit with `git pull --ff-only` and confirm `git rev-parse HEAD`.
   Keep the existing `.env` for rollback. Compare its **names** to `.env.example`.
   Retain `HUB_GITHUB_APP_ID`. `HUB_SECRETS` must contain `authorized_keys`,
   `github-app.pem` and, for the `tunnel` profile,
   `tunnel.json`; `OR3_SECRETS` needs `authorized_keys` and `id_ed25519_or3ecr_m`.
   Use absolute paths and files readable by group 1001 (0640). Check the
   tunnel ID is set. `make check` refuses even stopped old project containers.
3. From the control node's `ansible/`, use `ansible-playbook
   playbooks/server-deploy-compose.yml -e deployment=dev -K`. Review the plan.
   The first build compiles cargo-mutants and downloads Chromium. For direct
   operation on `one`, see `make help` in `dev/`. Use `make shell` if the
   tunnel is down. A cold boot leaves the workspace stopped.
4. During first login, `dev-setup` redirects only `.env` symlinks pointing at
   `/home/dev/.env.d/.env`. The two volumes retain their contents. Verify
   `readlink /workspace/or3/.env` gives `/home/dev/.env.d/or3/.env` and
   `readlink /workspace/destiny-director/.env` gives `/home/dev/.env.d/dd/.env`.
   Once confirmed on `one`, remove the legacy branch in `dev-setup`.
5. Check `make verify`, both original SSH fingerprints, the first-login steps,
   the phone forward, the local client, both `.env` links and git status.
   Retire legacy build caches separately.

After the old project's `down` and the checks above, in the `ssh one` terminal,
check the size and link count. Remove only the old dev database if it shows
zero links. Docker also refuses removal if any container still uses it.

```fish
sudo docker system df -v | awk '$1 == "destiny-director_dd-postgres-data" {print; unused = ($2 == "0")} END {exit !unused}'
and sudo docker volume rm destiny-director_dd-postgres-data
```

For rollback, stop the new project with `sudo docker compose down` from its
directory. Restore the two old `.env` symlinks from backup (the old containers
each used `/home/dev/.env.d/.env`), preserving any
new environment data. If the dev database was removed, the old Compose file
requires `sudo docker volume create destiny-director_dd-postgres-data` before
startup. Postgres will initialise an empty database. Use the saved revision in a separate checkout with the
old `.env` at mode 0600 and `sudo docker compose up -d --no-build` there.
Confirm both original SSH routes. Never reset the host's main branch.

For a **fresh** host only, provision the edge with `server-create-dev-container.yml`
and the phone hostname with `-e container=or3-dev -e via_hub=true`. Supply the
or3 inputs above and create the external `or3-dev_or3-ssh-host` volume
once. On an existing host a missing volume
is a recovery issue. Client aliases and tokens come from `client-home-ssh-config.yml`.
