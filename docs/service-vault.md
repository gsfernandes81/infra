# Service credentials

The [manifest](../vault/manifest.json) lists optional files relative to `vault/`.
Each is one native payload encrypted with Ansible Vault 1.1 AES256 (no Vault ID).
Only the JSON list and those encrypted files belong there. `bin/check-secrets`
checks the staged index, or each commit's index in CI, including envelope
framing. Only a controller with the password can authenticate the ciphertext.
Review the decrypted payload privately: neither check validates service settings.

## Current sources and consumers

Routine deploys read installed credentials. Only explicit credential operations decrypt Vault files.

| Payload | Where it comes from and where it goes today |
| --- | --- |
| `deployments/<name>/env.vault` | Complete Compose `.env`, including paths and nonsecret settings. Compose reads the installed environment as root for interpolation and `env_file`. Operator inputs include Immich DB credentials, Samba password, ProtonVPN credentials, Calibre settings and inactive Ionic Traces tokens and DB credentials. |
| Deployment tunnel JSON | Calibre, Garmin, Send2ereader and dev bind `./tunnel.json` read-only with SELinux sharing (`z`). Match `TUNNEL_ID` (dev: `HUB_TUNNEL_ID`) to the JSON. Retire the obsolete `TUNNEL_CREDENTIALS` assignment when capturing the environment. |
| Host tunnel JSON | `cloudflare/host-credential.yml` installs `hosts/<host>/tunnel.json.vault` at `/etc/cloudflared/<host>.json` on Leap and Alpine. Both JSON formats contain `AccountTag`, `TunnelID`, `TunnelSecret`. |
| `notifications/backup-ntfy-url.vault` | One HTTP(S) topic URL plus newline. `storage/store-backup-ntfy-url.yml` stores it on zero and optionally sends a test. No backup-age check currently consumes it. |

Garmin requires the SSH user's absolute `src` directory as `SRC_ROOT` and the
public HTTPS origin as `PUBLIC_BASE_URL`. Preserve the existing bearer token
and consent secret; reconcile older controller consent files first. For new
credentials, generate independent random values privately on the controller
(32 bytes for bearer, 24 for consent, lower-case hex). Keep the consent value
available privately for the consent page. Never put Garmin login credentials in
`.env`. The external checkout follows `SOURCE` during activation; unexpected local
or ignored files block the build. Preserve the `garmin-mcp_garmin-tokens` volume.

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
controller checkout and target stable during delivery. Compose delivery can create missing deployment directories under `/opt`.
All parents must be root-owned without group or other write access. Native copy stages plaintext
temporarily: protect both Ansible temp areas, trust the SSH account, disable
debug logging and retained remote files, and inspect for leftovers after
interruption.

### Host tunnels and backup notifications

Use the existing credential for an installed tunnel. Check account, tunnel ID
and host against the provider privately before encrypting. The delivery play
checks the ID and destination against the host's tracked cloudflared config.
Verify independent access and a recovery procedure before replacing an SSH
tunnel credential. Preserve the old credential privately. Restore it explicitly
if needed; neither delivery play restarts services or creates host backups.

On the phone or laptop, in `infra/ansible/`, preview each delivery separately:

```fish
ansible-playbook playbooks/cloudflare/host-credential.yml --limit two -K --check --vault-password-file ~/.config/infra/vault-password
ansible-playbook playbooks/storage/store-backup-ntfy-url.yml --limit zero -K --check --vault-password-file ~/.config/infra/vault-password
```

Remove `--check` to install. Existing differences require a reconciled source
and `-e '{"vault_rotate":true}'`. Preview with that flag before applying:
rotation proceeds without a prompt. To send one test from zero, add
`-e '{"ntfy_test":true}'`. Previews send nothing. A rejected test leaves
the installed URL in place. Keep the URL
out of command lines, logs and chat.

For a **first** host tunnel, verify the designated Vault path, absence of a
tracked configuration, provider tunnel and recovery material, and the private
controller directory `~/.config/infra` (0700). Preview `cloudflare/host-tunnel.yml`
with `--limit <host>` for a single host, `-K` and `--check`. Only after reconciliation, omit
`--check` and add `-e '{"new_tunnel":true}'`. Creation saves `secret` before
the provider write, then `tunnel.json` before DNS, in a fresh private directory.
After interruption reconcile the provider ID with the saved secret before retrying.
Encrypt and verify the JSON as `vault/hosts/<host>/tunnel.json.vault`. Before the
config exists, pass `-e tunnel_id=<verified-id>` to `cloudflare/host-credential.yml`.
After delivery retry DNS with `cloudflare/host-tunnel.yml` without `new_tunnel`.
Review the tracked config and Access policy before explicitly activating the connector.

### Compose operations

Each invocation delivers one designated credential to its deployment owner. Example
preview on the phone or laptop, in `infra/ansible/`:

```fish
ansible-playbook playbooks/containers/credential.yml --limit three -K --check --vault-password-file ~/.config/infra/vault-password -e vault_name=deployments/samba/env.vault
```

Remove `--check` only after verifying the destination. A differing installed
file stops delivery. After reconciling controller and host copies, add
`-e '{"vault_rotate":true}'` to preview and then apply replacement without a prompt.
A live bind can see a change immediately or retain the previous inode. Review
recreation separately. No deployment role reads a controller consent file or
replaces credentials during `up`.

For a genuinely new sidecar, first verify the account, DNS, independent access,
absence of an existing tunnel and recovery copies. Run the standalone
`cloudflare/deployment-tunnel.yml` or `dev/provision.yml` with the normal
selectors, `-K` and `-e '{"new_tunnel":true}'`. The controller preserves the
one-time secret before the API request and the resulting JSON under a fresh
private directory in `~/.config/infra/`. If interrupted, reconcile this material
with the provider before retrying. Encrypt and verify the JSON and full `.env`
privately. Install the JSON through `containers/credential.yml`, rerun edge
verification and check Access before installing the environment and deploying.
For an existing tunnel recover its credential first. Keep dev identity files
in their original directories; `COMPOSE_PROFILES=tunnel` enables its connector.
The dev build uses the reviewed `.dockerignore` allowlist. Check container
access and SELinux labels on the installed host during the migration rehearsal.
