# infra

Configuration for four Raspberry Pis. Each host directory links to the
deployments it runs.

| Host | Role |
| --- | --- |
| [zero](hosts/zero/) | Immich, Syncthing and Pearl Wallet |
| [one](hosts/one/) | Torrents, books, Garmin and the development container |
| [two](hosts/two/) | Destiny Director test bot (stopped) |
| [three](hosts/three/) | Encrypted off-site backup of Immich, Syncthing and a local SMB share |

`zero`, `one` and `three` run Docker Compose on openSUSE Leap Immutable.
`two` runs rootless Podman on Alpine.

## Where to make a change

- **For Services:** Edit the Compose files in [deployments/](deployments/).
  Host-specific values and secrets stay in untracked `.env` files on the host.
- **For System files:** Edit `hosts/<host>/leap/system/` on Leap or
  `hosts/two/system/` on Alpine. Each file's `infra-` header gives its install path.
- **For Administration:** [Ansible playbooks](ansible/playbooks/) run from the
  phone (Termux) or laptop (WSL). The [development container](dev/) has no
  route to the hosts.

## Preview a redeployment

On the phone or laptop, from the root of a clean checkout of `main`:

```sh
cd ansible
ansible-playbook playbooks/server-deploy-compose.yml -e deployment=immich --check -K
```

Replace `immich` with the Docker deployment name. The play finds the host
from its symlink. Omit `--check` to review the plan and confirm the redeployment.
