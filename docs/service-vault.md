# Service credentials

The [manifest](../vault/manifest.json) lists optional files relative to `vault/`.
Each is one native payload encrypted with Ansible Vault 1.1 AES256 (no Vault ID).
Only the JSON list and those encrypted files belong there. `bin/check-secrets`
checks the staged index, or each commit's index in CI, including envelope
framing. Only a controller with the password can authenticate the ciphertext.
Review the decrypted payload privately: neither check validates service settings.

## Current sources and consumers

Existing plays still use host files. No deployment invokes the new role.

| Payload | Where it comes from and where it goes today |
| --- | --- |
| `deployments/<name>/env.vault` | Complete Compose `.env`, including paths and nonsecret settings. The host checkout supplies Compose interpolation and `env_file`; `bin/check-sources` reads `SRC_ROOT`. Operator inputs include Immich DB credentials, Samba password, ProtonVPN credentials, Calibre settings and inactive Ionic Traces tokens and DB credentials. |
| Deployment tunnel JSON | `cloudflare/deployment-tunnel.yml` uses the Cloudflare role to create `~/.<name>-secrets/tunnel.json` and writes tunnel references in `.env` after Access checks (Calibre, Garmin, Send2ereader). Dev provisioning manages its own tunnel and settings. Sidecars bind the JSON. |
| Host tunnel JSON | `cloudflare/host-tunnel.yml` uses the same role. Host cloudflared reads `/etc/cloudflared/<host>.json` on all four hosts. Both JSON formats contain `AccountTag`, `TunnelID`, `TunnelSecret`. |
| `notifications/backup-ntfy-url.vault` | One topic URL plus newline. `storage/store-backup-ntfy-url.yml` prompts, stores it on zero and optionally sends a test. No backup-age check currently consumes it. |

Garmin preflight can generate a host bearer token and controller consent file;
prepare can overwrite consent on redeploy. Reconcile controller copies before
conversion. Preserve the ban on Garmin login credentials in `.env`. Leap
carry-over also reads host JSON, assigned environments and secrets directories.

Keep private SSH and restore keys, node identity, LUKS material, sessions,
runner state, token volumes, qBittorrent config and databases outside this
workflow. Keep personal SSH and management API credentials per controller.
Resolve dev signing material and the unused WireGuard private key with the
owner; exclude them even when capturing a whole environment.

## Owner workflow

On the phone or laptop, generate one shared password once from 32 random
bytes hex encoded. Provision the same `~/.config/infra/vault-password` on
both (regular file `0600`, directory `0700`). Keep a private offline recovery
copy. Supply the file explicitly only to Vault operations. Use synthetic
material in development; never supply the password to CI, agents or hosts.

Before generating or rotating anything, fetch and reconcile both controllers
with reviewed `main`. Stop on stale state or conflicts. Preserve one-time
values immediately in private storage outside Git (`0700` directory, `0600`
files), before changing hosts or pushing. For new tunnels retain the generated
secret before the API request and record the returned ID immediately. If
interrupted, reconcile provider state and saved material before retrying.

Example for a **synthetic** Samba environment already staged privately.
Use a clean trusted checkout, no symlinks, and a fresh output path. Verify
the decrypted bytes against the saved input before staging only the envelope.

On the phone or laptop, in `infra/`:

```fish
umask 077
set pass ~/.config/infra/vault-password
set input ~/.config/infra/synthetic.env
set output vault/deployments/samba/env.vault
mkdir -p vault/deployments/samba
and test ! -e $output
and ansible-vault encrypt --vault-password-file $pass --output $output $input
and ansible-vault decrypt --vault-password-file $pass --output - $output | cmp -s - $input
```

Keep recovery material until verified on both controllers. Never decrypt in
place, log expanded Compose output or put secrets in build contexts. Rekeying
cannot revoke access to history; rotate affected live credentials on compromise.

## Explicit delivery contract

Import `vault_delivery` on the selected fleet host with `vault_name` equal to
one manifest entry. Invoke directly, without delegation. Deployment entries
require unique `compose_deployments` placement; Ionic Traces is unassigned.
The target layout is `/opt/infra/<name>/.env` (root) and `tunnel.json`
(65532, dev 1001). Host JSON retains its existing path and the URL goes to
`/var/lib/backup-alert/ntfy-url` on zero, both root. Delivery uses root
privilege and matching numeric owner/group, mode `0600`.

Preview with `--check`. Existing differences require a reviewed rotation
(`vault_rotate` boolean true), including permission changes. No backups or
restarts. Trust only reviewed code, inventory, variables and callbacks; keep
controller checkout and target stable during delivery. Precreate root-owned
directories without group or other write access. Native copy stages plaintext
temporarily: protect both Ansible temp areas, trust the SSH account, disable
debug logging and retained remote files, and inspect for leftovers after
interruption.

Before wiring backup and Compose operations, verify privilege transitions,
SELinux, bind mounts, container access, Access checks and root-only Compose
reads. Separate routine deployments from credential generation. Live capture,
independent access checks, service activation and rollback from owner-held
copies require a separate migration rehearsal and approval.
