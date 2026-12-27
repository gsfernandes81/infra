# `four` first-boot image

`four` is a Raspberry Pi 5 reached through an ungated Cloudflare tunnel on
`ssh-four.gsrpi.uk` for its first boot. The image carries the tunnel credential, the
pinned aarch64 `cloudflared` binary, the Wi-Fi profile, gavin's authorized keys and a
separate `kevin` recovery account. Combustion needs no network: it installs those files
from its own ext4 partition, then the normal boot brings up Wi-Fi and cloudflared.

## Make the tunnel and image

On WSL, from this repository's root, with the Cloudflare API token in
`~/.config/cloudflare/api-token`:

```fish
ANSIBLE_CONFIG=ansible/ansible.cfg ansible-playbook -i ansible/inventory ansible/playbooks/cloudflare/host-tunnel-local.yml -e new_host=four
```

That creates the tunnel, its CNAME and `tunnel.json` in the repository root (mode 0600).
`tunnel.json` is already ignored by `.gitignore`, but it holds a live credential: keep it
untracked, do not use `git add -f`, and remove it after the image has been built. It does
not create a Cloudflare Access application. Put the tunnel id it prints into
`hosts/four/leap/system/cloudflared-config.yml`, then build from the repository root.

The builder needs `util-linux`, `e2fsprogs`, `mtools`, `xz-utils`, `jq`, `openssl`,
`curl`, `openssh-client` and `ca-certificates`. It works directly on the image file (no
loop mount or btrfs mount). It adds `cfg80211.ieee80211_regdom=IN` to the GRUB kernel
command line in EFI before delivery so the country is set on the first power-on, and
inserts the Combustion partition. Combustion installs the tracked `modprobe.d` option
too, keeping the country if a later bootloader update replaces that command line. Keep
the output and work on the WSL ext4 filesystem, not under `/mnt/c`, and allow space for
the raw image plus 256 MiB:

```fish
sudo leap/make-image four ~/four.img
```

It downloads and checks the newest openSUSE Leap 16.1 Immutable Raspberry Pi image
unless given `--base FILE|URL`, downloads and checks cloudflared at `leap/pins`, and
prompts for the verified fleet `authorized_keys` file, gavin's and kevin's passwords,
and the Wi-Fi SSID, security and passphrase. The key file has no implicit default;
`--authorized-keys FILE` supplies it without a prompt. `--tunnel FILE` overrides the
default repository-root `tunnel.json`. The output is mode 0600. It prints the image
SHA-256 and `four`'s SSH host-key fingerprint; keep both for verification before the
first SSH connection.

The image contains live credentials. Transfer it encrypted and delete the source copy
and the recipient's downloaded copy after a successful flash. The person at the host
does not need a login for a normal first boot. If recovery is needed, `kevin` has the
password generated at build time, console login and sudo with that same password. Root
is locked and password SSH is disabled.

## Flash and verify

Write the **raw image** to the SD card with Raspberry Pi Imager's custom-image route or
`dd`, without OS customisation. ROOT is deliberately the last physical partition, so
openSUSE's first-boot growth uses the whole card. Combustion's partition sits between
EFI and ROOT; it still holds a copy of the credentials after first boot. Once `four`
has a verified independent way in, erase that partition (`blkdiscard` or `wipefs`) or
delete it rather than leaving the image's copy of the secrets on the card.

After boot, check the printed host-key fingerprint, log in as `gavin` over Cloudflare,
and confirm Wi-Fi and `cloudflared` are active. `four` is deliberately absent from the
fleet inventory until that point. Bring-up does not install Tailscale, Docker or the
fleet checkout; the usual Leap play does those later.
