# Shared OpenCode workspace on `one`

One image runs as `dev` (1001:1001). A GitHub App sidecar refreshes credentials.
Cloudflare is optional. No host ports, fleet keys, container engine or Docker socket.
The Docker CLI is for `compose config`.

## Working in a repo

```fish
ssh dev
cd ~/src/infra
opencode
```

For the local TUI, from the infra checkout on WSL with OpenSSH and OpenCode v2:

```fish
dev/opencode-remote /home/dev/src/infra
```

The helper opens `ssh -N -L 127.0.0.1:14096:127.0.0.1:4096 dev`, obtains the
generated service password over that connection, starts `opencode --server
http://127.0.0.1:14096` and closes its own tunnel on exit. The directory is on
`one`. Both clients use the same service and sessions. For another v2 client,
hold the forward open and use that URL with the service's authentication.
Do not expose the listener on the LAN or put credentials in a URL.

Choose models with `/models`. OpenCode uses its own
permission, update and language-server defaults. The `dev-config`,
`dev-share` and `dev-state` volumes retain user settings, logins and sessions.
Zed connects over the existing `dev` SSH alias; its remote server binary is
cached under `~/.zed_server` on the `zed-binary-download` volume so a container
recreate does not re-download it.

Claude Code is installed too, in `/opt/npm-global` owned by `dev`. `claude
update` and its background updater replace it in place without root or a
container recreate, over ssh as well as in the workspace shell; its settings
and login live under `~/.config/claude` on the `dev-config` volume.

## First login

Inside `ssh dev`:

```fish
gh api installation/repositories --jq '.repositories[].full_name'
dev-setup
opencode
```

Use `/connect` to add provider keys and logins: OpenRouter, **OpenCode** for Go
and **OpenAI → Sign in with ChatGPT** for Pro. Use `/models` to switch providers.

`~/src` is one Docker volume for all checkouts. Clone into it with `gh`, e.g.
`cd ~/src && gh repo clone gsfernandes81/infra`; `gh` and `git` both use the
rotating App token. `dev-setup` clones every repository returned by
`gh repo list gsfernandes81` and syncs each Python project into its own `.venv`
from `uv.lock`. Run it again after lockfile or image
changes. It never updates an existing branch. A fresh `nibbles` clone gets its
recommended pre-push tests. The phone updates its editable checkout with
`git pull`. Subsequent setup runs leave hook settings alone. Run Ansible checks from `infra/ansible`
so they pick up the current checkout. Run Python tests with the project's
locked pytest, e.g. `uv run pytest`. Keep live bot runs and database-backed
integration tests out of this workspace. There is no local database.

| `~/src/` checkout | What the image or setup provides |
|---|---|
| `infra` | Ansible and collections, Compose, shell and editor tools |
| `or3` | just, pytest, Playwright and Chromium, `.env`, vessel SSH |
| `destiny-director` | `.env`, database clients, jemalloc |
| `dossier` | driver group, extras, LLVM, clang, Rust and musl targets |
| `nibbles` | lint and mutants groups, `.githooks`, sibling `bewitch` and `zwana-quota` checkouts |
| `ionic-traces` | Python 3.12 alongside the image's 3.13 |
| `claude-sessions` | Rust, rustfmt, clippy, rust-analyzer and cargo-mutants for source work only |
| `opencode-notes` | Local fork of the notes plugin with optional preview wrapping |

**One trust boundary.** Any process as `dev` can read both project environments,
the vessel identity, OpenCode login and a GitHub token writable across all its
repositories. Git and `gh` read each renewal automatically. Avoid
personal GitHub logins. The App key, or3 deploy key and tunnel credential stay
out of the workspace. There is no menu, offloader, agent relay or automatic session resume.

The phone still uses `or3-dev-sh` for its `-R 2236:10.1.0.236:22` tunnel.
That listener accepts no sessions. With the forward up, `ssh or3ecr` from
`dev` checks the key against `~/src/or3/dev/known_hosts.extra`.

## The GitHub App token

The App is installed on all repositories. The workspace token is scoped by its
permissions rather than a repository list: Contents, Pull requests, Issues and
Workflows **write**; Repository creation **write**; Actions, Checks and Commit
statuses **read**. Repository creation lets the token create new repositories under
`gsfernandes81`. Forking an existing public repository through the API also
requires the App to be installed on the source account, so third-party forks
are created in the browser. Keep independent clones on Termux and Windows
current.
