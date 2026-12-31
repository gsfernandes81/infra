# infra

Configuration for five Raspberry Pis. Each Docker host lists its Compose deployments
in [host_vars](ansible/host_vars/).

| Host | Role |
| --- | --- |
| [zero](hosts/zero/) | Immich and Syncthing |
| [one](hosts/one/) | Torrents, books, Garmin and the development container |
| [two](hosts/two/) | No deployments |
| [three](hosts/three/) | Encrypted off-site backup of Immich, Syncthing and a local SMB share |
| [four](hosts/four/leap/) | Wi-Fi host and Tailscale exit node |

`zero`, `one`, `three` and `four` use Docker Compose on openSUSE Leap Immutable.
`two` runs Alpine.

For existing installations, use the [per-host migration and recovery runbook](docs/migration.md)
before switching controllers or changing host checkouts.

## Where to make a change

- **For Services:** Edit the Compose files in [deployments/](deployments/).
  The controller delivers public files to `/opt/infra/<name>/` and installs
  [Vault credentials](docs/service-vault.md) separately.
- **For System files:** Review the [roles](ansible/roles/), inventory and
  native files under `hosts/`. Use `hosts/configure.yml` from the controller.
  Managed hosts need no infrastructure checkout. Keep existing recovery
  copies. [Automated bare-metal recovery is unavailable](ansible/README.md#rebuilding-an-existing-leap-host).
- **For Administration:** On the phone (Termux) or laptop (WSL), run
  [Ansible operations](ansible/README.md) from `ansible/` so Ansible loads the
  repository's configuration and inventory. The [development container](dev/)
  has no route to the hosts.

## Secret checks

The pre-commit hook checks staged paths against the repo's `.gitignore`,
validates [service Vault files](docs/service-vault.md) with Python 3 and
uses Gitleaks to scan staged changes. `.env.example` is allowed by name and
still scanned; use placeholders for values. CI repeats the checks on commits
introduced by pull requests and pushes to `main`. Its logs omit matched
content. GitHub push protection can block supported secrets before a push is
accepted; a CI failure happens after the commits reach GitHub.

On the laptop (WSL), from the `infra` checkout, install the pinned version:

```fish
bash dev/install-gitleaks ~/.local/bin
fish_add_path ~/.local/bin
```

On the phone (Termux), from the `infra` checkout, install the Termux package:

```fish
pkg install gitleaks
```

The development image includes Gitleaks. In the development container and on
each control node where you commit, run this once from the `infra` checkout
if no other hooks are configured:

```fish
git config --local core.hooksPath .githooks
```

If you already use a hook, have it call `bin/check-secrets` instead of
replacing it.
